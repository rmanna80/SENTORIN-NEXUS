"""Case-scoped hybrid retrieval: BM25 (lexical) + vector similarity, fused with
reciprocal-rank fusion, then reranked by query-term coverage.

Case isolation is structural: every public function takes ``case_id`` and every query
filters on it. There is one in-memory index per case (``CaseIndex``), rebuilt whenever the
case's passages change; no index ever contains two cases. Cross-case search at the API layer
loops over the caller's memberships and calls this module once per case.

Embedding model: ``nexus-hash-ngram-v1`` - a deterministic signed feature-hashing of word
uni/bi-grams and character 4-grams (dimension 512, sub-linear TF, L2 normalised). It runs
anywhere with no model download and gives robust fuzzy lexical matching (typos, OCR
noise, inflection). It is not a neural semantic model; paraphrases with no shared
vocabulary are not matched. A neural local embedder can be registered behind the same
interface (see docs/architecture/models.md).
"""
from __future__ import annotations

import math
import re
import threading
import zlib
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engines.documents.extract import content_tokens, tokens
from nexus_core.models import DocumentPassage, Embedding, Evidence

EMBED_MODEL = "nexus-hash-ngram-v1"
DIM = 512


def _stem(t: str) -> str:
    for suf in ("ingly", "edly", "ing", "ed", "es", "s"):
        if len(t) > len(suf) + 3 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def stems(text: str) -> list[str]:
    return [_stem(t) for t in content_tokens(text)]


def embed_text(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    toks = stems(text)
    feats = Counter(toks)
    feats.update(f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False))
    for t in set(tokens(text)):
        if len(t) >= 5:
            feats.update(f"#{t[i:i + 4]}" for i in range(len(t) - 3))
    for f, c in feats.items():
        h = zlib.crc32(f.encode())
        v[h % DIM] += (1.0 if (h >> 16) & 1 else -1.0) * (1.0 + math.log(c)) * (0.5 if f.startswith("#") else 1.0)
    n = float(np.linalg.norm(v))
    return v / n if n else v


def to_blob(v: np.ndarray) -> bytes:
    return v.astype("<f4").tobytes()


def from_blob(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype="<f4")


@dataclass
class Hit:
    passage_id: str
    evidence_id: str
    evidence_number: str
    filename: str
    source_kind: str
    page_number: int | None
    locator: dict
    text: str
    score: float
    coverage: float
    bm25_rank: int | None = None
    vector_rank: int | None = None
    matched_terms: list[str] = field(default_factory=list)


def idf_coverage(query_terms: list[str], doc_terms: set[str], df: Counter, n: int) -> tuple[float, list[str]]:
    """IDF-weighted fraction of query content terms present in the passage."""
    uniq = set(query_terms)
    if not uniq:
        return 0.0, []
    w = {q: math.log(1 + n / (1 + df.get(q, 0))) for q in uniq}
    matched = [q for q in uniq if q in doc_terms]
    return sum(w[q] for q in matched) / (sum(w.values()) or 1.0), sorted(matched)


class CaseIndex:
    """In-memory lexical + vector index for ONE case. Built from the database, never shared across cases."""

    def __init__(self, rows: list, vectors: dict[str, np.ndarray]):
        self.rows = rows  # (passage, evidence_number, filename, evidence_kind)
        self.n = len(rows)
        self.term_sets: list[set[str]] = []
        self.lengths = np.zeros(self.n, dtype=np.float32)
        postings: dict[str, list[tuple[int, int]]] = {}
        for i, r in enumerate(rows):
            toks = stems(r[0].text)
            self.lengths[i] = len(toks)
            tf = Counter(toks)
            self.term_sets.append(set(tf))
            for t, c in tf.items():
                postings.setdefault(t, []).append((i, c))
        self.postings = {t: (np.fromiter((i for i, _ in v), dtype=np.int32, count=len(v)), np.fromiter((c for _, c in v), dtype=np.float32, count=len(v)))
                         for t, v in postings.items()}
        self.df = Counter({t: len(v[0]) for t, v in self.postings.items()})
        self.avg = float(self.lengths.mean()) if self.n else 1.0
        self.matrix = np.zeros((self.n, DIM), dtype=np.float32)
        for i, r in enumerate(rows):
            v = vectors.get(r[0].id)
            if v is not None:
                self.matrix[i] = v

    def bm25(self, query_terms: list[str], k1: float = 1.4, b: float = 0.75) -> np.ndarray:
        scores = np.zeros(self.n, dtype=np.float32)
        for q in set(query_terms):
            post = self.postings.get(q)
            if post is None:
                continue
            idx, tf = post
            idf = math.log(1 + (self.n - len(idx) + 0.5) / (len(idx) + 0.5))
            scores[idx] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * self.lengths[idx] / self.avg))
        return scores


