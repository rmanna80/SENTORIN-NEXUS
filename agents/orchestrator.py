"""Comprehensive case analysis orchestration (the 16-step investigative reasoning workflow).

The run is a parent job plus one child job per step, chained by dependencies, so:
  * progress shown to the investigator is (completed child jobs / total child jobs) - real work;
  * the run can be paused (queued steps are parked), resumed, canceled and repeated;
  * each step's result is stored and auditable; a failed step fails the run visibly.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from agents import anomaly_analyst, connection_analyst, findings, timeline_analyst, vision_analyst
from agents.hypothesis_analyst import analyze_hypothesis
from nexus_core import jobs
from nexus_core.models import AnalysisJob, Evidence, Finding, Hypothesis, Observation
from nexus_core.storage import Vault
from security.audit import verify_custody_chain

STEPS = [
    ("inventory", "Inventory authorized case evidence and identify incomplete processing"),
    ("provenance", "Validate evidence provenance (hashes and custody chains)"),
    ("cross_image", "Compare photographs within the case"),
    ("timeline", "Reconstruct the documented timeline"),
    ("contradictions", "Compare related records and identify contradictions"),
    ("anomalies", "Identify statistical and structural anomalies"),
    ("hypotheses", "Review investigator theories and challenge them (Hypothesis + Skeptic Analysts)"),
    ("graph", "Construct the evidence graph"),
    ("findings", "Validate citations, reject unsupported conclusions, record findings"),
    ("finalize", "Compile coverage and present findings for human review"),
]
ACTIVE = ("completed", "requires_review")


def start(db: Session, *, org_id: str, case_id: str, requested_by: str, idempotency_key: str | None = None) -> AnalysisJob:
    if idempotency_key:
        ex = db.execute(select(AnalysisJob).where(AnalysisJob.idempotency_key == idempotency_key)).scalar_one_or_none()
        if ex:
            return ex
    running = db.execute(select(AnalysisJob).where(AnalysisJob.case_id == case_id, AnalysisJob.type == "comprehensive_analysis",
                                                   AnalysisJob.status.in_(("running", "paused", "queued")))).scalars().first()
    if running:
        return running
    parent = AnalysisJob(type="comprehensive_analysis", org_id=org_id, case_id=case_id, status="running", requested_by=requested_by,
                         started_at=datetime.now(UTC), idempotency_key=idempotency_key, result={"steps": {}})
    db.add(parent)
    db.flush()
    pending = list(db.execute(select(AnalysisJob.id).where(AnalysisJob.case_id == case_id, AnalysisJob.type == "process_evidence",
                                                           AnalysisJob.status.in_(("queued", "running")))).scalars())
    prev: list[str] = pending
    for i, (name, _) in enumerate(STEPS):
        child = jobs.enqueue(db, type="analysis_step", org_id=org_id, case_id=case_id, parent_id=parent.id, depends_on=prev,
                             params={"step": name, "index": i, "run_even_if_dependency_failed": i == 0}, priority=200 + i,
                             requested_by=requested_by)
        prev = [child.id]
    return parent


def _set(db: Session, parent: AnalysisJob, step: str, data: dict) -> None:
    parent.result = {**parent.result, "steps": {**parent.result.get("steps", {}), step: data}}
    flag_modified(parent, "result")


@jobs.handler("analysis_step")
def run_step(db: Session, job: AnalysisJob) -> dict:
    parent = db.get(AnalysisJob, job.parent_id)
    step, case_id = job.params["step"], job.case_id
    if parent is None or parent.status == "canceled":
        raise jobs.JobCanceled()
    out = STEP_FUNCS[step](db, case_id, parent, job)
    _set(db, parent, step, out)
    if step == "finalize":
        parent.status, parent.finished_at = "succeeded", datetime.now(UTC)
    return out


def _on_step_failure(db: Session, job: AnalysisJob, detail: str) -> None:
    parent = db.get(AnalysisJob, job.parent_id)
    if parent is not None and parent.status not in ("canceled", "succeeded"):
        parent.status, parent.error, parent.finished_at = "failed", f"step '{job.params.get('step')}' failed: {detail}"[:2000], datetime.now(UTC)


jobs.FAILURE_HOOKS["analysis_step"] = _on_step_failure


def _coverage(db: Session, case_id: str) -> dict:
    evs = db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars().all()

    def brief(e: Evidence, why: str = "") -> dict:
        return {"evidence_id": e.id, "evidence_number": e.evidence_number, "filename": e.original_filename, "status": e.status,
                "detail": why or e.status_detail}

    return {
        "total": len(evs),
        "analyzed": [brief(e) for e in evs if e.status in ACTIVE and not e.duplicate_of_id],
        "failed": [brief(e) for e in evs if e.status == "failed"],
        "excluded": [brief(e, "quarantined: " + e.status_detail) for e in evs if e.status == "quarantined"]
                    + [brief(e, "exact duplicate; analysed via the original") for e in evs if e.duplicate_of_id],
        "not_yet_processed": [brief(e) for e in evs if e.status in ("uploaded", "validating", "processing", "analyzing")],
    }


def _inventory(db, case_id, parent, job) -> dict:
    cov = _coverage(db, case_id)
    return {"total": cov["total"], "analyzed": len(cov["analyzed"]), "failed": len(cov["failed"]), "excluded": len(cov["excluded"]),
            "not_yet_processed": len(cov["not_yet_processed"]),
            "by_kind": {k: sum(1 for e in cov["analyzed"] if db.get(Evidence, e["evidence_id"]).kind == k) for k in ("image", "document", "data", "video", "audio")}}


def _provenance(db, case_id, parent, job) -> dict:
    vault = Vault()
    bad_hash, bad_chain, checked = [], [], 0
    for e in db.execute(select(Evidence).where(Evidence.case_id == case_id, Evidence.status.in_(ACTIVE))).scalars():
        jobs.heartbeat(db, job)
        checked += 1
        ok, _ = vault.verify_original(e.storage_key, e.sha256)
        if not ok:
            bad_hash.append(e.evidence_number)
        if not verify_custody_chain(db, e.id)["ok"]:
            bad_chain.append(e.evidence_number)
    if bad_hash:
        raise ValueError(f"stored originals fail SHA-256 verification: {', '.join(bad_hash)}; analysis halted")
    return {"originals_verified": checked, "hash_mismatches": bad_hash, "custody_chain_failures": bad_chain}


def _cross_image(db, case_id, parent, job) -> dict:
    return vision_analyst.cross_image_analysis(db, Vault(), case_id, heartbeat=lambda: jobs.heartbeat(db, job))


def _timeline(db, case_id, parent, job) -> dict:
    tl = timeline_analyst.build_timeline(db, case_id)
    return {"timeline_id": tl.id, "events": tl.event_count, "conflicts": len(tl.conflicts), "unaccounted_intervals": len(tl.gaps),
            "unplaced_expressions": len(tl.unplaced), "timezone_assumed": tl.params.get("timezone_assumed")}


def _contradictions(db, case_id, parent, job) -> dict:
    out = anomaly_analyst.detect_contradictions(db, case_id)
    return {k: v for k, v in out.items() if k != "fingerprints"}


def _anomalies(db, case_id, parent, job) -> dict:
    out = anomaly_analyst.detect_anomalies(db, case_id)
    return {k: v for k, v in out.items() if k != "fingerprints"}


def _hypotheses(db, case_id, parent, job) -> dict:
    res = []
    for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case_id, Hypothesis.status == "open")).scalars():
        a = analyze_hypothesis(db, h)
        res.append({"hypothesis_id": h.id, "summary": a["summary"], "skeptic_challenges": len(a["skeptic"]["challenges"])})
    return {"reviewed": len(res), "results": res}


def _graph(db, case_id, parent, job) -> dict:
    return connection_analyst.build_graph(db, case_id, parent.result.get("steps", {}).get("cross_image"))


def _findings(db, case_id, parent, job) -> dict:
    return findings.generate_findings(db, case_id, parent.result.get("steps", {}).get("cross_image"))


def _finalize(db, case_id, parent, job) -> dict:
    cov = _coverage(db, case_id)
    fs = db.execute(select(Finding).where(Finding.case_id == case_id, Finding.review_status != "superseded")).scalars().all()
    limits = sorted({o.text for o in db.execute(select(Observation).where(Observation.case_id == case_id,
                                                                          Observation.kind == "processing_limitation")).scalars()})
    return {"coverage": cov,
            "findings_by_category": {c: sum(1 for f in fs if f.category == c) for c in sorted({f.category for f in fs})},
            "findings_requiring_review": sum(1 for f in fs if f.review_status in ("new", "under_review")),
            "processing_limitations": limits[:50],
            "note": "All findings are presented for review by an authorized investigator. Nothing here is a conclusion."}


STEP_FUNCS = {"inventory": _inventory, "provenance": _provenance, "cross_image": _cross_image, "timeline": _timeline,
              "contradictions": _contradictions, "anomalies": _anomalies, "hypotheses": _hypotheses, "graph": _graph,
              "findings": _findings, "finalize": _finalize}


def progress(db: Session, parent: AnalysisJob) -> dict:
    children = db.execute(select(AnalysisJob).where(AnalysisJob.parent_id == parent.id).order_by(AnalysisJob.priority)).scalars().all()
    labels = dict(STEPS)
    done = sum(1 for c in children if c.status == "succeeded")
    waiting_on = db.execute(select(AnalysisJob).where(AnalysisJob.case_id == parent.case_id, AnalysisJob.type == "process_evidence",
                                                      AnalysisJob.status.in_(("queued", "running")))).scalars().all()
    return {"job_id": parent.id, "status": parent.status, "error": parent.error, "steps_completed": done, "steps_total": len(children),
            "evidence_jobs_outstanding": len(waiting_on),
            "steps": [{"step": c.params.get("step"), "label": labels.get(c.params.get("step"), ""), "status": c.status, "error": c.error,
                       "started_at": c.started_at.isoformat() if c.started_at else None,
                       "finished_at": c.finished_at.isoformat() if c.finished_at else None} for c in children],
            "started_at": parent.started_at.isoformat() if parent.started_at else None,
            "finished_at": parent.finished_at.isoformat() if parent.finished_at else None,
            "result": parent.result if parent.status == "succeeded" else {"steps": {k: v for k, v in parent.result.get("steps", {}).items() if k != "cross_image"}}}
