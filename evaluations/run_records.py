#!/usr/bin/env python3
"""Evaluation on the second fictional case, "Northgate Supply": a records-heavy matter (ledger, call log, message
export, e-mail, invoices, interviews, photographs) with patterns planted by datasets/synthetic/case_fraud.py.

    python -m evaluations.run_records                 # fresh temporary installation
    python -m evaluations.run_records --keep /path

For each planted pattern the script reports whether a finding states it, quoting the finding. It also reports what
was NOT planted but was reported, so the reader can judge noise. One synthetic case written by the same author as
the detectors: a regression baseline, not field accuracy. The person-name index is switched ON for this run so
that name recall can be measured; it is off by default in an installation.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import shutil
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", type=Path)
    a = ap.parse_args()
    data = a.keep or Path(tempfile.mkdtemp(prefix="nexus-eval-rec-"))
    os.environ.update({"NEXUS_DATA_DIR": str(data), "NEXUS_DATABASE_URL": os.environ.get("NEXUS_EVAL_DATABASE_URL", ""),
                       "NEXUS_LLM_PROVIDER": "none", "NEXUS_PERSON_INDEX": "true"})
    from sqlalchemy import func, select

    import agents.coordinator  # noqa: F401
    import agents.orchestrator  # noqa: F401
    from agents import entity_index
    from datasets.synthetic import case_fraud, loader
    from nexus_core import models as m
    from nexus_core.db import create_all, session_factory

    src = ROOT / "datasets/synthetic/generated_fraud"
    if not (src / "ground_truth.json").exists():
        case_fraud.generate(src)
    gt = json.loads((src / "ground_truth.json").read_text())
    pl = gt["planted"]
    create_all()
    t0 = time.time()
    with session_factory()() as db:
        info = loader.load(db, src, password="Eval-Records-Pass-1", log=lambda *x: None)
        res = loader.process_and_analyse(db, info, log=lambda *x: None)
        elapsed = time.time() - t0
        cid = info["case_id"]
        fs = db.execute(select(m.Finding).where(m.Finding.case_id == cid, m.Finding.review_status != "superseded").order_by(m.Finding.number)).scalars().all()
        used: set[str] = set()

        def hit(*needles: str, cat: str | None = None) -> dict:
            for f in fs:
                if (cat is None or f.category == cat) and all(n.lower() in f.description.lower() for n in needles):
                    used.add(f.id)
                    return {"found": True, "finding": f"F-{f.number}", "category": f.category, "statement": f.description[:260], "citations": len(f.citations or [])}
            return {"found": False}

        s = pl["structuring"]
        planted = {
            "amounts_just_under_approval_limit": hit(f"{s['payments']} of {s['payments']} amounts for '{s['payee']}'", "A limit of 5,000 is stated in the case documents"),
            "same_invoice_paid_twice": hit(pl["duplicate_invoice"]["invoice_no"], "appears on 2 rows", "same amount"),
            "one_bank_account_two_payees": hit(pl["shared_account"]["account"], *pl["shared_account"]["payees"]),
            "vendor_phone_is_a_staff_desk_phone": hit(pl["vendor_phone_is_employee_phone"]["phone"], pl["vendor_phone_is_employee_phone"]["vendor"], pl["vendor_phone_is_employee_phone"]["employee"]),
            "vendor_created_and_approved_by_same_person": hit(pl["self_approval"]["created_by"], "created the record", pl["self_approval"]["vendor"]),
            "calls_shortly_before_each_payment": hit(f"{pl['calls_before_payments']['count']} of", pl["calls_before_payments"]["a"], pl["calls_before_payments"]["b"]),
            "invoice_total_differs_from_ledger": hit(pl["invoice_vs_ledger_amount"], "states a total"),
            "invoice_dated_after_payment": hit(pl["invoice_dated_after_payment"], "is dated"),
            "unusually_large_payment": hit(f"{pl['outlier_payment']['amount']:g}", "unusual"),
            "missing_attachment": hit("Attachment B", cat="missing_evidence"),
            "statements_disagree_on_number_of_payments": hit("count of 'payment'", cat="contradiction"),
            "statement_denies_calls_that_the_call_log_shows": {"found": False, "why": "not attempted: the system does not compare a person's account with records about them "
                                                               "(it has no way to tie a telephone number to the person speaking without assuming it)"},
            "missing_contract_or_purchase_order": {"found": False, "why": "not attempted: nothing in the evidence refers to the contract by a label or file name"},
        }
        unplanned = [{"finding": f"F-{f.number}", "category": f.category, "statement": f.description[:220]} for f in fs if f.id not in used]
        idx = entity_index.index(db, cid)
        names = {i["label"] for i in idx["items"] if i["kind"] == "person"}
        want = set(pl["names"])
        events = dict(db.execute(select(m.Event.kind, func.count()).where(m.Event.case_id == cid).group_by(m.Event.kind)).all())
        tl = db.execute(select(m.Timeline).where(m.Timeline.case_id == cid)).scalars().first()
        cits = [c for f in fs for c in (f.citations or [])]
        out = {
            "case": gt["case"]["title"], "run_at": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"), "analysis_status": res.status,
            "evidence_items": db.execute(select(func.count()).select_from(m.Evidence).where(m.Evidence.case_id == cid)).scalar(),
            "passages": db.execute(select(func.count()).select_from(m.DocumentPassage).where(m.DocumentPassage.case_id == cid)).scalar(),
            "planted_patterns": planted,
            "planted_found": sum(1 for v in planted.values() if v["found"]), "planted_total": len(planted),
            "reported_but_not_planted": unplanned,
            "findings_total": len(fs), "findings_by_category": dict(Counter(f.category for f in fs)), "citations": len(cits),
            "photo_pairs_reported_as_same_scene": sum(1 for f in fs if f.category == "cross_image" and "marking" not in f.title),
            "photo_pairs_that_are_the_same_scene": 0,
            "person_names": {"setting": "NEXUS_PERSON_INDEX=true (the default since 0.7.1)", "expected": len(want), "found": len(names & want),
                             "missed": sorted(want - names), "not_people_or_unexpected": sorted(names - want)},
            "timeline": {"events_by_kind": events, "unaccounted_gaps": len(tl.gaps), "time_conflicts": len(tl.conflicts)},
            "performance": {"load_process_analyse_seconds": round(elapsed, 1), "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)},
            "before_this_version": {"note": "the same files (without the staff directory, added afterwards) run through version 0.4.0",
                                    "planted_found": 2, "same_scene_false_links": 12, "timeline_gaps": 167, "contradiction_findings": 5, "source_dependency_findings": 5},
            "caveat": "one fictional case; detectors and case written by the same author, and the detectors were built after seeing this case fail: "
                      "a regression baseline, not field accuracy",
        }
    (ROOT / "evaluations/results").mkdir(exist_ok=True)
    (ROOT / "evaluations/results/northgate_latest.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    if not a.keep:
        shutil.rmtree(data, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
