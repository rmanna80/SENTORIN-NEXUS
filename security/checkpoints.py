"""Signed checkpoints over the audit log and every chain of custody.

The hash chains in ``security.audit`` show that a row was edited, deleted or re-ordered, but a database
superuser can rewrite a whole chain and recompute every hash. A checkpoint closes that gap: it records the
audit chain's head and a digest of every custody chain's head, and signs them with an ECDSA P-256 key that
lives outside the database (``NEXUS_AUDIT_SIGNING_KEY``). Rewriting history then changes a head that an
earlier checkpoint signed, and verification names the first checkpoint that no longer matches. Forging a
new checkpoint needs the private key.

After a key change, list the old public key in NEXUS_AUDIT_PREVIOUS_KEYS so older checkpoints still verify.

What a checkpoint does not cover: events written after the newest checkpoint (one interval, default five
minutes), and deletion of the newest checkpoints themselves. Each checkpoint names the digest of the one
before it, so deleting one in the middle is caught; for the tail, copy the newest checkpoint somewhere
write-once now and then (``scripts/audit_checkpoint.py --export``).

Ported from the Panopticon audit sealer (signed checkpoints, ``audit verify``).
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from nexus_core.config import get_settings
from nexus_core.models import AuditCheckpoint, AuditEvent, CustodyEvent, uid
from security.audit import GENESIS, _audit_payload, _custody_payload, _h

DOMAIN = "nexus-audit-checkpoint-v1"


class SigningKeyError(ValueError):
    pass


# ----------------------------------------------------------------------------- keys

def generate_signing_key_b64() -> str:
    """A new P-256 private key, PKCS#8 DER, base64 - the value for NEXUS_AUDIT_SIGNING_KEY."""
    key = ec.generate_private_key(ec.SECP256R1())
    der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return base64.b64encode(der).decode()


def _key_id(public: ec.EllipticCurvePublicKey) -> str:
    spki = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(spki).hexdigest()[:16]


@dataclass(frozen=True)
class Signer:
    private: ec.EllipticCurvePrivateKey

    @classmethod
    def from_b64(cls, value: str) -> Signer:
        try:
            key = serialization.load_der_private_key(base64.b64decode(value, validate=True), password=None)
        except Exception as e:  # noqa: BLE001 - any decoding failure means the setting is wrong
            raise SigningKeyError("NEXUS_AUDIT_SIGNING_KEY is not a base64 PKCS#8 key") from e
        if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
            raise SigningKeyError("NEXUS_AUDIT_SIGNING_KEY must be an ECDSA P-256 key")
        return cls(key)

    @property
    def key_id(self) -> str:
        return _key_id(self.private.public_key())

    @property
    def public_pem(self) -> str:
        return self.private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()

    def sign(self, message: bytes) -> str:
        return base64.b64encode(self.private.sign(message, ec.ECDSA(hashes.SHA256()))).decode()


def configured_signer() -> Signer | None:
    value = get_settings().audit_signing_key_b64
    return Signer.from_b64(value) if value else None


def known_public_keys() -> dict[str, ec.EllipticCurvePublicKey]:
    """Keys whose checkpoints this installation accepts: the current signing key and any earlier ones listed in
    NEXUS_AUDIT_PREVIOUS_KEYS (comma-separated base64 SubjectPublicKeyInfo DER) after a key change."""
    keys: dict[str, ec.EllipticCurvePublicKey] = {}
    signer = configured_signer()
    if signer is not None:
        keys[signer.key_id] = signer.private.public_key()
    for value in filter(None, (v.strip() for v in get_settings().audit_previous_keys.split(","))):
        try:
            public = serialization.load_der_public_key(base64.b64decode(value, validate=True))
        except Exception as e:  # noqa: BLE001
            raise SigningKeyError("an entry in NEXUS_AUDIT_PREVIOUS_KEYS is not a base64 public key") from e
        if not isinstance(public, ec.EllipticCurvePublicKey):
            raise SigningKeyError("NEXUS_AUDIT_PREVIOUS_KEYS entries must be ECDSA public keys")
        keys[_key_id(public)] = public
    return keys


