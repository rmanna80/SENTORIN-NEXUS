"""The unit workspace for a case: the playbook for a kind of investigation, checked against what the case holds.

Read-only and computed on request. It reports which sorts of evidence are present; it does not judge the case."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agents import records_analyst
from engines.records import conversations as cv
from nexus_core import playbooks as pb
from nexus_core.models import ActionItem, Case, Evidence, Finding, ProtectedDetail


def _signals(db: Session, case: Case) -> dict[str, int]:
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case.id, Evidence.status.in_(("completed", "requires_review")))).scalars()}
    kinds = Counter(e.kind for e in evs.values())
    tables = records_analyst.load_tables(db, case.id, evs) if evs else []
    tk = Counter("messages" if cv.is_messages(t) else t.kind for t in tables)
    return {"documents": kinds.get("document", 0), "images": kinds.get("image", 0), "video": kinds.get("video", 0), "audio": kinds.get("audio", 0),
            "calls": tk.get("calls", 0), "messages": tk.get("messages", 0), "payments": tk.get("payments", 0),
            "tables": sum(n for k, n in tk.items() if k not in ("calls", "messages", "payments"))}


def for_case(db: Session, case: Case, unit: str | None = None) -> dict:
    chosen = case.category if case.category in pb.UNITS else "general"
    uid = unit if unit in pb.UNITS else chosen
    u = pb.UNITS[uid]
    sig = _signals(db, case)
    count = lambda model, *where: db.execute(select(func.count()).select_from(model).where(model.case_id == case.id, *where)).scalar_one()  # noqa: E731
    return {
        "unit": uid, "case_unit": chosen, "name": u["name"], "summary": u["summary"], "units": pb.units(),
        "evidence": [{"signal": s, "label": pb.EVIDENCE[s], "held": sig[s]} for s in u["evidence"]],
        "also_held": [{"signal": s, "label": pb.EVIDENCE[s], "held": n} for s, n in sig.items() if n and s not in u["evidence"]],
        "tools": [{"path": p, "screen": pb.S[p], "use": use} for p, use in u["tools"]],
        "not_built_yet": u["gaps"], "will_not_do": u["wont"],
        "state": {"findings_awaiting_review": count(Finding, Finding.review_status == "new"),
                  "open_tasks": count(ActionItem, ActionItem.status.in_(("open", "in_progress"))),
                  "protected_details": count(ProtectedDetail, ProtectedDetail.removed_at.is_(None))},
        "note": "This is guidance on where to look first for this kind of case. It does not change what analysis runs. 'Held' counts files the system "
                "has read as that sort of evidence; a file it could not read as a table or a message export will not be counted. "
                "Written by the developers from published material, not reviewed by serving investigators.",
    }