_CACHE: dict[str, tuple[tuple, CaseIndex]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 16


def _signature(db: Session, case_id: str) -> tuple:
    """Cheap fingerprint of everything the index depends on; any new passage or transcript correction changes it."""
    from nexus_core.models import AudioSegment

    n, chars = db.execute(select(func.count(DocumentPassage.id), func.coalesce(func.sum(func.length(DocumentPassage.text)), 0))
                          .where(DocumentPassage.case_id == case_id)).one()
    corrected = db.execute(select(func.max(AudioSegment.corrected_at)).where(AudioSegment.case_id == case_id)).scalar()
    quarantined = db.execute(select(func.count(Evidence.id)).where(Evidence.case_id == case_id, Evidence.status == "quarantined")).scalar()
    return (n, int(chars), str(corrected), quarantined)


def case_index(db: Session, case_id: str) -> CaseIndex:
    sig = _signature(db, case_id)
    with _CACHE_LOCK:
        hit = _CACHE.get(case_id)
        if hit and hit[0] == sig:
            return hit[1]
    rows = db.execute(select(DocumentPassage, Evidence.evidence_number, Evidence.original_filename, Evidence.kind)
                      .join(Evidence, Evidence.id == DocumentPassage.evidence_id)
                      .where(DocumentPassage.case_id == case_id, Evidence.case_id == case_id, Evidence.status != "quarantined")).all()
    vectors = {oid: from_blob(vec) for oid, vec in db.execute(
        select(Embedding.owner_id, Embedding.vector).where(Embedding.case_id == case_id, Embedding.owner_type == "passage", Embedding.model == EMBED_MODEL))}
    for r in rows:
        db.expunge(r[0])  # detached snapshots: the cache must not hold a session
    idx = CaseIndex(rows, vectors)
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[case_id] = (sig, idx)
    return idx


def invalidate(case_id: str | None = None) -> None:
    with _CACHE_LOCK:
        if case_id is None:
            _CACHE.clear()
        else:
            _CACHE.pop(case_id, None)


def search(db: Session, case_id: str, query: str, *, limit: int = 10, kinds: list[str] | None = None,
           evidence_ids: list[str] | None = None, source_kinds: list[str] | None = None) -> list[Hit]:
    if not query.strip():
        return []
    ix = case_index(db, case_id)
    if not ix.n:
        return []
    q_terms = stems(query)
    # identifiers such as "EV-0007" or "KX-4471" must match exactly as written
    q_raw = {t.lower() for t in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+", query)}
    bm = ix.bm25(q_terms)
    cos = ix.matrix @ embed_text(query)
    allowed = np.ones(ix.n, dtype=bool)
    if kinds or evidence_ids or source_kinds:
        ks, es, ss = set(kinds or []), set(evidence_ids or []), set(source_kinds or [])
        for i, (p, _, _, kind) in enumerate(ix.rows):
            allowed[i] = (not ks or kind in ks) and (not es or p.evidence_id in es) and (not ss or p.source_kind in ss)
        bm = np.where(allowed, bm, 0)
        cos = np.where(allowed, cos, 0)
    top = 60
    bm_order = [int(i) for i in np.argsort(-bm)[:top] if bm[i] > 0]
    vec_order = [int(i) for i in np.argsort(-cos)[:top] if cos[i] > 0.05]
    bm_rank = {i: r for r, i in enumerate(bm_order, start=1)}
    vec_rank = {i: r for r, i in enumerate(vec_order, start=1)}
    hits = []
    for i in set(bm_order) | set(vec_order):
        rrf = (1 / (60 + bm_rank[i]) if i in bm_rank else 0) + (1 / (60 + vec_rank[i]) if i in vec_rank else 0)
        cov, matched = idf_coverage(q_terms, ix.term_sets[i], ix.df, ix.n)
        p, num, fn, _ = ix.rows[i]
        low = p.text.lower()
        exact = sum(1 for t in q_raw if t in low)
        if cov == 0 and exact == 0:
            continue  # character-n-gram resemblance alone, with no query term present, is noise - not a result
        score = rrf * (0.35 + cov) + 0.01 * exact
        hits.append(Hit(p.id, p.evidence_id, num, fn, p.source_kind, p.page_number, p.locator or {}, p.text,
                        round(float(score), 6), round(cov, 3), bm_rank.get(i), vec_rank.get(i), matched))
    hits.sort(key=lambda h: -h.score)
    return hits[:limit]


def index_passage(db: Session, passage: DocumentPassage) -> None:
    db.add(Embedding(org_id=passage.org_id, case_id=passage.case_id, owner_type="passage", owner_id=passage.id,
                     evidence_id=passage.evidence_id, model=EMBED_MODEL, dim=DIM, vector=to_blob(embed_text(passage.text))))
