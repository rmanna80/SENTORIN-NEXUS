from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import coordinator, orchestrator
from apps.api.deps import client_ip, current_user, page, ser
from nexus_core import jobs
from nexus_core.db import get_db
from nexus_core.models import AnalysisJob, Evidence, User
from security.audit import audit
from security.authorization import case_for

router = APIRouter(tags=["analysis"])


class CaseRef(BaseModel):
    case_id: str
    evidence_ids: list[str] | None = None


def _job_out(j: AnalysisJob) -> dict:
    return ser(j, "id", "case_id", "evidence_id", "parent_id", "type", "status", "priority", "params", "error", "attempts",
               "requested_by", "created_at", "started_at", "finished_at",
               result={k: v for k, v in (j.result or {}).items() if k != "traceback"} if j.type != "comprehensive_analysis" else {})


def _job(db: Session, user: User, job_id: str, permission: str = "evidence.read") -> AnalysisJob:
    j = db.get(AnalysisJob, job_id)
    if j is None or j.org_id != user.org_id:
        raise HTTPException(404, "job not found")
    case_for(db, user, j.case_id, permission)
    return j


@router.post("/analysis/comprehensive", status_code=202)
def run_comprehensive(body: CaseRef, request: Request, idempotency_key: str | None = Header(default=None),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """RUN COMPREHENSIVE CASE ANALYSIS. Idempotent per Idempotency-Key; a case has at most one active run."""
    case = case_for(db, user, body.case_id, "analysis.run")
    key = f"comp:{case.id}:{idempotency_key}" if idempotency_key else None
    parent = orchestrator.start(db, org_id=case.org_id, case_id=case.id, requested_by=user.id, idempotency_key=key)
    audit(db, actor=user.id, action="analysis.comprehensive_start", org_id=case.org_id, case_id=case.id, target_type="job",
          target_id=parent.id, ip=client_ip(request))
    db.commit()
    return orchestrator.progress(db, parent)


@router.get("/analysis/comprehensive")
def latest_comprehensive(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    parent = db.execute(select(AnalysisJob).where(AnalysisJob.case_id == case.id, AnalysisJob.type == "comprehensive_analysis")
                        .order_by(AnalysisJob.created_at.desc())).scalars().first()
    if parent is None:
        return {"status": "never_run"}
    return orchestrator.progress(db, parent)


@router.post("/analysis/comprehensive/{job_id}/{action}")
def control_comprehensive(job_id: str, action: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    parent = _job(db, user, job_id, "analysis.run")
    if parent.type != "comprehensive_analysis":
        raise HTTPException(400, "not a comprehensive analysis job")
    if action == "pause":
        if parent.status != "running":
            raise HTTPException(409, f"cannot pause a run that is {parent.status}")
        jobs.pause(db, parent)
    elif action == "resume":
        if parent.status != "paused":
            raise HTTPException(409, f"cannot resume a run that is {parent.status}")
        jobs.resume(db, parent)
    elif action == "cancel":
        if parent.status in jobs.TERMINAL:
            raise HTTPException(409, f"run already {parent.status}")
        jobs.cancel(db, parent)
    else:
        raise HTTPException(404, "unknown action")
    audit(db, actor=user.id, action=f"analysis.comprehensive_{action}", org_id=parent.org_id, case_id=parent.case_id, target_type="job",
          target_id=parent.id, ip=client_ip(request))
    db.commit()
    db.refresh(parent)
    return orchestrator.progress(db, parent)


@router.get("/metrics")
def quality_metrics_(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Quality of the analysis for this case, from its own records. Nothing here scores a person."""
    from agents import quality_metrics

    case = case_for(db, user, case_id, "evidence.read")
    return quality_metrics.case_metrics(db, case.id)


@router.get("/analysis/jobs")
def list_jobs(case_id: str, status: str = "", type: str = "", limit: int = 100, offset: int = 0,
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    q = select(AnalysisJob).where(AnalysisJob.case_id == case.id).order_by(AnalysisJob.created_at.desc())
    if status:
        q = q.where(AnalysisJob.status == status)
    if type:
        q = q.where(AnalysisJob.type == type)
    return page(db, q, limit, offset, _job_out)


@router.get("/analysis/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _job_out(_job(db, user, job_id))


@router.post("/analysis/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j = _job(db, user, job_id, "analysis.run")
    n = jobs.cancel(db, j)
    audit(db, actor=user.id, action="analysis.job_cancel", org_id=j.org_id, case_id=j.case_id, target_type="job", target_id=j.id, ip=client_ip(request))
    db.commit()
    return {"canceled": n}


def _reprocess_kind(kinds: tuple[str, ...]):
    def endpoint(body: CaseRef, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
        case = case_for(db, user, body.case_id, "analysis.run")
        q = select(Evidence).where(Evidence.case_id == case.id, Evidence.kind.in_(kinds), Evidence.duplicate_of_id.is_(None),
                                   Evidence.status.in_(("completed", "requires_review", "failed")))
        if body.evidence_ids:
            q = q.where(Evidence.id.in_(body.evidence_ids))
        out = [coordinator.reprocess(db, ev, user.id).id for ev in db.execute(q).scalars()]
        audit(db, actor=user.id, action="analysis.reprocess", org_id=case.org_id, case_id=case.id, detail={"kinds": kinds, "jobs": len(out)},
              ip=client_ip(request))
        db.commit()
        return {"queued_jobs": out}
    return endpoint


for _path, _kinds in (("images", ("image",)), ("documents", ("document", "data")), ("video", ("video",)), ("audio", ("audio",))):
    router.add_api_route(f"/analysis/{_path}", _reprocess_kind(_kinds), methods=["POST"], status_code=202,
                         summary=f"Re-run the local {_path} pipeline for a case (or selected evidence)", name=f"analyze_{_path}")
