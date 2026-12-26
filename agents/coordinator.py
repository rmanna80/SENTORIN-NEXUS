"""Agent 1 - Evidence Coordinator: ingestion, pipeline selection, scheduling, failure tracking."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from agents import document_analyst, media_analyst, vision_analyst
from agents.common import SERVICE, clear_analysis, observe
from engines.records import interview_record as ir
from nexus_core import jobs
from nexus_core.config import get_settings
from nexus_core.models import AnalysisJob, Case, Evidence, EvidenceHash, User
from nexus_core.storage import Vault, VaultError
from security.audit import audit, custody, security_event
from security.uploads import safe_filename, validate_upload


class IngestRejected(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def next_evidence_number(db: Session, case: Case) -> str:
    # atomic increment so concurrent uploads never share a number
    db.execute(update(Case).where(Case.id == case.id).values(evidence_seq=Case.evidence_seq + 1))
    db.flush()
    seq = db.execute(select(Case.evidence_seq).where(Case.id == case.id)).scalar_one()
    return f"EV-{seq:04d}"


def ingest(db: Session, vault: Vault, *, case: Case, user: User, stream: BinaryIO, filename: str, declared_mime: str = "",
           description: str = "", acquisition: dict | None = None, ip: str = "", synthetic: bool = False) -> Evidence:
    s = get_settings()
    name = safe_filename(filename)
    try:
        tmp, sha, size = vault.spool(stream, s.max_upload_mb * 1024 * 1024)
    except VaultError as e:
        security_event(db, "upload_rejected", severity="warning", actor=user.email, ip=ip, org_id=user.org_id,
                       detail={"reason": str(e), "filename": name})
        db.commit()
        raise IngestRejected(str(e), 413) from e
    try:
        if size == 0:
            raise IngestRejected("empty file")
        res = validate_upload(tmp, name)
        record = ir.load(Path(tmp)) if res.ok and res.filetype and res.filetype.type == "json" else None
        if record is not None:                           # an ARGUS interview record: checked before it is stored or numbered
            refused = ir.check(record, case_id=case.id, case_is_synthetic=case.is_synthetic).refuse
            if refused:
                security_event(db, "interview_record_refused", severity="warning", actor=user.email, ip=ip, org_id=user.org_id,
                               detail={"case_id": case.id, "filename": name, "sha256": sha, "reasons": refused})
                db.commit()
                raise IngestRejected("; ".join(refused), 422)
        number = next_evidence_number(db, case)
        ev = Evidence(org_id=case.org_id, case_id=case.id, evidence_number=number, original_filename=name,
                      declared_mime=declared_mime[:120], detected_type=res.filetype.type if res.filetype else "unknown",
                      kind=res.filetype.kind if res.filetype else "other", size_bytes=size, sha256=sha, storage_key="",
                      status="validating", description=description, acquisition=acquisition or {}, uploaded_by=user.id,
                      is_synthetic=synthetic or case.is_synthetic)
        validation = {"warnings": res.warnings, "malware_scan": res.malware_scan, "scanner": res.scanner or None}
        if not res.ok:
            ev.storage_key = vault.quarantine(tmp, sha)
            ev.status, ev.status_detail = "quarantined", "; ".join(res.reasons)
            db.add(ev)
            db.flush()
            db.add(EvidenceHash(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, algorithm="sha256", value=sha))
            custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="quarantine",
                    evidence_sha256=sha, context={"reasons": res.reasons, **validation, "filename": name})
            security_event(db, "evidence_quarantined", severity="warning", actor=user.email, ip=ip, org_id=user.org_id,
                           detail={"evidence_id": ev.id, "reasons": res.reasons})
            audit(db, actor=user.id, action="evidence.quarantine", org_id=ev.org_id, case_id=ev.case_id,
                  target_type="evidence", target_id=ev.id, detail={"reasons": res.reasons}, ip=ip)
            return ev
        ev.storage_key = vault.put_original(tmp, sha)
        original = db.execute(select(Evidence).where(Evidence.case_id == case.id, Evidence.sha256 == sha,
                                                     Evidence.status != "quarantined", Evidence.duplicate_of_id.is_(None))
                              .order_by(Evidence.uploaded_at)).scalars().first()
        ev.status = "uploaded"
        ev.status_detail = "; ".join(res.warnings)
        db.add(ev)
        db.flush()
        db.add(EvidenceHash(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, algorithm="sha256", value=sha))
        if acquisition:
            custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="acquisition",
                    evidence_sha256=sha, context={"as_reported_by_uploader": acquisition})
        custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="upload",
                evidence_sha256=sha, context={"filename": name, "size_bytes": size, "detected_type": ev.detected_type,
                                              "encrypted_at_rest": vault.encrypted,
                                              "vault_format": "nxv2" if vault.encrypted else "plaintext", **validation})
        audit(db, actor=user.id, action="evidence.upload", org_id=ev.org_id, case_id=ev.case_id, target_type="evidence",
              target_id=ev.id, detail={"evidence_number": number, "sha256": sha, "size": size}, ip=ip)
        if original is not None:
            ev.duplicate_of_id = original.id
            ev.status = "completed"
            ev.status_detail = (f"Exact duplicate (identical SHA-256) of {original.evidence_number}; "
                                "analysis results of the original apply and were not recomputed.")
            ev.processed_at = datetime.now(UTC)
            observe(db, ev, kind="duplicate", method="sha256", classification="computed_result",
                    text=f"Byte-identical to {original.evidence_number} ({original.original_filename}).",
                    data={"duplicate_of": original.id, "sha256": sha})
        else:
            jobs.enqueue(db, type="process_evidence", org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id,
                         requested_by=user.id, priority=50)
        return ev
    finally:
        Path(tmp).unlink(missing_ok=True)


PIPELINES = {"image": "image", "document": "document", "data": "document", "video": "video", "audio": "audio"}


@jobs.handler("process_evidence")
def process_evidence(db: Session, job: AnalysisJob) -> dict:
    ev = db.get(Evidence, job.evidence_id)
    if ev is None or ev.status == "quarantined":
        raise ValueError("evidence missing or quarantined")
    vault = Vault()
    ok, actual = vault.verify_original(ev.storage_key, ev.sha256)
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=SERVICE, action="hash_verification",
            evidence_sha256=ev.sha256, context={"match": ok, "computed": actual, "stage": "pre-processing"})
    if not ok:
        security_event(db, "evidence_hash_mismatch", severity="critical", org_id=ev.org_id, detail={"evidence_id": ev.id})
        db.commit()
        raise ValueError("stored original does not match recorded SHA-256; processing refused")
    ev.status = "processing"
    db.commit()
    clear_analysis(db, ev)
    pipeline = PIPELINES.get(ev.kind)
    ev.status = "analyzing"
    db.flush()

    def hb() -> None:
        jobs.heartbeat(db, job)

    if pipeline == "image":
        result = vision_analyst.process_image(db, vault, ev, job.id)
    elif pipeline == "document":
        result = document_analyst.process_document(db, vault, ev, job.id)
    elif pipeline == "video":
        result = media_analyst.process_video(db, vault, ev, job.id, heartbeat=hb)
    elif pipeline == "audio":
        result = media_analyst.process_audio(db, vault, ev, job.id)
    else:
        result = {"review": [f"no analysis pipeline for kind '{ev.kind}'"]}
    review = list(result.get("review", []))
    if ev.status_detail and "does not match detected content type" in ev.status_detail:
        review.append("file extension does not match detected content type")
    ev.status = "requires_review" if review else "completed"
    ev.status_detail = "; ".join(dict.fromkeys(review))
    ev.processed_at = datetime.now(UTC)
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=SERVICE, action="processing",
            evidence_sha256=ev.sha256, context={"pipeline": pipeline, "job_id": job.id, "outcome": ev.status})
    affected = mark_affected_findings(db, ev)
    return {**{k: v for k, v in result.items() if k != "review"}, "review": review, "status": ev.status,
            "findings_possibly_affected": affected}


def _on_process_failure(db: Session, job: AnalysisJob, detail: str) -> None:
    ev = db.get(Evidence, job.evidence_id)
    if ev is not None:
        ev.status, ev.status_detail = "failed", detail[:1000]
        custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=SERVICE, action="processing",
                evidence_sha256=ev.sha256, context={"job_id": job.id, "outcome": "failed", "error": detail[:300]})


jobs.FAILURE_HOOKS["process_evidence"] = _on_process_failure


def mark_affected_findings(db: Session, ev: Evidence) -> int:
    """Incremental re-analysis bookkeeping (see agents.findings.mark_affected)."""
    from agents.findings import mark_affected

    return mark_affected(db, ev)


def reprocess(db: Session, ev: Evidence, requested_by: str) -> AnalysisJob:
    ev.status = "uploaded"
    return jobs.enqueue(db, type="process_evidence", org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id,
                        requested_by=requested_by, priority=60)


def pending_evidence(db: Session, case_id: str) -> list[Evidence]:
    return list(db.execute(select(Evidence).where(Evidence.case_id == case_id,
                                                  Evidence.status.in_(("uploaded", "validating", "processing", "analyzing")))).scalars())
