"""Source-dependency detection: repetition is not corroboration.

Five documents saying the same thing are five sources only if they were produced independently. This module
finds documents that share wording or that say they are derived from another item, and groups them, so that
anything counting "supporting sources" can count independent groups instead of files.

Deterministic and explainable: every link is a list of sentences that appear in both documents, or a quoted
reference. It finds *textual* dependence only. Two documents that paraphrase a common source, or two witnesses
who conferred, are not detectable this way and are reported as independent - a stated limitation.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from engines.documents.parse import split_sentences_with_offsets

METHOD = "source-dependency-v1 (shared sentences after normalisation; explicit derivation cues)"
_TOK = re.compile(r"[a-z0-9]+")
_DIGITS = re.compile(r"\d+")
MIN_TOKENS = 7            # shorter sentences are too generic to indicate copying
STRONG_TOKENS = 12        # one shared sentence of this length is enough for a link
BOILERPLATE_SHARE = 0.5   # a sentence present in at least half the documents (and >= 4) is letterhead, not copying
_CUE = (r"\b(?:according to|as stated in|as reported in|as recorded in|copied from|taken from|transcribed from|"
        r"summar(?:y|ised|ized) (?:of|from)|based on|quoting|per)\b")


@dataclass
class Link:
    a: str                      # evidence id
    b: str
    kind: str                   # shared_text | derived_from  (derived_from: a says it derives from b)
    shared: list[dict] = field(default_factory=list)   # [{sentence, passage_a, passage_b, values_differ}]
    quote: str = ""             # for derived_from: the sentence containing the reference
    passage_id: str = ""


@dataclass
class Result:
    links: list[Link]
    groups: list[list[str]]     # connected items (>= 2). Conservative: a chain A-B-C is one group even if A and C share nothing directly
    group_of: dict[str, int]    # evidence id -> group index (only for grouped items)

    def independent_count(self, evidence_ids) -> int:
        """Number of independent source groups among these items (ungrouped items count as one each)."""
        seen: set = set()
        for e in set(evidence_ids):
            seen.add(("g", self.group_of[e]) if e in self.group_of else ("e", e))
        return len(seen)


def _norm(sentence: str) -> tuple[str, str, int]:
    toks = _TOK.findall(sentence.lower())
    exact = " ".join(toks)
    return _DIGITS.sub("#", exact), exact, len(toks)


def analyse(passages: list[tuple[str, str, str]], names: dict[str, tuple[str, str]] | None = None) -> Result:
    """passages: (passage_id, evidence_id, text). names: evidence_id -> (evidence_number, original_filename)."""
    names = names or {}
    occ: dict[str, dict[str, tuple[str, str, str]]] = defaultdict(dict)   # masked key -> evidence -> (passage, sentence, exact)
    docs: set[str] = set()
    sentences: list[tuple[str, str, str]] = []
    for pid, eid, text in passages:
        docs.add(eid)
        for _off, sent in split_sentences_with_offsets(text):
            sentences.append((pid, eid, sent))
            masked, exact, n = _norm(sent)
            if n >= MIN_TOKENS:
                occ[masked].setdefault(eid, (pid, sent.strip(), exact))

    pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    limit = max(4, int(len(docs) * BOILERPLATE_SHARE))
    for masked, by_ev in occ.items():
        if len(by_ev) < 2 or len(by_ev) >= limit:
            continue
        evs = sorted(by_ev)
        for i, a in enumerate(evs):
            for b in evs[i + 1:]:
                pair[(a, b)].append({"sentence": by_ev[a][1][:400], "sentence_b": by_ev[b][1][:400], "passage_a": by_ev[a][0],
                                     "passage_b": by_ev[b][0], "values_differ": by_ev[a][2] != by_ev[b][2],
                                     "tokens": len(masked.split())})
    links: list[Link] = []
    for (a, b), shared in sorted(pair.items()):
        # Only word-for-word sentences establish a link. The same wording with a different number ("replaced on
        # 2026-03-10" / "...03-12") is what two people describing one fact in formulaic language also produce, so it
        # is attached to an existing link as extra detail but never creates one.
        exact = [x for x in shared if not x["values_differ"]]
        if len(exact) >= 2 or (exact and max(x["tokens"] for x in exact) >= STRONG_TOKENS):
            links.append(Link(a=a, b=b, kind="shared_text", shared=sorted(shared, key=lambda x: (x["values_differ"], -x["tokens"]))))

    # explicit derivation: "according to <file name or evidence number of another item>"
    refs: dict[str, str] = {}
    for eid, (num, fname) in names.items():
        if num:
            refs[num.lower()] = eid
        if fname:
            refs[fname.lower()] = eid
    if refs:
        ref_re = re.compile(_CUE + r"[^.\n]{0,60}?(" + "|".join(re.escape(k) for k in sorted(refs, key=len, reverse=True)) + r")(?![\w-])", re.I)
        seen: set[tuple[str, str]] = set()
        for pid, eid, sent in sentences:
            for m in ref_re.finditer(sent):
                target = refs[m.group(1).lower()]
                if target != eid and (eid, target) not in seen:
                    seen.add((eid, target))
                    links.append(Link(a=eid, b=target, kind="derived_from", quote=sent.strip()[:400], passage_id=pid))

    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for ln in links:
        parent[find(ln.a)] = find(ln.b)
    comp: dict[str, list[str]] = defaultdict(list)
    for x in parent:
        comp[find(x)].append(x)
    groups = sorted((sorted(v) for v in comp.values() if len(v) >= 2), key=lambda g: (-len(g), g))
    return Result(links=links, groups=groups, group_of={e: i for i, g in enumerate(groups) for e in g})