def public_key_b64(public: ec.EllipticCurvePublicKey) -> str:
    """The form NEXUS_AUDIT_PREVIOUS_KEYS takes, for keeping an old key after a change."""
    return base64.b64encode(public.public_bytes(serialization.Encoding.DER,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)).decode()


def verify_signature(public: ec.EllipticCurvePublicKey, message: bytes, signature_b64: str) -> bool:
    try:
        public.verify(base64.b64decode(signature_b64), message, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


# ----------------------------------------------------------------------------- what a checkpoint covers

def _custody_heads(db: Session, up_to_seq: int) -> tuple[dict[str, str], int | None]:
    """Recompute every custody chain up to a global sequence number.

    Returns the head of each evidence item's chain, computed from the stored fields (never trusting the stored
    hash), and the sequence number of the first event whose stored values disagree, if any."""
    heads: dict[str, str] = {}
    last_ids: dict[str, str | None] = {}
    rows = db.execute(select(CustodyEvent).where(CustodyEvent.seq <= up_to_seq).order_by(CustodyEvent.seq)).scalars()
    for e in rows:
        prev = heads.get(e.evidence_id, GENESIS)
        expected = _h(prev, _custody_payload(e))
        if e.prev_hash != prev or e.prev_event_id != last_ids.get(e.evidence_id) or e.hash != expected:
            return heads, e.seq
        heads[e.evidence_id] = expected
        last_ids[e.evidence_id] = e.id
    return heads, None


def custody_root(heads: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(sorted(heads.items()), separators=(",", ":")).encode()).hexdigest()


def checkpoint_message(c: AuditCheckpoint) -> bytes:
    fields = (DOMAIN, c.id, c.audit_seq, c.audit_head, c.custody_seq, c.custody_root, c.custody_chains,
              c.prev_checkpoint_digest, c.signed_at, c.key_id)
    return "|".join(str(f) for f in fields).encode()


def checkpoint_digest(c: AuditCheckpoint) -> str:
    return hashlib.sha256(checkpoint_message(c) + c.signature.encode()).hexdigest()


# ----------------------------------------------------------------------------- writing

def _lock(db: Session) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('audit_checkpoints'))"))


def create_checkpoint(db: Session, signer: Signer, *, force: bool = False,
                      min_interval: timedelta | None = None) -> AuditCheckpoint | None:
    """Sign the current state of the audit log and every custody chain.

    Returns None without writing when nothing changed since the last checkpoint (unless ``force``), or when
    the last checkpoint is younger than ``min_interval``. The caller commits."""
    _lock(db)
    db.flush()
    last = db.execute(select(AuditCheckpoint).order_by(AuditCheckpoint.seq.desc()).limit(1)).scalar_one_or_none()
    now = datetime.now(UTC)
    if last is not None and min_interval is not None and not force:
        if now - datetime.fromisoformat(last.signed_at) < min_interval:
            return None
    head = db.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).scalar_one_or_none()
    audit_seq, audit_head = (head.seq, head.hash) if head else (0, GENESIS)
    custody_seq = db.execute(select(func.max(CustodyEvent.seq))).scalar_one() or 0
    if last is not None and not force and (last.audit_seq, last.custody_seq) == (audit_seq, custody_seq):
        return None
    heads, broken = _custody_heads(db, custody_seq)
    if broken is not None:
        raise RuntimeError(f"custody event {broken} fails verification; refusing to sign a broken chain")
    c = AuditCheckpoint(id=uid(), audit_seq=audit_seq, audit_head=audit_head, custody_seq=custody_seq,
                        custody_root=custody_root(heads), custody_chains=len(heads),
                        prev_checkpoint_digest=checkpoint_digest(last) if last else GENESIS,
                        signed_at=now.isoformat(timespec="microseconds"), key_id=signer.key_id, signature="")
    c.signature = signer.sign(checkpoint_message(c))
    db.add(c)
    db.flush()
    return c


