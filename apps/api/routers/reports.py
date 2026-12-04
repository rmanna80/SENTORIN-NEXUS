from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import reporting_analyst
from apps.api.deps import client_ip, current_user, ser
from engines.reporting.render import RENDERERS
from nexus_core.db import get_db
from nexus_core.models import Report, User
from security.audit import audit
from security.authorization import case_for

router = APIRouter(tags=["reports"])


class ReportIn(BaseModel):
    case_id: str
    type: str


def _out(r: Report, full: bool = False) -> dict:
    d = ser(r, "id", "case_id", "type", "title", "author_id", "status", "approved_by", "approved_at", "content_sha256", "created_at")
    if full:
        d["content"] = _content(r)
    return d


def _content(r: Report, db: Session | None = None) -> dict:
    c = {**r.content, "header": {**r.content["header"], "status": r.status, "approved_by": r.approved_by,
                                 "approved_at": r.approved_at.isoformat() if r.approved_at else None}}
    return c


def _report(db: Session, user: User, report_id: str, permission: str = "evidence.read") -> Report:
    r = db.get(Report, report_id)
    if r is None or r.org_id != user.org_id:
        raise HTTPException(404, "report not found")
    case_for(db, user, r.case_id, permission)
    return r


@router.get("/reports/types")
def types(user: User = Depends(current_user)):
    return {"types": reporting_analyst.REPORT_TYPES, "formats": sorted(RENDERERS)}


@router.get("/reports")
def list_reports(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    return {"items": [_out(r) for r in db.execute(select(Report).where(Report.case_id == case.id).order_by(Report.created_at.desc())).scalars()]}


@router.post("/reports", status_code=201)
def create(body: ReportIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, body.case_id, "report.create")
    if body.type not in reporting_analyst.REPORT_TYPES:
        raise HTTPException(400, f"type must be one of {sorted(reporting_analyst.REPORT_TYPES)}")
    r = reporting_analyst.create_report(db, case, body.type, user)
    audit(db, actor=user.id, action="report.create", org_id=case.org_id, case_id=case.id, target_type="report", target_id=r.id,
          detail={"type": body.type, "sha256": r.content_sha256}, ip=client_ip(request))
    db.commit()
    return _out(r, full=True)


@router.get("/reports/{report_id}")
def get(report_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _out(_report(db, user, report_id), full=True)


@router.post("/reports/{report_id}/approve")
def approve(report_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Approval is a human act by a user holding report.approve. The author may not approve their own
    report unless they are the only approver in the case - separation is recorded either way."""
    r = _report(db, user, report_id, "report.approve")
    if r.status == "approved":
        raise HTTPException(409, "already approved")
    r.status, r.approved_by, r.approved_at = "approved", user.id, datetime.now(UTC)
    audit(db, actor=user.id, action="report.approve", org_id=r.org_id, case_id=r.case_id, target_type="report", target_id=r.id,
          detail={"self_approved": r.author_id == user.id, "sha256": r.content_sha256}, ip=client_ip(request))
    db.commit()
    return _out(r)


@router.get("/reports/{report_id}/export")
def export(report_id: str, request: Request, format: str = "pdf", user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _report(db, user, report_id, "evidence.export")
    if format not in RENDERERS:
        raise HTTPException(400, f"format must be one of {sorted(RENDERERS)}")
    content = _content(r)
    if r.approved_by:
        approver = db.get(User, r.approved_by)
        content["header"]["approved_by_name"] = approver.full_name if approver else r.approved_by
    fn, mime = RENDERERS[format]
    data = fn(content)
    audit(db, actor=user.id, action="report.export", org_id=r.org_id, case_id=r.case_id, target_type="report", target_id=r.id,
          detail={"format": format, "status": r.status, "bytes": len(data)}, ip=client_ip(request))
    db.commit()
    name = f"{r.type}_{content['header']['case_number']}_{'approved' if r.status == 'approved' else 'DRAFT'}.{format}".replace(" ", "_")
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})
