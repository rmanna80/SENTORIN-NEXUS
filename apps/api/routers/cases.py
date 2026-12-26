from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from apps.api.deps import client_ip, current_user, page, ser
from engines.records import interview_record as ir
from nexus_core.db import get_db
from nexus_core.models import (
    CASE_STATUSES,
    Case,
    CaseMembership,
    Evidence,
    Finding,
    Hypothesis,
    InvestigatorNote,
    Organization,
    User,
)
from security.audit import audit
from security.authorization import CASE_ACCESS, case_for, member_case_ids, require

router = APIRouter(tags=["cases"])


class CaseIn(BaseModel):
    case_number: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    category: str = Field(default="general", max_length=80)
    context: str = ""


class CasePatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = None
    category: str | None = Field(default=None, max_length=80)
    status: str | None = None
    context: str | None = None


class MemberIn(BaseModel):
    user_id: str
    access: str = "investigator"


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    kind: str = Field(default="note", pattern="^(note|question)$")
    evidence_id: str | None = None


def _case_out(db: Session, c: Case, access: str | None = None) -> dict:
    counts = dict(db.execute(select(Evidence.status, func.count()).where(Evidence.case_id == c.id).group_by(Evidence.status)).all())
    findings = dict(db.execute(select(Finding.review_status, func.count()).where(Finding.case_id == c.id).group_by(Finding.review_status)).all())
    return ser(c, "id", "case_number", "title", "description", "category", "status", "context", "is_synthetic", "created_at",
               "updated_at", "archived_at", "created_by", evidence_counts=counts, evidence_total=sum(counts.values()),
               finding_counts=findings, my_access=access)


@router.get("/cases")
def list_cases(q: str = "", status: str = "", include_archived: bool = False, limit: int = 50, offset: int = 0,
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "case.read")
    ids = member_case_ids(db, user)
    query = select(Case).where(Case.id.in_(ids), Case.org_id == user.org_id).order_by(Case.updated_at.desc())
    if q:
        like = f"%{q}%"
        query = query.where(or_(Case.title.ilike(like), Case.case_number.ilike(like), Case.description.ilike(like)))
    if status:
        query = query.where(Case.status == status)
    elif not include_archived:
        query = query.where(Case.status != "archived")
    return page(db, query, limit, offset, lambda c: _case_out(db, c))


@router.post("/cases", status_code=201)
def create_case(body: CaseIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "case.create")
    if db.execute(select(Case).where(Case.org_id == user.org_id, Case.case_number == body.case_number)).scalar_one_or_none():
        raise HTTPException(409, "case number already exists")
    c = Case(org_id=user.org_id, created_by=user.id, **body.model_dump())
    db.add(c)
    db.flush()
    db.add(CaseMembership(case_id=c.id, user_id=user.id, access="lead", added_by=user.id))
    audit(db, actor=user.id, action="case.create", org_id=user.org_id, case_id=c.id, target_type="case", target_id=c.id,
          detail={"case_number": c.case_number}, ip=client_ip(request))
    db.commit()
    return _case_out(db, c, "lead")


