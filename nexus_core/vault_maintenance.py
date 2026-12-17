"""Bring every stored object up to the current vault format and key (``scripts/vault_reencrypt.py``).

* Objects written before a vault key was set (plaintext) or in the earlier whole-file format (NXV1) are
  re-written in NXV2 under the current key.
* NXV2 objects under an earlier key have their data key re-wrapped; their chunks are copied unchanged.
* Originals and quarantined files still named by their plain SHA-256 are moved to their opaque name, and every
  evidence record that points at them is updated.

Every new file is decrypted again and its SHA-256 compared with the plaintext read from the old one before the
old one is replaced, and each evidence item affected gets a ``processing`` entry in its chain of custody. Nothing is
changed in a dry run.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from collections import Counter
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from nexus_core.models import Evidence
from nexus_core.storage import Vault, VaultError
from security.audit import audit, custody
from security.envelope import Header, decrypt_stream, encrypt_stream, rewrap

SERVICE = "system:vault-maintenance"


def _needs_rename(vault: Vault, key: str, records: list[Evidence]) -> str | None:
    """The opaque key an original or quarantined file should move to, if it is still named by its SHA-256."""
    name = key.rsplit("/", 1)[-1]
    if not records or any(r.sha256 != name for r in records):
        return None
    sha = records[0].sha256
    target = vault.original_key(sha) if key.startswith("originals/") else f"quarantine/{vault.object_name(sha)}"
    return target if target != key else None


def _replace(vault: Vault, dest_key: str, tmp: Path) -> None:
    dest = vault._path(dest_key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(tmp, 0o440)
    if dest.exists():
        dest.chmod(0o640)
    os.replace(tmp, dest)


def _plain_sha(vault: Vault, key: str) -> str:
    h = hashlib.sha256()
    for block in vault.open(key):
        h.update(block)
    return h.hexdigest()


def reencrypt(db: Session, vault: Vault, *, dry_run: bool = False, actor: str = SERVICE) -> dict:
    if vault.ring is None:
        raise VaultError("NEXUS_VAULT_KEY is not set: there is no key to encrypt with")
    ring = vault.ring
    by_key: dict[str, list[Evidence]] = {}
    for ev in db.execute(select(Evidence)).scalars():
        by_key.setdefault(ev.storage_key, []).append(ev)

    counts: Counter[str] = Counter()
    problems: list[str] = []
    for key in list(vault.object_keys()):
        fmt = vault.format_of(key)
        records = by_key.get(key, [])
        target = _needs_rename(vault, key, records) if key.startswith(("originals/", "quarantine/")) else None
        if fmt == "nxv2" and target is None:
            with open(vault._path(key), "rb") as f:
                if Header.read(f).kid == ring.current_id:
                    counts["already_current"] += 1
                    continue
        action = "rewrap" if fmt == "nxv2" and target is None else f"{fmt}_to_nxv2"
        counts[action + ("_renamed" if target else "")] += 1
        if dry_run:
            continue
        dest_key = target or key
        dest_dir = vault._path(dest_key).parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=dest_dir)
        tmp = Path(name)
        try:
            expected = _plain_sha(vault, key)
            with os.fdopen(fd, "wb") as out:
                if action == "rewrap":
                    with open(vault._path(key), "rb") as src:
                        rewrap(ring, key, src, out)
                else:
                    encrypt_stream(ring, dest_key, vault.open(key), out)
                out.flush()
                os.fsync(out.fileno())
            h = hashlib.sha256()
            with open(tmp, "rb") as f:
                for block in decrypt_stream(ring, dest_key, f):
                    h.update(block)
            if h.hexdigest() != expected:
                raise VaultError("re-encrypted copy does not match the original's content")
            _replace(vault, dest_key, tmp)
        except Exception as e:  # noqa: BLE001 - reported per object; the others continue
            tmp.unlink(missing_ok=True)
            problems.append(f"{key}: {e}")
            counts["failed"] += 1
            continue
        if target is not None:
            db.execute(update(Evidence).where(Evidence.storage_key == key).values(storage_key=target))
            old = vault._path(key)
            old.chmod(0o640)
            old.unlink()
        for ev in records:
            custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=actor, action="processing",
                    evidence_sha256=ev.sha256,
                    context={"operation": "vault re-encryption", "from": fmt, "to": "nxv2", "key_id": ring.current_id,
                             "renamed": target is not None, "content_sha256_unchanged": True})
        db.commit()
    result = {"dry_run": dry_run, "objects": sum(counts.values()), "counts": dict(counts), "problems": problems,
              "key_id": ring.current_id}
    if not dry_run:
        audit(db, actor=actor, action="vault.reencrypt", target_type="vault", detail={k: v for k, v in result.items() if k != "problems"}
              | {"problems": len(problems)})
        db.commit()
    return result
