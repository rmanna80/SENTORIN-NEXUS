#!/usr/bin/env python3
"""Add names of people to the identifier index for evidence that was processed while the names index was off.

    python scripts/index_names.py                 # every case
    python scripts/index_names.py --case <id>     # one case
    python scripts/index_names.py --dry-run       # count only, change nothing

Reads the text already stored for each passage and applies the same pattern rules used at upload time. Originals are
not touched and nothing is re-analysed. Safe to run again: a name already recorded at the same place is skipped.
Writes one audit event per case. Afterwards run the case analysis again if the connections graph should include names.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from engines.documents.extract import extract_entities  # noqa: E402
from nexus_core.config import get_settings  # noqa: E402
from nexus_core.db import session_factory  # noqa: E402
from nexus_core.models import DocumentPassage, ExtractedEntity  # noqa: E402
from security.audit import audit  # noqa: E402

METHOD = "pattern-rules-v1"


def run(case_id: str | None = None, dry_run: bool = False) -> dict[str, int]:
    added: Counter = Counter()
    with session_factory()() as db:
        have = {(pid, start) for pid, start in db.execute(
            select(ExtractedEntity.passage_id, ExtractedEntity.char_start).where(ExtractedEntity.type == "person"))}
        q = select(DocumentPassage)
        if case_id:
            q = q.where(DocumentPassage.case_id == case_id)
        orgs: dict[str, str] = {}
        for p in db.execute(q).scalars():
            for e in extract_entities(p.text, persons=True):
                if e.type != "person" or (p.id, e.start) in have:
                    continue
                have.add((p.id, e.start))
                added[p.case_id] += 1
                orgs[p.case_id] = p.org_id
                if not dry_run:
                    db.add(ExtractedEntity(org_id=p.org_id, case_id=p.case_id, evidence_id=p.evidence_id, passage_id=p.id, type="person",
                                           value=e.value[:500], normalized=e.normalized[:500], char_start=e.start, char_end=e.end, method=METHOD))
        if not dry_run:
            for cid, n in added.items():
                audit(db, actor="system:index_names", action="entities.index_names", org_id=orgs[cid], case_id=cid,
                      target_type="case", target_id=cid, detail={"mentions_added": n, "method": METHOD})
            db.commit()
    return dict(added)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--case")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not get_settings().person_index:
        print("The names index is switched off (NEXUS_PERSON_INDEX=false). Nothing done.")
        return 1
    out = run(a.case, a.dry_run)
    verb = "would be added" if a.dry_run else "added"
    for cid, n in sorted(out.items()):
        print(f"case {cid}: {n} mention(s) of names {verb}")
    print(f"{sum(out.values())} in total across {len(out)} case(s)." if out else "No new names found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
