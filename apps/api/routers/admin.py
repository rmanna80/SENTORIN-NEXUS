from __future__ import annotations

import platform
import shutil
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from apps.api.deps import current_user, page, ser
from engines.audio import transcribe as stt
from engines.reasoning import llm
from engines.retrieval import search as retrieval
from engines.vision import analysis as va
from engines.vision import detect, ocr
from nexus_core.config import get_settings
from nexus_core.db import get_db
from nexus_core.models import (
    AnalysisJob,
    AuditCheckpoint,
    AuditEvent,
    Case,
    Contradiction,
    CustodyEvent,
    EvaluationRun,
    Evidence,
    Finding,
    ModelExecution,
    SecurityEvent,
    User,
)
from nexus_core.storage import Vault
from security.audit import verify_audit_chain, verify_custody_chain
from security.authorization import case_for, member_case_ids, require
from security.checkpoints import configured_signer, export_latest, verify_checkpoints

router = APIRouter(tags=["audit, custody & system"])


@router.get("/audit")
def audit_log(case_id: str = "", action: str = "", actor: str = "", limit: int = 100, offset: int = 0,
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Audit events. Auditors/admins/supervisors (audit.read) see their organization's log;
    a case-scoped view additionally requires membership of that case unless the caller is an auditor or admin."""
    require(user, "audit.read")
    q = select(AuditEvent).where(AuditEvent.org_id == user.org_id).order_by(AuditEvent.seq.desc())
    if case_id:
        if user.role.name not in ("auditor", "admin"):
            case_for(db, user, case_id)
        q = q.where(AuditEvent.case_id == case_id)
    elif user.role.name not in ("auditor", "admin"):
        q = q.where((AuditEvent.case_id.in_(member_case_ids(db, user))) | (AuditEvent.actor == user.id))
    if action:
        q = q.where(AuditEvent.action.ilike(f"{action}%"))
    if actor:
        q = q.where(AuditEvent.actor == actor)
    names = {u.id: u.email for u in db.execute(select(User).where(User.org_id == user.org_id)).scalars()}
    return page(db, q, limit, offset, lambda e: ser(e, "seq", "id", "case_id", "actor", "action", "target_type", "target_id", "detail",
                                                    "ip", "at", "hash", actor_email=names.get(e.actor, e.actor)))


@router.get("/audit/verify")
def audit_verify(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The audit chain, then every signed checkpoint against the audit log and all chains of custody."""
    require(user, "audit.read")
    chain = verify_audit_chain(db)
    checkpoints = verify_checkpoints(db)
    return {**chain, "ok": chain["ok"] and checkpoints["ok"], "chain_ok": chain["ok"], "checkpoints": checkpoints,
            "verified_at": datetime.now(UTC).isoformat(),
            "note": ("Hash-chain verification detects edits, deletions and re-ordering. Signed checkpoints detect a chain that "
                     "was rewritten wholesale before the newest checkpoint; keep a copy of the newest checkpoint somewhere "
                     "write-once (scripts/audit_checkpoint.py --export) to detect deletion of the newest checkpoints.")}


@router.get("/audit/checkpoints/latest")
def audit_latest_checkpoint(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The newest signed checkpoint and the public key that verifies it, to keep outside this system."""
    require(user, "audit.read")
    signer = configured_signer()
    return {"checkpoint": export_latest(db), "public_key_pem": signer.public_pem if signer else None,
            "key_id": signer.key_id if signer else None}


@router.get("/chain-of-custody")
def custody_log(evidence_id: str = "", case_id: str = "", limit: int = 200, offset: int = 0,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    if evidence_id:
        ev = db.get(Evidence, evidence_id)
        if ev is None or ev.org_id != user.org_id:
            raise HTTPException(404, "evidence not found")
        case_for(db, user, ev.case_id, "evidence.read")
        q = select(CustodyEvent).where(CustodyEvent.evidence_id == ev.id).order_by(CustodyEvent.seq)
        chain = verify_custody_chain(db, ev.id)
    elif case_id:
        case = case_for(db, user, case_id, "evidence.read")
        q = select(CustodyEvent).where(CustodyEvent.case_id == case.id).order_by(CustodyEvent.seq.desc())
        chain = None
    else:
        raise HTTPException(400, "evidence_id or case_id is required")
    names = {u.id: u.email for u in db.execute(select(User).where(User.org_id == user.org_id)).scalars()}
    out = page(db, q, limit, offset, lambda e: ser(e, "seq", "id", "evidence_id", "actor", "action", "evidence_sha256", "context", "at",
                                                   "prev_event_id", "prev_hash", "hash", actor_label=names.get(e.actor, e.actor)))
    out["chain"] = chain
    return out


@router.get("/security-events")
def security_events(kind: str = "", limit: int = 100, offset: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "system.admin")
    q = select(SecurityEvent).where((SecurityEvent.org_id == user.org_id) | (SecurityEvent.org_id.is_(None))).order_by(SecurityEvent.created_at.desc())
    if kind:
        q = q.where(SecurityEvent.kind == kind)
    return page(db, q, limit, offset, lambda e: ser(e, "id", "kind", "severity", "actor", "ip", "detail", "created_at"))


# ----------------------------------------------------------------------------- system

@router.get("/system/health")
def health(db: Session = Depends(get_db)):
    """Unauthenticated liveness/readiness. Reveals no case data and no configuration detail."""
    try:
        db.execute(text("SELECT 1"))
        ok = True
    except Exception:
        ok = False
    return {"status": "ok" if ok else "degraded", "database": ok, "time": datetime.now(UTC).isoformat()}


def model_inventory() -> list[dict]:
    s = get_settings()
    det_ok, det_detail = detect.status()
    stt_name, stt_version, stt_detail = stt.provider()
    l = llm.status()
    p = detect.model_path()
    return [
        {"task": "object_detection", "name": detect.MODEL_NAME, "version": detect.MODEL_VERSION, "license": detect.MODEL_LICENSE,
         "available": det_ok, "detail": det_detail, "file": str(p.name), "size_bytes": p.stat().st_size if p.exists() else None,
         "sha256_pinned": detect.MODEL_SHA256, "runtime": detect.execution_provider() if det_ok else None},
        {"task": "scene_text_ocr", "name": ocr.scene_engine()[0], "version": ocr.scene_engine()[1], "license": "Apache-2.0",
         "available": ocr.available(), "detail": "photographs and video frames; full image + overlapping upscaled tiles"},
        {"task": "document_ocr", "name": "tesseract", "version": ocr.engine_version(), "license": "Apache-2.0",
         "available": ocr.tesseract_available(), "detail": f"scanned document pages; language: {s.ocr_lang}"},
        {"task": "speech_to_text", "name": stt_name, "version": stt_version, "available": stt_name != "none", "detail": stt_detail,
         "license": {"pocketsphinx": "BSD-2-Clause", "faster-whisper": "MIT (model licence varies)", "whisper-onnx": stt.WHISPER_LICENSE}.get(stt_name, "")},
        {"task": "text_embedding", "name": retrieval.EMBED_MODEL, "version": f"dim={retrieval.DIM}", "license": "n/a (algorithmic, in-repo)",
         "available": True, "detail": "deterministic hashed n-gram vectors; not a neural semantic model"},
        {"task": "image_embedding", "name": va.EMBED_MODEL, "version": "hsv-hist+orientation-grid", "license": "n/a (algorithmic, in-repo)",
         "available": True, "detail": "classical global descriptor; not a semantic model"},
        {"task": "language_model", "name": l.get("model") or "(none)", "version": "", "license": "depends on selected model",
         "available": l["available"], "detail": l["detail"]},
        {"task": "vision_language_model", "name": "(none)", "version": "", "license": "", "available": False,
         "detail": "not integrated: image descriptions are composed from detector/OCR outputs"},
    ]


@router.get("/models")
def models(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "system.admin")
    inv = model_inventory()
    by: dict[str, dict] = {}
    rows = db.execute(select(ModelExecution.model_name, ModelExecution.ok, func.count(), func.avg(ModelExecution.duration_ms),
                             func.max(ModelExecution.created_at))
                      .join(Case, Case.id == ModelExecution.case_id).where(Case.org_id == user.org_id)
                      .group_by(ModelExecution.model_name, ModelExecution.ok)).all()
    for name, ok, n, avg, last in rows:
        d = by.setdefault(name, {"invocations": 0, "failures": 0, "mean_latency_ms": None, "last_used": None})
        d["invocations"] += n
        if ok:
            d["mean_latency_ms"] = round(float(avg or 0), 1)
        else:
            d["failures"] += n
        last_s = last.isoformat() if last else None
        d["last_used"] = max(filter(None, [d["last_used"], last_s]), default=None)
    for m in inv:
        m["usage"] = by.get(m["name"])
    evals = db.execute(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(10)).scalars().all()
    disk = shutil.disk_usage(get_settings().data_dir)
    gpu = _gpu()
    return {"models": inv, "hardware": {"platform": platform.platform(), "python": platform.python_version(), "gpu": gpu,
                                        "disk_free_bytes": disk.free, "disk_total_bytes": disk.total},
            "benchmarks": [ser(e, "id", "suite", "pipeline_config", "model_versions", "metrics", "created_at") for e in evals],
            "external_ai_apis": "none (not implemented in this codebase)"}


def _gpu() -> dict:
    import subprocess

    if not shutil.which("nvidia-smi"):
        return {"present": False, "detail": "no NVIDIA GPU detected (nvidia-smi not found); running on CPU"}
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        return {"present": True, "devices": [dict(zip(("name", "memory_total_mb", "memory_used_mb", "utilization_pct"),
                                                      (x.strip() for x in line.split(",")), strict=False)) for line in out]}
    except Exception as e:  # pragma: no cover
        return {"present": False, "detail": f"nvidia-smi failed: {e}"}


def _checkpoint_status(db: Session) -> dict:
    signer = configured_signer()
    last = db.execute(select(AuditCheckpoint).order_by(AuditCheckpoint.seq.desc()).limit(1)).scalar_one_or_none()
    return {"signing_key": signer.key_id if signer else None, "count": db.execute(select(func.count(AuditCheckpoint.seq))).scalar_one(),
            "latest_signed_at": last.signed_at if last else None}


@router.get("/system/status")
def system_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "system.admin")
    s = get_settings()
    vault = Vault()
    jobs_by = dict(db.execute(select(AnalysisJob.status, func.count()).where(AnalysisJob.org_id == user.org_id).group_by(AnalysisJob.status)).all())
    disk = shutil.disk_usage(s.data_dir)
    return {"environment": s.env, "database_dialect": db.bind.dialect.name, "vault_encrypted_at_rest": vault.encrypted,
            "vault_key_id": vault.ring.current_id if vault.ring else None,
            "vault_bytes": vault.usage_bytes(), "disk_free_bytes": disk.free, "disk_total_bytes": disk.total, "jobs": jobs_by,
            "audit_chain": verify_audit_chain(db), "audit_checkpoints": _checkpoint_status(db), "llm": llm.status(), "malware_scanner": shutil.which("clamdscan") or shutil.which("clamscan") or "not installed",
            "limits": {"max_upload_mb": s.max_upload_mb, "max_image_pixels": s.max_image_pixels, "max_pdf_pages": s.max_pdf_pages,
                       "max_video_frames": s.max_video_frames, "rate_limit_per_minute": s.rate_limit_per_minute},
            "users": db.execute(select(func.count(User.id)).where(User.org_id == user.org_id)).scalar_one()}


@router.get("/command-center")
def command_center(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Dashboard metrics. Every number is a count over database rows the caller is authorized to see."""
    require(user, "case.read")
    ids = member_case_ids(db, user)
    if not ids:
        ids = ["-"]
    cases = db.execute(select(Case).where(Case.id.in_(ids), Case.status != "archived").order_by(Case.updated_at.desc())).scalars().all()
    cnum = {c.id: c.case_number for c in cases}
    ev_status = dict(db.execute(select(Evidence.status, func.count()).where(Evidence.case_id.in_(ids)).group_by(Evidence.status)).all())
    total_ev = sum(ev_status.values())
    recent = db.execute(select(Evidence).where(Evidence.case_id.in_(ids)).order_by(Evidence.uploaded_at.desc()).limit(8)).scalars().all()
    queue = db.execute(select(AnalysisJob).where(AnalysisJob.case_id.in_(ids), AnalysisJob.status.in_(("queued", "running", "paused")))
                       .order_by(AnalysisJob.created_at).limit(15)).scalars().all()
    new_findings = db.execute(select(Finding).where(Finding.case_id.in_(ids), Finding.review_status == "new").order_by(Finding.created_at.desc()).limit(8)).scalars().all()
    pending = db.execute(select(func.count(Finding.id)).where(Finding.case_id.in_(ids), Finding.review_status.in_(("new", "under_review")))).scalar_one()
    contradictions = db.execute(select(Contradiction).where(Contradiction.case_id.in_(ids)).order_by(Contradiction.created_at.desc()).limit(6)).scalars().all()
    since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    activity = db.execute(select(AuditEvent).where(AuditEvent.case_id.in_(ids), AuditEvent.at >= since).order_by(AuditEvent.seq.desc()).limit(12)).scalars().all()
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == user.org_id)).scalars()}
    inv = model_inventory()
    disk = shutil.disk_usage(get_settings().data_dir)
    analyzed = ev_status.get("completed", 0) + ev_status.get("requires_review", 0)
    return {
        "active_cases": [{"id": c.id, "case_number": c.case_number, "title": c.title, "status": c.status, "updated_at": c.updated_at.isoformat(),
                          "is_synthetic": c.is_synthetic} for c in cases[:10]],
        "active_case_count": len(cases),
        "evidence": {"total": total_ev, "by_status": ev_status, "coverage": {"analyzed": analyzed, "total": total_ev}},
        "recent_evidence": [{"id": e.id, "case_id": e.case_id, "case_number": cnum.get(e.case_id), "evidence_number": e.evidence_number,
                             "filename": e.original_filename, "kind": e.kind, "status": e.status, "uploaded_at": e.uploaded_at.isoformat()} for e in recent],
        "processing_queue": [{"id": j.id, "type": j.type, "status": j.status, "case_number": cnum.get(j.case_id), "step": j.params.get("step"),
                              "created_at": j.created_at.isoformat()} for j in queue],
        "queue_depth": db.execute(select(func.count(AnalysisJob.id)).where(AnalysisJob.case_id.in_(ids), AnalysisJob.status.in_(("queued", "running")))).scalar_one(),
        "pending_reviews": pending,
        "new_findings": [{"id": f.id, "case_id": f.case_id, "case_number": cnum.get(f.case_id), "number": f.number, "title": f.title, "category": f.category} for f in new_findings],
        "recent_contradictions": [{"id": c.id, "case_id": c.case_id, "case_number": cnum.get(c.case_id), "kind": c.kind,
                                   "summary": "; ".join(f"{d['slot']}: {d['a']} vs {d['b']}" for d in c.differing)} for c in contradictions],
        "activity": [{"at": a.at, "actor": names.get(a.actor, a.actor), "action": a.action, "case_number": cnum.get(a.case_id)} for a in activity],
        "local_ai": [{"task": m["task"], "name": m["name"], "available": m["available"]} for m in inv],
        "system": {"database": True, "storage_free_bytes": disk.free, "storage_total_bytes": disk.total},
    }
