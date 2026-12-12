"""Case briefing: what someone joining a case should read first, and why.

Everything here is assembled from what is already recorded (evidence, findings, reviews, theories, tasks). Nothing
is generated, summarised by a model or inferred. Evidence is ordered by how many findings rest on it, which is a
statement about the evidence, and the reason is shown next to each item. People are not ordered or assessed.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import case_model
from nexus_core.models import ActionItem, Case, Citation, Evidence, Finding, Hypothesis, InvestigatorNote, User

OPEN = ("new", "under_review")
DECIDED = ("verified", "partially_verified", "rejected", "inconclusive")


def _f(f: Finding, evnum: dict[str, str]) -> dict:
    return {"id": f.id, "number": f.number, "title": f.title, "category": f.category, "review_status": f.review_status,
            "reviewer_notes": f.reviewer_notes, "evidence": sorted({evnum[c.evidence_id] for c in f.citations if c.evidence_id in evnum})}


def briefing(db: Session, case: Case) -> dict:
    evs = db.execute(select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.evidence_number)).scalars().all()
    evnum = {e.id: e.evidence_number for e in evs}
    fs = [f for f in db.execute(select(Finding).where(Finding.case_id == case.id).order_by(Finding.number)).scalars() if f.review_status != "superseded"]
    cited: dict[str, set[str]] = defaultdict(set)
    conflict: dict[str, set[str]] = defaultdict(set)
    for f in fs:
        for c in f.citations:
            cited[c.evidence_id].add(f.id)
            if f.category in ("contradiction", "timeline_discrepancy") and f.review_status != "rejected":
                conflict[c.evidence_id].add(f.id)
    theory_cites = Counter(c.evidence_id for c in db.execute(select(Citation).where(Citation.case_id == case.id, Citation.owner_type == "hypothesis")).scalars())

    def reason(e: Evidence) -> str:
        parts = []
        if cited[e.id]:
            parts.append(f"{len(cited[e.id])} finding(s) rest on it")
        if conflict[e.id]:
            parts.append(f"it is part of {len(conflict[e.id])} unresolved or accepted conflict(s)")
        if theory_cites[e.id]:
            parts.append("a recorded theory cites it")
        return "; ".join(parts)

    read_first = sorted((e for e in evs if cited[e.id] or theory_cites[e.id]), key=lambda e: (-len(cited[e.id]), -len(conflict[e.id]), e.evidence_number))[:12]
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()}
    actions = db.execute(select(ActionItem).where(ActionItem.case_id == case.id, ActionItem.status.in_(("open", "in_progress"))).order_by(ActionItem.number)).scalars().all()
    questions = db.execute(select(InvestigatorNote).where(InvestigatorNote.case_id == case.id, InvestigatorNote.kind == "question").order_by(InvestigatorNote.created_at.desc())).scalars().all()
    hyps = db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id).order_by(Hypothesis.created_at)).scalars().all()
    hist = case_model.history(db, case.id)
    days = sorted({e.uploaded_at.date().isoformat() for e in evs})
    not_cited = [e for e in evs if not cited[e.id] and not theory_cites[e.id] and e.status != "quarantined"]
    return {
        "case": {"case_number": case.case_number, "title": case.title, "category": case.category, "description": case.description, "context": case.context, "status": case.status},
        "counts": {"evidence": len(evs), "by_kind": dict(Counter(e.kind for e in evs)), "findings": len(fs),
                   "awaiting_review": sum(1 for f in fs if f.review_status in OPEN), "decided": sum(1 for f in fs if f.review_status in DECIDED),
                   "evidence_added_from": days[0] if days else None, "evidence_added_to": days[-1] if days else None},
        "read_first": [{"evidence_id": e.id, "evidence_number": e.evidence_number, "filename": e.original_filename, "kind": e.kind, "reason": reason(e)} for e in read_first],
        "read_first_note": "Ordered by how many findings rest on each item. This says where the analysis leans most, not which item matters most.",
        "open_conflicts": [_f(f, evnum) for f in fs if f.category in ("contradiction", "timeline_discrepancy") and f.review_status in OPEN],
        "missing": [_f(f, evnum) for f in fs if f.category == "missing_evidence" and f.review_status != "rejected"],
        "decided": [_f(f, evnum) for f in sorted((f for f in fs if f.review_status in DECIDED), key=lambda f: f.updated_at, reverse=True)[:15]],
        "theories": [{"id": h.id, "statement": h.statement, "status": h.status, "origin": h.origin,
                      "claims": (h.analysis or {}).get("summary", {})} for h in hyps],
        "open_actions": [{"id": a.id, "number": a.number, "kind": a.kind, "title": a.title, "status": a.status, "due_date": a.due_date,
                          "assigned_to": names.get(a.assigned_to_id or "", "")} for a in actions],
        "open_questions": [{"id": n.id, "text": n.text, "author": names.get(n.author_id, ""), "created_at": n.created_at.isoformat()} for n in questions[:20]],
        "not_yet_cited": {"count": len(not_cited), "items": [{"evidence_id": e.id, "evidence_number": e.evidence_number, "filename": e.original_filename} for e in not_cited[:40]],
                          "note": "No finding or theory cites these items. That can mean they are routine, or that nobody has looked at them properly."},
        "recent_changes": hist[-12:][::-1],
        "method": "assembled from recorded evidence, findings, reviews, theories and tasks; no generated text",
    }
