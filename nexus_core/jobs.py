"""Durable, database-backed job queue.

Chosen over Celery/Redis for the MVP because (a) jobs must survive restarts and be
auditable alongside the evidence they touch, (b) job state is what the UI's progress
indicators are computed from, and (c) it removes a moving part from air-gapped installs.
Workers claim jobs with an atomic compare-and-set UPDATE, so any number of worker
processes can run against the same database. On PostgreSQL this is safe under
READ COMMITTED; SQLite serialises writers.
"""
from __future__ import annotations

import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .config import get_settings
from .db import session_factory
from .models import AnalysisJob

Handler = Callable[[Session, AnalysisJob], dict]
HANDLERS: dict[str, Handler] = {}
TERMINAL = ("succeeded", "failed", "canceled")


class JobCanceled(Exception):
    pass


def handler(job_type: str):
    def deco(fn: Handler) -> Handler:
        HANDLERS[job_type] = fn
        return fn
    return deco


def _now() -> datetime:
    return datetime.now(UTC)


def enqueue(db: Session, *, type: str, org_id: str, case_id: str, evidence_id: str | None = None,
            params: dict | None = None, depends_on: list[str] | None = None, parent_id: str | None = None,
            priority: int = 100, requested_by: str = "system", idempotency_key: str | None = None) -> AnalysisJob:
    if idempotency_key:
        existing = db.execute(select(AnalysisJob).where(AnalysisJob.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            return existing
    job = AnalysisJob(type=type, org_id=org_id, case_id=case_id, evidence_id=evidence_id, params=params or {},
                      depends_on=depends_on or [], parent_id=parent_id, priority=priority, requested_by=requested_by,
                      idempotency_key=idempotency_key, max_attempts=get_settings().job_max_attempts)
    db.add(job)
    db.flush()
    return job


def _deps_state(db: Session, job: AnalysisJob) -> str:
    if not job.depends_on:
        return "ready"
    states = list(db.execute(select(AnalysisJob.status).where(AnalysisJob.id.in_(job.depends_on))).scalars())
    if len(states) < len(job.depends_on) or any(s in ("failed", "canceled") for s in states):
        return "blocked"
    return "ready" if all(s == "succeeded" for s in states) else "waiting"


def claim(db: Session, worker: str) -> AnalysisJob | None:
    reap_stale(db)
    cands = db.execute(select(AnalysisJob).where(AnalysisJob.status == "queued")
                       .order_by(AnalysisJob.priority, AnalysisJob.created_at).limit(50)).scalars().all()
    for job in cands:
        state = _deps_state(db, job)
        if state == "waiting":
            continue
        if state == "blocked":
            if job.params.get("run_even_if_dependency_failed"):
                pass
            else:
                db.execute(update(AnalysisJob).where(AnalysisJob.id == job.id, AnalysisJob.status == "queued")
                           .values(status="failed", error="a prerequisite job failed or was canceled", finished_at=_now()))
                db.commit()
                continue
        res = db.execute(update(AnalysisJob).where(AnalysisJob.id == job.id, AnalysisJob.status == "queued")
                         .values(status="running", worker=worker, started_at=_now(), heartbeat_at=_now(),
                                 attempts=AnalysisJob.attempts + 1))
        db.commit()
        if res.rowcount == 1:  # type: ignore[attr-defined]
            db.refresh(job)
            return job
    return None


def reap_stale(db: Session) -> int:
    """Requeue (or fail) jobs whose worker died mid-run."""
    cutoff = _now() - timedelta(seconds=get_settings().job_timeout_seconds)
    n = 0
    for job in db.execute(select(AnalysisJob).where(AnalysisJob.status == "running", AnalysisJob.heartbeat_at < cutoff)).scalars():
        n += 1
        if job.attempts >= job.max_attempts:
            job.status, job.error, job.finished_at = "failed", "worker heartbeat lost; attempts exhausted", _now()
        else:
            job.status, job.error = "queued", "worker heartbeat lost; requeued"
    if n:
        db.commit()
    return n


def heartbeat(db: Session, job: AnalysisJob) -> None:
    """Called by long handlers between units of work; raises if the job was canceled."""
    status = db.execute(select(AnalysisJob.status).where(AnalysisJob.id == job.id)).scalar_one()
    if status == "canceled":
        raise JobCanceled()
    db.execute(update(AnalysisJob).where(AnalysisJob.id == job.id).values(heartbeat_at=_now()))


def run_one(worker: str = "inline") -> bool:
    """Claim and execute a single job. Returns False when the queue has nothing runnable."""
    Session_ = session_factory()
    with Session_() as db:
        job = claim(db, worker)
        if job is None:
            return False
        job_id, job_type = job.id, job.type
    with Session_() as db:
        job = db.get(AnalysisJob, job_id)
        fn = HANDLERS.get(job_type)
        try:
            if fn is None:
                raise RuntimeError(f"no handler registered for job type {job_type!r}")
            result = fn(db, job) or {}
            current = db.execute(select(AnalysisJob.status).where(AnalysisJob.id == job_id)).scalar_one()
            if current == "canceled":
                db.rollback()
                return True
            job.status, job.result, job.error, job.finished_at = "succeeded", result, "", _now()
            db.commit()
        except JobCanceled:
            db.rollback()
        except Exception as e:
            db.rollback()
            job = db.get(AnalysisJob, job_id)
            detail = f"{type(e).__name__}: {e}"
            retriable = job.attempts < job.max_attempts and not isinstance(e, (ValueError, PermissionError))
            job.error = detail[:2000]
            job.result = {"traceback": traceback.format_exc()[-4000:]}
            if retriable:
                job.status = "queued"
            else:
                job.status, job.finished_at = "failed", _now()
                on_fail = FAILURE_HOOKS.get(job_type)
                if on_fail:
                    try:
                        on_fail(db, job, detail)
                    except Exception:  # pragma: no cover - never mask the original failure
                        db.rollback()
                        job = db.get(AnalysisJob, job_id)
                        job.status, job.error, job.finished_at = "failed", detail[:2000], _now()
            db.commit()
    return True


FAILURE_HOOKS: dict[str, Callable[[Session, AnalysisJob, str], None]] = {}


def drain(max_jobs: int = 10_000, worker: str = "inline") -> int:
    n = 0
    while n < max_jobs and run_one(worker):
        n += 1
    return n


def cancel(db: Session, job: AnalysisJob) -> int:
    ids = [job.id] + list(db.execute(select(AnalysisJob.id).where(AnalysisJob.parent_id == job.id)).scalars())
    res = db.execute(update(AnalysisJob).where(AnalysisJob.id.in_(ids), AnalysisJob.status.in_(("queued", "running", "paused")))
                     .values(status="canceled", finished_at=_now()))
    return res.rowcount  # type: ignore[attr-defined]


def pause(db: Session, parent: AnalysisJob) -> int:
    res = db.execute(update(AnalysisJob).where(AnalysisJob.parent_id == parent.id, AnalysisJob.status == "queued").values(status="paused"))
    if parent.status in ("queued", "running"):
        parent.status = "paused"
    return res.rowcount  # type: ignore[attr-defined]


def resume(db: Session, parent: AnalysisJob) -> int:
    res = db.execute(update(AnalysisJob).where(AnalysisJob.parent_id == parent.id, AnalysisJob.status == "paused").values(status="queued"))
    if parent.status == "paused":
        parent.status = "running"
    return res.rowcount  # type: ignore[attr-defined]
