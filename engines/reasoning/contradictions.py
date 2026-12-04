"""Deterministic contradiction candidates between statements.

Method (``slot-conflict-v1``): two sentences that describe the same thing in similar
words (TF-IDF cosine over content words, values removed) but carry different values in
the same *slot* - a clock time, a date, a counted noun, a colour+noun, or an amount -
are reported as a conflict. Both passages are shown verbatim. The engine never decides
which statement is accurate and never treats a conflict as evidence of deception:
honest witnesses routinely differ on times, counts and colours.

Guards against false positives:
  * if both sentences name specific but different things (evidence/exhibit numbers,
    serial-like identifiers, file names) they are about different subjects - skipped;
  * times within a tolerance are not conflicts (wider when either is "approximately");
  * a time difference is ignored when the sentences also carry different dates;
  * the two sentences must share most of their content words (Jaccard >= 0.6).
Known blind spot: conflicts expressed in different words (paraphrase, antonyms) are not detected.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from engines.documents.extract import RE_CODE, RE_EVIDENCE_REF, RE_FILENAME, RE_MONEY, RE_SERIAL, STOP
from engines.documents.parse import split_sentences_with_offsets
from engines.retrieval.search import _stem
from engines.timeline.temporal import extract_mentions

METHOD = "slot-conflict-v1"
COLORS = ("black|white|gray|grey|silver|red|maroon|orange|yellow|gold|green|blue|navy|purple|brown|tan|beige|pink|teal|"
          "dark|light")
NUMWORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
RE_COLOR = re.compile(rf"\b((?:(?:dark|light)\s+)?(?:{COLORS}))\s+([a-z]{{3,}})\b", re.I)
RE_COUNT = re.compile(r"\b(\d{1,4}|" + "|".join(NUMWORDS) + r")\s+((?:[a-z]+\s)?[a-z]{3,})\b", re.I)
_UNITS_SKIP = {"hours", "hrs", "am", "pm", "hour", "minutes", "minute", "seconds", "days", "day", "weeks", "months",
               "years", "block", "percent"}
_TOK = re.compile(r"[A-Za-z][A-Za-z\-']+")
_NEG = re.compile(r"\b(?:not|no|never|none|didn't|did not|wasn't|was not|weren't|were not|without|nobody|nothing)\b", re.I)


@dataclass
class Sentence:
    passage_id: str
    evidence_id: str
    text: str
    offset: int
    times: list[tuple[int, bool, str]] = field(default_factory=list)  # (minutes, approximate, original)
    dates: set[str] = field(default_factory=set)
    colors: dict[str, str] = field(default_factory=dict)  # noun -> colour
    counts: dict[str, int] = field(default_factory=dict)  # noun -> n
    money: set[str] = field(default_factory=set)
    keys: set[str] = field(default_factory=set)  # specific subject identifiers
    content: str = ""
    negated: bool = False


def analyse_sentence(passage_id: str, evidence_id: str, text: str, offset: int = 0) -> Sentence:
    s = Sentence(passage_id, evidence_id, text, offset)
    spans: list[tuple[int, int]] = []
    for m in extract_mentions(text):
        spans.append((m.start, m.end))
        if m.time is not None:
            s.times.append((m.time.hour * 60 + m.time.minute, m.approximate, m.text))
        if m.date is not None:
            s.dates.add(m.date.isoformat())
    for m in RE_EVIDENCE_REF.finditer(text):
        s.keys.add("ref:" + (m[1] or m[2]).upper())
        spans.append((m.start(), m.end()))
    for rx in (RE_SERIAL, RE_CODE, RE_FILENAME):
        for m in rx.finditer(text):
            val = (m[1] if rx is RE_SERIAL else m[0]).upper()
            if any(c.isdigit() for c in val):
                s.keys.add("id:" + val)
                spans.append((m.start(), m.end()))
    for m in RE_MONEY.finditer(text):
        s.money.add(re.sub(r"[^\d.]", "", m[0]).rstrip("."))
        spans.append((m.start(), m.end()))
    masked = list(text)
    for a, b in spans:
        masked[a:b] = " " * (b - a)
    clean = "".join(masked)
    for m in RE_COLOR.finditer(clean):
        noun = _stem(m[2].lower())
        if noun not in STOP and m[2].lower() not in COLORS.split("|"):
            s.colors[noun] = " ".join(m[1].lower().replace("grey", "gray").split())
    for m in RE_COUNT.finditer(clean):
        noun = m[2].lower().split()[-1]
        if noun in _UNITS_SKIP or noun in STOP:
            continue
        n = NUMWORDS.get(m[1].lower(), None)
        s.counts[_stem(noun)] = int(m[1]) if n is None else n
    drop = set(COLORS.split("|")) | set(NUMWORDS)
    s.content = " ".join(_stem(t.lower()) for t in _TOK.findall(clean) if t.lower() not in STOP and t.lower() not in drop and len(t) > 2)
    s.negated = bool(_NEG.search(text))
    return s


def _time_conflict(a: Sentence, b: Sentence) -> list[dict]:
    if not a.times or not b.times or len(a.times) > 2 or len(b.times) > 2:
        return []
    if a.dates and b.dates and a.dates.isdisjoint(b.dates):
        return []
    best = None
    for ta, aa, oa in a.times:
        for tb, ab, ob in b.times:
            diff = min(abs(ta - tb), 1440 - abs(ta - tb))
            tol = 20 if (aa or ab) else 5
            if diff <= tol:
                return []
            if best is None or diff < best[0]:
                best = (diff, oa, ob)
    return [{"slot": "time", "a": best[1], "b": best[2], "difference_minutes": best[0]}] if best else []


def _map_conflict(slot: str, da: dict, db: dict) -> list[dict]:
    return [{"slot": slot, "subject": k, "a": da[k], "b": db[k]} for k in sorted(set(da) & set(db)) if da[k] != db[k]]


def compare(a: Sentence, b: Sentence, similarity: float) -> list[dict]:
    if a.keys and b.keys and a.keys.isdisjoint(b.keys):
        return []  # different named subjects
    diffs = _time_conflict(a, b)
    diffs += _map_conflict("count", a.counts, b.counts)
    diffs += _map_conflict("color", a.colors, b.colors)
    if a.dates and b.dates and a.dates.isdisjoint(b.dates) and similarity >= 0.72 and len(a.dates) == 1 and len(b.dates) == 1:
        # Different dates AND different times usually means two occurrences of a routine event, not a conflict.
        ta, tb = {t for t, _, _ in a.times}, {t for t, _, _ in b.times}
        if not (ta and tb and ta.isdisjoint(tb)) and not diffs:
            diffs.append({"slot": "date", "a": next(iter(a.dates)), "b": next(iter(b.dates))})
    if a.money and b.money and a.money.isdisjoint(b.money) and similarity >= 0.6 and len(a.money) == 1 and len(b.money) == 1:
        diffs.append({"slot": "amount", "a": next(iter(a.money)), "b": next(iter(b.money))})
    if not diffs and a.negated != b.negated and similarity >= 0.8:
        diffs.append({"slot": "negation", "a": "negated" if a.negated else "affirmed", "b": "negated" if b.negated else "affirmed"})
    return diffs


@dataclass
class Conflict:
    a: Sentence
    b: Sentence
    similarity: float
    differing: list[dict]

    @property
    def kind(self) -> str:
        slots = {d["slot"] for d in self.differing}
        return "time_conflict" if "time" in slots or "date" in slots else ("negation_conflict" if slots == {"negation"} else "value_conflict")

    @property
    def fingerprint(self) -> str:
        ids = sorted([self.a.passage_id + ":" + str(self.a.offset), self.b.passage_id + ":" + str(self.b.offset)])
        return hashlib.sha256(("|".join(ids) + "|" + ",".join(sorted(d["slot"] for d in self.differing))).encode()).hexdigest()


def sentences_from_passages(passages: list[tuple[str, str, str]]) -> list[Sentence]:
    """passages: (passage_id, evidence_id, text)"""
    out = []
    for pid, eid, text in passages:
        for off, sent in split_sentences_with_offsets(text):
            if 20 <= len(sent) <= 600:
                s = analyse_sentence(pid, eid, sent, off)
                if len(s.content.split()) >= 3:
                    out.append(s)
    return out


def find_conflicts(sents: list[Sentence], min_similarity: float = 0.5, min_shared: int = 3, min_jaccard: float = 0.6,
                   top_k: int = 25, chunk: int = 256) -> list[Conflict]:
    """Similarity is computed in row chunks and only each sentence's ``top_k`` most similar
    sentences are examined, so memory stays bounded on large cases."""
    if len(sents) < 2:
        return []
    vec = TfidfVectorizer(token_pattern=r"[^ ]+", lowercase=False, sublinear_tf=True)  # noqa: S106
    try:
        X = vec.fit_transform([s.content for s in sents]).tocsr()
    except ValueError:
        return []
    XT = X.T.tocsr()
    token_sets = [set(s.content.split()) for s in sents]
    out, seen = [], set()
    for start in range(0, X.shape[0], chunk):
        block = (X[start:start + chunk] @ XT).tocsr()
        for r in range(block.shape[0]):
            i = start + r
            lo, hi = block.indptr[r], block.indptr[r + 1]
            cols, vals = block.indices[lo:hi], block.data[lo:hi]
            keep = vals >= min_similarity
            cols, vals = cols[keep], vals[keep]
            if len(cols) > top_k:
                part = np.argpartition(-vals, top_k)[:top_k]
                cols, vals = cols[part], vals[part]
            for j, v in zip(cols.tolist(), vals.tolist(), strict=True):
                if j == i or (min(i, j), max(i, j)) in seen:
                    continue
                seen.add((min(i, j), max(i, j)))
                a, b = sents[min(i, j)], sents[max(i, j)]
                if a.passage_id == b.passage_id and a.offset == b.offset:
                    continue
                ca, cb = token_sets[min(i, j)], token_sets[max(i, j)]
                # Both sentences must be mostly the same words: extra words on either side ("front office door" vs
                # "rear dock door") usually mean a different subject. This favours precision; paraphrased conflicts are missed.
                if len(ca & cb) < min_shared or len(ca & cb) / len(ca | cb) < min_jaccard:
                    continue
                diffs = compare(a, b, v)
                if diffs:
                    out.append(Conflict(a, b, round(v, 3), diffs))
    out.sort(key=lambda c: -c.similarity)
    return out


def claim_vs_passage(claim: str, passage_id: str, evidence_id: str, text: str, min_similarity: float = 0.3) -> list[tuple[Sentence, list[dict], float]]:
    """Slot conflicts between one claim sentence and the sentences of one passage (used by hypothesis review)."""
    c = analyse_sentence("claim", "claim", claim)
    sents = sentences_from_passages([(passage_id, evidence_id, text)])
    if not sents or not c.content:
        return []
    vec = TfidfVectorizer(token_pattern=r"[^ ]+", lowercase=False)  # noqa: S106
    X = vec.fit_transform([c.content] + [s.content for s in sents])
    sims = (X[0] @ X[1:].T).toarray().ravel()
    out = []
    for s, v in zip(sents, sims, strict=True):
        if v >= min_similarity and len(set(c.content.split()) & set(s.content.split())) >= 2:
            d = compare(c, s, max(float(v), 0.0))
            if d:
                out.append((s, d, float(v)))
    return out