@router.get("/cases/{case_id}")
def get_case(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = case_for(db, user, case_id)
    access = db.execute(select(CaseMembership.access).where(CaseMembership.case_id == c.id, CaseMembership.user_id == user.id)).scalar_one()
    members = db.execute(select(CaseMembership, User).join(User, User.id == CaseMembership.user_id).where(CaseMembership.case_id == c.id)).all()
    return {**_case_out(db, c, access),
            "members": [{"user_id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role.name, "access": m.access} for m, u in members],
            "open_hypotheses": db.execute(select(func.count(Hypothesis.id)).where(Hypothesis.case_id == c.id, Hypothesis.status == "open")).scalar_one()}


@router.get("/cases/{case_id}/argus-reference")
def argus_reference(case_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A label for an ARGUS interview session: this case's number and ID, and nothing from the case. ARGUS puts it
    on the interview record, and an upload of that record into any other case is refused. It is not a credential."""
    c = case_for(db, user, case_id, "evidence.upload")
    if c.status == "archived":
        raise HTTPException(409, "case is archived")
    ref = ir.case_reference(case_id=c.id, case_number=c.case_number, instance=getattr(db.get(Organization, c.org_id), "name", "") or "")
    audit(db, actor=user.id, action="case.argus_reference", org_id=user.org_id, case_id=c.id, target_type="case", target_id=c.id,
          ip=client_ip(request))
    db.commit()
    return ref


@router.patch("/cases/{case_id}")
def patch_case(case_id: str, body: CasePatch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    data = body.model_dump(exclude_none=True)
    c = case_for(db, user, case_id, "case.archive" if data.get("status") == "archived" else "case.update")
    if "status" in data:
        if data["status"] not in CASE_STATUSES:
            raise HTTPException(400, f"status must be one of {CASE_STATUSES}")
        c.archived_at = datetime.now(UTC) if data["status"] == "archived" else None
    for k, v in data.items():
        setattr(c, k, v)
    audit(db, actor=user.id, action="case.update", org_id=user.org_id, case_id=c.id, target_type="case", target_id=c.id,
          detail={"fields": sorted(data)}, ip=client_ip(request))
    db.commit()
    return _case_out(db, c)


@router.post("/cases/{case_id}/members", status_code=201)
def add_member(case_id: str, body: MemberIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = case_for(db, user, case_id, "case.members")
    if body.access not in CASE_ACCESS:
        raise HTTPException(400, f"access must be one of {sorted(CASE_ACCESS)}")
    target = db.get(User, body.user_id)
    if target is None or target.org_id != user.org_id or not target.is_active:
        raise HTTPException(404, "user not found")
    m = db.execute(select(CaseMembership).where(CaseMembership.case_id == c.id, CaseMembership.user_id == target.id)).scalar_one_or_none()
    if m is None:
        m = CaseMembership(case_id=c.id, user_id=target.id, access=body.access, added_by=user.id)
        db.add(m)
    else:
        m.access = body.access
    audit(db, actor=user.id, action="case.member_set", org_id=user.org_id, case_id=c.id, target_type="user", target_id=target.id,
          detail={"access": body.access}, ip=client_ip(request))
    db.commit()
    return {"user_id": target.id, "access": m.access}


@router.delete("/cases/{case_id}/members/{user_id}")
def remove_member(case_id: str, user_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = case_for(db, user, case_id, "case.members")
    m = db.execute(select(CaseMembership).where(CaseMembership.case_id == c.id, CaseMembership.user_id == user_id)).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, "membership not found")
    leads = db.execute(select(func.count()).select_from(CaseMembership).where(CaseMembership.case_id == c.id, CaseMembership.access == "lead")).scalar_one()
    if m.access == "lead" and leads <= 1:
        raise HTTPException(400, "a case must keep at least one lead")
    db.delete(m)
    audit(db, actor=user.id, action="case.member_removed", org_id=user.org_id, case_id=c.id, target_type="user", target_id=user_id, ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.get("/cases/{case_id}/notes")
def list_notes(case_id: str, kind: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = case_for(db, user, case_id)
    q = select(InvestigatorNote).where(InvestigatorNote.case_id == c.id).order_by(InvestigatorNote.created_at.desc())
    if kind:
        q = q.where(InvestigatorNote.kind == kind)
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == user.org_id)).scalars()}
    return {"items": [ser(n, "id", "kind", "text", "evidence_id", "created_at", author=names.get(n.author_id, "")) for n in db.execute(q).scalars()]}


@router.post("/cases/{case_id}/notes", status_code=201)
def add_note(case_id: str, body: NoteIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = case_for(db, user, case_id, "evidence.annotate")
    if body.evidence_id:
        ev = db.get(Evidence, body.evidence_id)
        if ev is None or ev.case_id != c.id:
            raise HTTPException(404, "evidence not found")
    n = InvestigatorNote(org_id=c.org_id, case_id=c.id, author_id=user.id, kind=body.kind, text=body.text, evidence_id=body.evidence_id)
    db.add(n)
    audit(db, actor=user.id, action=f"case.{body.kind}_added", org_id=user.org_id, case_id=c.id, ip=client_ip(request))
    db.commit()
    return ser(n, "id", "kind", "text", "evidence_id", "created_at", author=user.full_name)