def maybe_checkpoint(db: Session) -> AuditCheckpoint | None:
    """The worker's periodic call: sign a checkpoint when the interval has passed and something changed."""
    signer = configured_signer()
    if signer is None:
        return None
    return create_checkpoint(db, signer, min_interval=timedelta(minutes=get_settings().checkpoint_minutes))


# ----------------------------------------------------------------------------- verifying

def verify_checkpoints(db: Session, keys: dict[str, ec.EllipticCurvePublicKey] | None = None) -> dict:
    """Check every checkpoint's signature, its link to the one before, and that the logs still match it.

    ``keys`` defaults to ``known_public_keys()``. A checkpoint signed by any other key fails: a person who can
    write to the database could otherwise add checkpoints signed with a key of their own."""
    keys = known_public_keys() if keys is None else keys
    checkpoints = list(db.execute(select(AuditCheckpoint).order_by(AuditCheckpoint.seq)).scalars())
    result: dict = {"checkpoints": len(checkpoints), "verified": 0, "ok": True, "checked": bool(keys), "problem": None,
                    "latest": None, "key_ids": sorted(keys)}
    if not checkpoints:
        return result
    if not keys:
        # Nothing can be vouched for either way; reported, not treated as tampering.
        result["problem"] = "no signing key is configured, so the checkpoints were not checked"
        return result

    # One pass over the audit log, remembering the recomputed hash at each checkpointed position.
    wanted = {c.audit_seq for c in checkpoints}
    audit_heads: dict[int, str] = {0: GENESIS}
    prev = GENESIS
    for e in db.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        prev = _h(prev, _audit_payload(e))
        if e.seq in wanted:
            audit_heads[e.seq] = prev

    prev_digest = GENESIS
    for c in checkpoints:
        def fail(problem: str, c: AuditCheckpoint = c) -> dict:
            result.update(ok=False, problem=f"checkpoint {c.seq} ({c.signed_at}): {problem}")
            return result

        if c.prev_checkpoint_digest != prev_digest:
            return fail("the checkpoint before it is missing or was changed")
        public = keys.get(c.key_id)
        if public is None:
            return fail(f"signed by key {c.key_id}, which this installation does not know")
        if not verify_signature(public, checkpoint_message(c), c.signature):
            return fail("the signature does not verify")
        if audit_heads.get(c.audit_seq) != c.audit_head:
            return fail(f"the audit log up to event {c.audit_seq} no longer matches what was signed")
        heads, broken = _custody_heads(db, c.custody_seq)
        if broken is not None:
            return fail(f"custody event {broken} no longer verifies")
        if len(heads) != c.custody_chains or custody_root(heads) != c.custody_root:
            return fail(f"the chains of custody up to event {c.custody_seq} no longer match what was signed")
        result["verified"] += 1
        prev_digest = checkpoint_digest(c)
    last = checkpoints[-1]
    result["latest"] = {"seq": last.seq, "signed_at": last.signed_at, "audit_seq": last.audit_seq,
                        "custody_chains": last.custody_chains, "digest": checkpoint_digest(last)}
    return result


def export_latest(db: Session) -> dict | None:
    """The newest checkpoint as a small JSON document to keep somewhere write-once (paper, WORM, e-mail)."""
    c = db.execute(select(AuditCheckpoint).order_by(AuditCheckpoint.seq.desc()).limit(1)).scalar_one_or_none()
    if c is None:
        return None
    return {"format": DOMAIN, "seq": c.seq, "id": c.id, "audit_seq": c.audit_seq, "audit_head": c.audit_head,
            "custody_seq": c.custody_seq, "custody_root": c.custody_root, "custody_chains": c.custody_chains,
            "prev_checkpoint_digest": c.prev_checkpoint_digest, "signed_at": c.signed_at, "key_id": c.key_id,
            "signature": c.signature, "digest": checkpoint_digest(c)}
