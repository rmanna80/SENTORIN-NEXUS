"""Case-scoped hybrid retrieval: BM25 (lexical) + vector similarity, fused with
reciprocal-rank fusion, then reranked by query-term coverage.

Case isolation is structural: every public function takes ``case_id`` and every query
filters on it; there is no API that searches without a case scope except
``search_cases``, which takes an explicit allow-list of case ids the caller is a member of.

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
import zlib
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import select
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


def _bm25(query_terms: list[str], docs: list[list[str]], k1: float = 1.4, b: float = 0.75) -> np.ndarray:
    n = len(docs)
    scores = np.zeros(n, dtype=np.float32)
    if not n:
        return scores
    avg = sum(len(d) for d in docs) / n or 1.0
    df = Counter(t for d in docs for t in set(d))
    for q in set(query_terms):
        if q not in df:
            continue
        idf = math.log(1 + (n - df[q] + 0.5) / (df[q] + 0.5))
        for i, d in enumerate(docs):
            tf = d.count(q)
            if tf:
                scores[i] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(d) / avg))
    return scores


def idf_coverage(query_terms: list[str], doc_terms: set[str], df: Counter, n: int) -> tuple[float, list[str]]:
    """IDF-weighted fraction of query content terms present in the passage."""
    uniq = set(query_terms)
    if not uniq:
        return 0.0, []
    w = {q: math.log(1 + n / (1 + df.get(q, 0))) for q in uniq}
    matched = [q for q in uniq if q in doc_terms]
    return sum(w[q] for q in matched) / (sum(w.values()) or 1.0), sorted(matched)


def search(db: Session, case_id: str, query: str, *, limit: int = 10, kinds: list[str] | None = None,
           evidence_ids: list[str] | None = None, source_kinds: list[str] | None = None) -> list[Hit]:
    q = (select(DocumentPassage, Evidence.evidence_number, Evidence.original_filename, Evidence.kind)
         .join(Evidence, Evidence.id == DocumentPassage.evidence_id)
         .where(DocumentPassage.case_id == case_id, Evidence.case_id == case_id, Evidence.status != "quarantined"))
    if kinds:
        q = q.where(Evidence.kind.in_(kinds))
    if evidence_ids:
        q = q.where(DocumentPassage.evidence_id.in_(evidence_ids))
    if source_kinds:
        q = q.where(DocumentPassage.source_kind.in_(source_kinds))
    rows = db.execute(q).all()
    if not rows or not query.strip():
        return []
    passages = [r[0] for r in rows]
    docs = [stems(p.text) for p in passages]
    q_terms = stems(query)
    # identifiers such as "EV-0007" or "KX-4471" must match exactly as written
    q_raw = {t.lower() for t in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+", query)}
    bm = _bm25(q_terms, docs)
    emb = {e.owner_id: from_blob(e.vector) for e in db.execute(
        select(Embedding).where(Embedding.case_id == case_id, Embedding.owner_type == "passage",
                                Embedding.model == EMBED_MODEL)).scalars()}
    qv = embed_text(query)
    cos = np.array([float(np.dot(qv, emb[p.id])) if p.id in emb else 0.0 for p in passages], dtype=np.float32)
    bm_order = [i for i in np.argsort(-bm) if bm[i] > 0]
    vec_order = [i for i in np.argsort(-cos) if cos[i] > 0.05]
    bm_rank = {i: r for r, i in enumerate(bm_order, start=1)}
    vec_rank = {i: r for r, i in enumerate(vec_order, start=1)}
    df = Counter(t for d in docs for t in set(d))
    n = len(docs)
    cands = set(bm_order[:60]) | set(vec_order[:60])
    hits = []
    for i in cands:
        rrf = (1 / (60 + bm_rank[i]) if i in bm_rank else 0) + (1 / (60 + vec_rank[i]) if i in vec_rank else 0)
        cov, matched = idf_coverage(q_terms, set(docs[i]), df, n)
        low = passages[i].text.lower()
        exact = sum(1 for t in q_raw if t in low)
        if cov == 0 and exact == 0:
            continue  # character-n-gram resemblance alone, with no query term present, is noise - not a result
        score = rrf * (0.35 + cov) + 0.01 * exact
        p, num, fn, _ = rows[i]
        hits.append(Hit(p.id, p.evidence_id, num, fn, p.source_kind, p.page_number, p.locator or {}, p.text,
                        round(float(score), 6), round(cov, 3), bm_rank.get(i), vec_rank.get(i), matched))
    hits.sort(key=lambda h: -h.score)
    return hits[:limit]


def index_passage(db: Session, passage: DocumentPassage) -> None:
    db.add(Embedding(org_id=passage.org_id, case_id=passage.case_id, owner_type="passage", owner_id=passage.id,
                     evidence_id=passage.evidence_id, model=EMBED_MODEL, dim=DIM, vector=to_blob(embed_text(passage.text))))
