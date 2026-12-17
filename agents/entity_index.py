"""People & identifiers index: every name, telephone number, e-mail address, account and organisation found in a
case, with the passages that mention it and what else is mentioned alongside it.

This is an index of what the evidence says, in alphabetical order. It carries no score, rank or assessment of any
person, and it never merges two different spellings on its own judgement: a surname is attached to a full name
only when exactly one accepted name in the case has that surname.

Computed on request from stored passages (no extra tables).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from engines.documents import people
from nexus_core.config import get_settings
from nexus_core.models import DocumentPassage, Evidence, ExtractedEntity

KINDS = ("person", "organization", "phone", "email_address", "account", "identifier", "location")
METHOD = "pattern-rules-v1+case-name-pass"
NOTE_OFF = ("Telephone numbers, e-mail addresses, accounts, organisations and reference numbers found in the evidence, each with the passages "
            "that mention it. Names of people are not listed: that part of the index is switched off in this installation.")
NOTE = ("Names are recognised by pattern (a title, a role label such as 'Victim:', a speech verb, an e-mail header, a person column), "
        "not by a trained model. "
        "Some people will be missing and an occasional entry will not be a person. Two entries may be the same person written differently; "
        "the system does not merge them for you.")


def _build(db: Session, case_id: str):
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
    passages = {p.id: p for p in db.execute(select(DocumentPassage).where(DocumentPassage.case_id == case_id)).scalars() if p.evidence_id in evs}
    ents = db.execute(select(ExtractedEntity).where(ExtractedEntity.case_id == case_id, ExtractedEntity.type.in_(KINDS))).scalars().all()
    # pass 1: names accepted somewhere in the case on their own evidence
    display: dict[str, Counter] = defaultdict(Counter)
    for e in ents:
        if e.type == "person":
            display[e.normalized][e.value] += 1
    full = {k: c.most_common(1)[0][0] for k, c in display.items() if " " in k}
    by_surname: dict[str, set[str]] = defaultdict(set)
    for k in full:
        by_surname[k.split()[-1]].add(k)
    surnames = {s: next(iter(ks)) for s, ks in by_surname.items() if len(ks) == 1}
    # mentions[(kind, key)] -> {passage_id: quote text}
    mentions: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    labels: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for e in ents:
        if e.passage_id not in passages:
            continue
        key = e.normalized
        if e.type == "person" and " " not in key:
            key = surnames.get(key, key)          # "Mr. Ilves" -> "marcus ilves" when that is the only Ilves in the case
        mentions[(e.type, key)][e.passage_id] = e.value
        labels[(e.type, key)][full.get(key, e.value) if e.type == "person" else e.value] += 1
    # pass 2: further mentions of accepted names (no local cue needed once the name is established in this case)
    if full:
        probe = re.compile("|".join(sorted({re.escape(k.split()[-1].title()) for k in full}, key=len, reverse=True)))
        for p in passages.values():
            if not probe.search(p.text):
                continue
            for h in people.find_known(p.text, full, surnames):
                mentions[("person", h.key)].setdefault(p.id, h.text)
                labels[("person", h.key)][full[h.key]] += 1
    return evs, passages, mentions, labels


def index(db: Session, case_id: str) -> dict:
    evs, passages, mentions, labels = _build(db, case_id)
    items = []
    for (kind, key), ms in mentions.items():
        per_ev = Counter(passages[pid].evidence_id for pid in ms)
        items.append({"kind": kind, "key": key, "label": labels[(kind, key)].most_common(1)[0][0], "mentions": len(ms), "evidence_count": len(per_ev),
                      "evidence": [{"id": eid, "number": evs[eid].evidence_number, "mentions": n} for eid, n in sorted(per_ev.items(), key=lambda kv: evs[kv[0]].evidence_number)[:12]]})
    items.sort(key=lambda i: (KINDS.index(i["kind"]), i["label"].lower()))       # alphabetical within kind: an index, not a ranking
    on = get_settings().person_index
    return {"items": items, "counts": dict(Counter(i["kind"] for i in items)), "method": METHOD, "note": NOTE if on else NOTE_OFF, "person_names_enabled": on}


def detail(db: Session, case_id: str, kind: str, key: str, limit: int = 200) -> dict | None:
    evs, passages, mentions, labels = _build(db, case_id)
    ms = mentions.get((kind, key))
    if not ms:
        return None
    by_passage: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for kk, pm in mentions.items():
        for pid in pm:
            by_passage[pid].append(kk)
    together: Counter = Counter()
    example: dict[tuple[str, str], str] = {}
    for pid in ms:
        for kk in by_passage[pid]:
            if kk != (kind, key):
                together[kk] += 1
                example.setdefault(kk, pid)
    ordered = sorted(ms, key=lambda pid: (evs[passages[pid].evidence_id].evidence_number, passages[pid].ordinal))
    cites = [{"passage_id": pid, "evidence_id": passages[pid].evidence_id, "evidence_number": evs[passages[pid].evidence_id].evidence_number,
              "filename": evs[passages[pid].evidence_id].original_filename, "page": passages[pid].page_number,
              "source_kind": passages[pid].source_kind, "matched": ms[pid], "quote": passages[pid].text[:600]} for pid in ordered[:limit]]
    return {"kind": kind, "key": key, "label": labels[(kind, key)].most_common(1)[0][0], "mentions": len(ms), "shown": len(cites), "citations": cites,
            "mentioned_with": [{"kind": k[0], "key": k[1], "label": labels[k].most_common(1)[0][0], "passages": n,
                                "example_passage_id": example[k]} for k, n in sorted(together.items(), key=lambda kv: (-kv[1], kv[0]))[:40]],
            "mentioned_with_note": "Counts passages in which both appear. Appearing in the same passage does not show that two things are connected.",
            "method": METHOD, "note": NOTE}
