"""Working the case: leads and tasks, the briefing for someone joining, and the disclosure package."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from apps.api.deps import client_ip, current_user, ser
from nexus_core.config import get_settings
from nexus_core.db import get_db
from nexus_core.models import ACTION_KINDS, ACTION_STATUSES, ActionItem, CaseMembership, Evidence, Finding, ProtectedDetail, User
from security.audit import audit, custody
from security.authorization import case_for

router = APIRouter(tags=["workflow"])
CLOSED = ("done", "not_pursued")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ActionIn(BaseModel):
    case_id: str
    title: str = Field(min_length=3, max_length=300)
    detail: str = Field(default="", max_length=5000)
    kind: str = "task"
    finding_id: str | None = None
    evidence_id: str | None = None
    assigned_to_id: str | None = None
    due_date: str = ""


class ActionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    detail: str | None = Field(default=None, max_length=5000)
    status: str | None = None
    outcome: str | None = Field(default=None, max_length=5000)
    assigned_to_id: str | None = None
    due_date: str | None = None


def _members(db: Session, case_id: str) -> dict[str, str]:
    ids = [m.user_id for m in db.execute(select(CaseMembership).where(CaseMembership.case_id == case_id)).scalars()]
    return {u.id: u.full_name for u in db.execute(select(User).where(User.id.in_(ids))).scalars()} if ids else {}


def _check(db: Session, case_id: str, kind: str | None, due: str | None, assignee: str | None, finding_id: str | None = None, evidence_id: str | None = None) -> None:
    if kind is not None and kind not in ACTION_KINDS:
        raise HTTPException(400, f"kind must be one of {list(ACTION_KINDS)}")
    if due and not _DATE.match(due):
        raise HTTPException(400, "due_date must be YYYY-MM-DD")
    if assignee and assignee not in _members(db, case_id):
        raise HTTPException(400, "a task can only be assigned to a member of this case")
    if finding_id and ((f := db.get(Finding, finding_id)) is None or f.case_id != case_id):
        raise HTTPException(404, "finding not found")
    if evidence_id and ((e := db.get(Evidence, evidence_id)) is None or e.case_id != case_id):
        raise HTTPException(404, "evidence not found")


def _out(a: ActionItem, names: dict[str, str], fnum: dict[str, int] | None = None) -> dict:
    today = datetime.now(UTC).date().isoformat()
    return ser(a, "id", "number", "kind", "title", "detail", "status", "outcome", "finding_id", "evidence_id", "assigned_to_id", "due_date", "history",
               "created_at", "updated_at", assigned_to=names.get(a.assigned_to_id or "", ""), created_by=names.get(a.created_by_id, ""),
               finding_number=(fnum or {}).get(a.finding_id or ""), overdue=bool(a.due_date and a.due_date < today and a.status not in CLOSED))


@router.get("/actions")
def list_actions(case_id: str, status: str = "", finding_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    q = select(ActionItem).where(ActionItem.case_id == case.id).order_by(ActionItem.number)
    if status == "open":
        q = q.where(ActionItem.status.notin_(CLOSED))
    elif status:
        q = q.where(ActionItem.status == status)
    if finding_id:
        q = q.where(ActionItem.finding_id == finding_id)
    items = db.execute(q).scalars().all()
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()}
    fs = db.execute(select(Finding).where(Finding.case_id == case.id, Finding.review_status != "superseded")).scalars().all()
    fnum = {f.id: f.number for f in fs}
    linked = {a.finding_id for a in db.execute(select(ActionItem).where(ActionItem.case_id == case.id)).scalars() if a.finding_id}
    # Findings a reviewer could not settle, with nothing recorded as being done about them.
    loose = [{"id": f.id, "number": f.number, "title": f.title, "review_status": f.review_status, "suggested": f.verification_procedure}
             for f in fs if f.review_status in ("inconclusive", "partially_verified") and f.id not in linked]
    return {"items": [_out(a, names, fnum) for a in items], "members": [{"id": k, "name": v} for k, v in sorted(_members(db, case.id).items(), key=lambda kv: kv[1])],
            "unsettled_findings_without_a_task": loose, "kinds": list(ACTION_KINDS), "statuses": list(ACTION_STATUSES)}


@router.post("/actions", status_code=201)
def create_action(body: ActionIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, body.case_id, "evidence.annotate")
    _check(db, case.id, body.kind, body.due_date, body.assigned_to_id, body.finding_id, body.evidence_id)
    n = (db.execute(select(func.max(ActionItem.number)).where(ActionItem.case_id == case.id)).scalar() or 0) + 1
    a = ActionItem(org_id=case.org_id, case_id=case.id, number=n, kind=body.kind, title=body.title.strip(), detail=body.detail, finding_id=body.finding_id,
                   evidence_id=body.evidence_id, assigned_to_id=body.assigned_to_id, due_date=body.due_date, created_by_id=user.id,
                   history=[{"at": datetime.now(UTC).isoformat(), "by": user.id, "change": "created"}])
    db.add(a)
    db.flush()          # the id must exist before it is written into the hash-chained audit record
    audit(db, actor=user.id, action="action.created", org_id=case.org_id, case_id=case.id, target_type="action", target_id=a.id, ip=client_ip(request))
    db.commit()
    return _out(a, {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()})


@router.patch("/actions/{action_id}")
def update_action(action_id: str, body: ActionPatch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a = db.get(ActionItem, action_id)
    if a is None:
        raise HTTPException(404, "not found")
    case = case_for(db, user, a.case_id, "evidence.annotate")
    _check(db, case.id, None, body.due_date, body.assigned_to_id)
    if body.status is not None and body.status not in ACTION_STATUSES:
        raise HTTPException(400, f"status must be one of {list(ACTION_STATUSES)}")
    new_status = body.status or a.status
    outcome = body.outcome if body.outcome is not None else a.outcome
    if new_status in CLOSED and len(outcome.strip()) < 10:
        raise HTTPException(400, "write what was done or why it was not pursued (at least 10 characters) before closing")
    changes = {}
    for field in ("title", "detail", "status", "outcome", "assigned_to_id", "due_date"):
        v = getattr(body, field)
        if v is not None and v != getattr(a, field):
            changes[field] = {"from": getattr(a, field), "to": v}
            setattr(a, field, v)
    if changes:
        a.history = [*a.history, {"at": datetime.now(UTC).isoformat(), "by": user.id, "change": changes}]     # previous values are kept, never overwritten
        audit(db, actor=user.id, action="action.updated", org_id=case.org_id, case_id=case.id, target_type="action", target_id=a.id,
              detail={"fields": sorted(changes)}, ip=client_ip(request))
    db.commit()
    return _out(a, {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()})


@router.get("/briefing")
def briefing_(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What someone joining the case should read first. Assembled from recorded material; no generated text."""
    from agents import briefing

    case = case_for(db, user, case_id, "evidence.read")
    return briefing.briefing(db, case)


