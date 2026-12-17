"""Tamper-evident audit log and chain of custody.

Both logs are hash chains: each row stores the hash of the previous row and
``hash = SHA-256(prev_hash || canonical_json(row fields))``. Editing, deleting or
re-ordering any row breaks verification from that point forward. This is tamper
*evidence*, not tamper *prevention*: an attacker with database write access can still
rewrite the entire chain. Signed checkpoints (``security.checkpoints``) close most of that gap: they sign
the heads with a key kept outside the database, so a rewritten chain no longer matches what was signed.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus_core.models import AuditEvent, CustodyEvent, SecurityEvent, uid

GENESIS = "0" * 64


def _canon(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()


def _h(prev: str, payload: dict) -> str:
    return hashlib.sha256(prev.encode() + _canon(payload)).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _lock_chain(db: Session, table: str) -> None:
    """Serialize appenders so two transactions cannot link to the same previous row."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        from sqlalchemy import text

        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:t))"), {"t": table})


def audit(db: Session, *, actor: str, action: str, org_id: str | None = None, case_id: str | None = None,
          target_type: str = "", target_id: str = "", detail: dict | None = None, ip: str = "") -> AuditEvent:
    _lock_chain(db, "audit_events")
    db.flush()
    last = db.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    payload = dict(id=uid(), org_id=org_id, case_id=case_id, actor=actor, action=action,
                   target_type=target_type, target_id=target_id, detail=detail or {}, ip=ip, at=_now())
    ev = AuditEvent(**payload, prev_hash=prev, hash=_h(prev, payload))
    db.add(ev)
    db.flush()
    return ev


def _audit_payload(e: AuditEvent) -> dict:
    return dict(id=e.id, org_id=e.org_id, case_id=e.case_id, actor=e.actor, action=e.action,
                target_type=e.target_type, target_id=e.target_id, detail=e.detail, ip=e.ip, at=e.at)


def verify_audit_chain(db: Session) -> dict:
    prev = GENESIS
    n = 0
    for e in db.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        n += 1
        if e.prev_hash != prev or e.hash != _h(prev, _audit_payload(e)):
            return {"ok": False, "checked": n, "broken_at_seq": e.seq, "head": prev}
        prev = e.hash
    return {"ok": True, "checked": n, "broken_at_seq": None, "head": prev}


CUSTODY_ACTIONS = {
    "acquisition", "upload", "access", "transfer", "download", "export", "examination",
    "derived_artifact", "hash_verification", "annotation", "processing", "archival", "deletion",
    "quarantine",
}


def custody(db: Session, *, org_id: str, case_id: str, evidence_id: str, actor: str, action: str,
            evidence_sha256: str, context: dict | None = None) -> CustodyEvent:
    if action not in CUSTODY_ACTIONS:
        raise ValueError(f"unknown custody action {action}")
    _lock_chain(db, "custody:" + evidence_id)
    db.flush()
    last = db.execute(
        select(CustodyEvent).where(CustodyEvent.evidence_id == evidence_id).order_by(CustodyEvent.seq.desc()).limit(1)
    ).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    payload = dict(id=uid(), org_id=org_id, case_id=case_id, evidence_id=evidence_id, actor=actor, action=action,
                   evidence_sha256=evidence_sha256, context=context or {}, at=_now(),
                   prev_event_id=last.id if last else None)
    ev = CustodyEvent(**payload, prev_hash=prev, hash=_h(prev, payload))
    db.add(ev)
    db.flush()
    return ev


def _custody_payload(e: CustodyEvent) -> dict:
    return dict(id=e.id, org_id=e.org_id, case_id=e.case_id, evidence_id=e.evidence_id, actor=e.actor,
                action=e.action, evidence_sha256=e.evidence_sha256, context=e.context, at=e.at,
                prev_event_id=e.prev_event_id)


def verify_custody_chain(db: Session, evidence_id: str) -> dict:
    prev, prev_id, n = GENESIS, None, 0
    for e in db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == evidence_id).order_by(CustodyEvent.seq)).scalars():
        n += 1
        if e.prev_hash != prev or e.prev_event_id != prev_id or e.hash != _h(prev, _custody_payload(e)):
            return {"ok": False, "checked": n, "broken_at_event": e.id}
        prev, prev_id = e.hash, e.id
    return {"ok": True, "checked": n, "broken_at_event": None, "head": prev}


def security_event(db: Session, kind: str, *, severity: str = "info", actor: str = "", ip: str = "",
                   org_id: str | None = None, detail: dict | None = None) -> None:
    db.add(SecurityEvent(kind=kind, severity=severity, actor=actor[:254], ip=ip, org_id=org_id, detail=detail or {}))