@router.get("/disclosure/estimate")
def disclosure_estimate(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from agents import disclosure

    case = case_for(db, user, case_id, "evidence.export")
    return {**disclosure.estimate(db, case), "limit_bytes": get_settings().disclosure_max_bytes}


@router.get("/disclosure/package")
def disclosure_package(case_id: str, request: Request, originals: bool = True, redacted: bool = False, include_unchecked: bool = False,
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A zip of originals, hash manifest, custody log and every finding. Complete by design; every file's export is recorded.
    With redacted=true the package holds redacted copies instead of originals (see /redactions); files that cannot be
    checked by reading are withheld unless include_unchecked=true."""
    from agents import disclosure

    case = case_for(db, user, case_id, "evidence.export")
    est = disclosure.estimate(db, case)
    if originals and est["bytes"] > get_settings().disclosure_max_bytes:
        raise HTTPException(413, f"originals total {est['bytes']} bytes, over the {get_settings().disclosure_max_bytes}-byte limit set for one package "
                                 "(NEXUS_DISCLOSURE_MAX_BYTES); raise the limit, or request originals=false for the manifest and records")
    # Built in a file beside the vault (not in memory, and not in /tmp, which is memory-backed under docker-compose).
    tmp_dir = Path(get_settings().data_dir) / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    if originals and shutil.disk_usage(tmp_dir).free < est["bytes"] * 1.1 + 64 * 1024 * 1024:
        raise HTTPException(507, "not enough free disk space beside the vault to build this package; free some space or request originals=false")
    fd, name_tmp = tempfile.mkstemp(prefix="disclosure-", suffix=".zip", dir=tmp_dir)
    os.close(fd)
    path = Path(name_tmp)
    try:
        _, summary = disclosure.build(db, case, user, include_originals=originals, out=path, redact=redacted, include_unchecked=redacted and include_unchecked)
    except ValueError as e:
        path.unlink(missing_ok=True)
        audit(db, actor=user.id, action="disclosure.failed", org_id=case.org_id, case_id=case.id, detail={"reason": str(e), "redacted": redacted}, ip=client_ip(request))
        db.commit()
        raise HTTPException(409, str(e)) from e
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    size = path.stat().st_size
    if originals:
        for ev in db.execute(select(Evidence).where(Evidence.case_id == case.id, Evidence.status != "quarantined").order_by(Evidence.evidence_number)).scalars():
            custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="export", evidence_sha256=ev.sha256,
                    context={"package_manifest_sha256": summary["manifest_sha256"], "ip": client_ip(request), **({"redacted_copy": True} if redacted else {})})
    audit(db, actor=user.id, action="disclosure.export", org_id=case.org_id, case_id=case.id, target_type="case", target_id=case.id,
          detail={**summary, "bytes": size}, ip=client_ip(request))
    db.commit()
    kind = "disclosure_REDACTED" if redacted else "disclosure"
    name = f"{kind}_{re.sub(r'[^A-Za-z0-9._-]+', '_', case.case_number)}_{summary['produced_at'][:10]}.zip"
    return FileResponse(path, media_type="application/zip", filename=name, headers={"X-Manifest-SHA256": summary["manifest_sha256"]},
                        background=BackgroundTask(path.unlink, missing_ok=True))



# --------------------------------------------------------------------------- protected details (redaction)

class ProtectedIn(BaseModel):
    case_id: str
    text: str = Field(min_length=1, max_length=300)
    category: str = "other"
    note: str = Field(default="", max_length=300)


def _protected(p: ProtectedDetail, names: dict[str, str]) -> dict:
    return {"id": p.id, "text": p.text, "category": p.category, "note": p.note, "created_by": names.get(p.created_by_id, ""), "created_at": p.created_at.isoformat()}


@router.get("/redactions")
def list_protected(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Details that must not appear in a redacted copy. Visible only to people who may export from this case."""
    from agents import disclosure
    from engines import redaction as rd

    case = case_for(db, user, case_id, "evidence.export")
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()}
    return {"items": [_protected(p, names) for p in disclosure.protected_details(db, case)], "categories": rd.CATEGORIES,
            "note": "Redaction applies to copies in a redacted disclosure package. Originals and what the case team sees are not changed."}


@router.post("/redactions", status_code=201)
def add_protected(body: ProtectedIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from agents import disclosure
    from engines import redaction as rd

    case = case_for(db, user, body.case_id, "evidence.export")
    text = " ".join(body.text.split())
    if body.category not in rd.CATEGORIES:
        raise HTTPException(422, f"category must be one of: {', '.join(rd.CATEGORIES)}")
    if not rd.usable(text):
        raise HTTPException(422, "a protected detail needs at least three letters or digits; anything shorter would blank out ordinary text")
    if any(p.text.lower() == text.lower() for p in disclosure.protected_details(db, case)):
        raise HTTPException(409, "that detail is already protected in this case")
    p = ProtectedDetail(org_id=case.org_id, case_id=case.id, text=text, category=body.category, note=body.note.strip(), created_by_id=user.id)
    db.add(p)
    db.flush()
    # the audit log is read by people outside the case team, so it records that a detail was added, not the detail
    audit(db, actor=user.id, action="redaction.add", org_id=case.org_id, case_id=case.id, target_type="protected_detail", target_id=p.id,
          detail={"category": p.category}, ip=client_ip(request))
    db.commit()
    return _protected(p, {user.id: user.full_name})


@router.delete("/redactions/{detail_id}")
def remove_protected(detail_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(ProtectedDetail, detail_id)
    if not p or p.removed_at is not None:
        raise HTTPException(404, "not found")
    case = case_for(db, user, p.case_id, "evidence.export")
    p.removed_at, p.removed_by_id = datetime.now(UTC), user.id
    audit(db, actor=user.id, action="redaction.remove", org_id=case.org_id, case_id=case.id, target_type="protected_detail", target_id=p.id,
          detail={"category": p.category}, ip=client_ip(request))
    db.commit()
    return {"removed": True}


@router.get("/redactions/preview")
def preview_redaction(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What a redacted package would do with each item, before producing one."""
    from agents import disclosure

    case = case_for(db, user, case_id, "evidence.export")
    return disclosure.preview(db, case)
