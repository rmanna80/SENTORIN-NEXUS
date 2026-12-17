#!/usr/bin/env python3
"""Backup, verify and restore a SENTORIN NEXUS installation.

    python scripts/backup.py create  /backups/nexus-2026-03-15.nxb
    python scripts/backup.py verify  /backups/nexus-2026-03-15.nxb
    python scripts/backup.py restore /backups/nexus-2026-03-15.nxb --data-dir /srv/nexus-restored

A backup is a tar stream containing the database dump, every vault object exactly as stored
(already AES-256-GCM encrypted when NEXUS_VAULT_KEY is set) and MANIFEST.json with a SHA-256 for
every member plus the audit-chain head hash at backup time. When NEXUS_VAULT_KEY is set the whole
archive is additionally encrypted in authenticated 1 MiB chunks, so the database dump is protected too.
Without the key the archive is written in the clear and the tool says so.

SQLite databases are copied with the online backup API. PostgreSQL uses pg_dump / psql, which must be on PATH.
Stop the API and workers before restoring. Restore never overwrites a non-empty directory.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

from nexus_core.config import get_settings  # noqa: E402
from security.encryption import load_vault_key  # noqa: E402

MAGIC_ENC, MAGIC_PLAIN, CHUNK = b"NXB1ENC\n", b"NXB1RAW\n", 1024 * 1024


class _EncWriter(io.RawIOBase):
    """Authenticated chunked encryption: each chunk is sealed with its index and a last-chunk flag as AAD,
    so truncation, re-ordering and tampering are all detected on read."""

    def __init__(self, f, key: bytes):
        self.f, self.aes, self.salt, self.i, self.buf = f, AESGCM(key), os.urandom(8), 0, b""
        f.write(MAGIC_ENC + self.salt)

    def writable(self):
        return True

    def _seal(self, data: bytes, last: bool):
        nonce = self.salt + struct.pack(">I", self.i)
        ct = self.aes.encrypt(nonce, data, struct.pack(">I?", self.i, last))
        self.f.write(struct.pack(">I?", len(ct), last) + ct)
        self.i += 1

    def write(self, b):
        self.buf += bytes(b)
        while len(self.buf) > CHUNK:
            self._seal(self.buf[:CHUNK], False)
            self.buf = self.buf[CHUNK:]
        return len(b)

    def close(self):
        if not self.closed:
            self._seal(self.buf, True)
            self.buf = b""
        super().close()


class _HashWriter(io.RawIOBase):
    """Unencrypted archives still carry a trailing SHA-256 of the tar stream, so truncation and
    accidental corruption are detected (this is an integrity check, not protection against an attacker)."""

    def __init__(self, f):
        self.f, self.h = f, hashlib.sha256()
        f.write(MAGIC_PLAIN)

    def writable(self):
        return True

    def write(self, b):
        self.h.update(b)
        self.f.write(b)
        return len(b)

    def close(self):
        if not self.closed:
            self.f.write(self.h.digest())
        super().close()


def _dec_stream(f, key: bytes):
    salt, aes, i = f.read(8), AESGCM(key), 0
    while True:
        head = f.read(5)
        if len(head) < 5:
            raise ValueError("backup is truncated: final chunk missing")
        n, last = struct.unpack(">I?", head)
        yield aes.decrypt(salt + struct.pack(">I", i), f.read(n), struct.pack(">I?", i, last))
        i += 1
        if last:
            return


def _open_read(path: Path, key: bytes | None) -> Path:
    """Returns a path to the plain tar (a temp file when the backup is encrypted)."""
    with open(path, "rb") as f:
        magic = f.read(8)
        if magic == MAGIC_PLAIN:
            body = path.stat().st_size - 8 - 32
            if body <= 0:
                raise ValueError("backup is truncated")
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".tar")
            h, left = hashlib.sha256(), body
            while left:
                chunk = f.read(min(CHUNK, left))
                h.update(chunk)
                tmp.write(chunk)
                left -= len(chunk)
            tmp.close()
            if f.read(32) != h.digest():
                Path(tmp.name).unlink()
                raise ValueError("backup is truncated or corrupt: stream digest mismatch")
            return Path(tmp.name)
        if magic != MAGIC_ENC:
            raise ValueError("not a NEXUS backup file")
        if key is None:
            raise ValueError("backup is encrypted: NEXUS_VAULT_KEY is required")
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".tar")
        for chunk in _dec_stream(f, key):
            tmp.write(chunk)
        tmp.close()
        return Path(tmp.name)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _dump_db(url: str, dest: Path) -> str:
    if url.startswith("sqlite"):
        src = sqlite3.connect(url.split("///", 1)[1])
        dst = sqlite3.connect(dest)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        return "sqlite"
    pg = url.replace("postgresql+psycopg2://", "postgresql://")
    subprocess.run(["pg_dump", "--no-owner", "--format=plain", "--file", str(dest), pg], check=True)
    return "postgresql"


def create(out: Path) -> dict:
    s = get_settings()
    key = load_vault_key(s.vault_key_b64)
    from nexus_core.db import session_scope
    from security.audit import verify_audit_chain
    from security.checkpoints import configured_signer, create_checkpoint, export_latest

    with session_scope() as db:
        chain = verify_audit_chain(db)
        signer = configured_signer()
        if signer is not None and chain["ok"]:
            create_checkpoint(db, signer)  # the backup then carries a signed statement of its own logs
        checkpoint = export_latest(db)
    manifest = {"format": 1, "created_at": datetime.now(UTC).isoformat(), "audit_chain": chain,
                "audit_checkpoint": checkpoint, "members": {},
                "vault_objects_encrypted": key is not None, "archive_encrypted": key is not None}
    with tempfile.TemporaryDirectory() as td:
        dump = Path(td) / "database.dump"
        manifest["database"] = _dump_db(s.db_url, dump)
        with open(out, "wb") as raw:
            sink = _HashWriter(raw) if key is None else _EncWriter(raw, key)
            with tarfile.open(fileobj=sink, mode="w|") as tar:
                manifest["members"]["database.dump"] = _sha(dump)
                tar.add(dump, "database.dump")
                for p in sorted(s.vault_dir.rglob("*")):
                    if p.is_file() and "incoming" not in p.relative_to(s.vault_dir).parts:
                        name = "vault/" + p.relative_to(s.vault_dir).as_posix()
                        manifest["members"][name] = _sha(p)
                        tar.add(p, name)
                data = json.dumps(manifest, indent=1).encode()
                info = tarfile.TarInfo("MANIFEST.json")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            sink.close()
    return manifest


def verify(path: Path) -> dict:
    key = load_vault_key(get_settings().vault_key_b64)
    tar_path = _open_read(path, key)
    try:
        seen, manifest = {}, None
        with tarfile.open(tar_path) as tar:
            for m in tar:
                if not m.isfile() or m.name.startswith("/") or ".." in Path(m.name).parts:
                    raise ValueError(f"unsafe member in backup: {m.name}")
                f = tar.extractfile(m)
                if m.name == "MANIFEST.json":
                    manifest = json.load(f)
                else:
                    h = hashlib.sha256()
                    while chunk := f.read(CHUNK):
                        h.update(chunk)
                    seen[m.name] = h.hexdigest()
        if manifest is None:
            raise ValueError("backup has no manifest (incomplete backup)")
        bad = sorted(n for n, h in manifest["members"].items() if seen.get(n) != h)
        extra = sorted(set(seen) - set(manifest["members"]))
        return {"ok": not bad and not extra, "members": len(seen), "mismatched_or_missing": bad, "unexpected": extra, "manifest": manifest}
    finally:
        tar_path.unlink(missing_ok=True)


def restore(path: Path, data_dir: Path, database_url: str = "") -> dict:
    res = verify(path)
    if not res["ok"]:
        raise ValueError(f"backup failed verification: {res['mismatched_or_missing'] or res['unexpected']}")
    if data_dir.exists() and any(data_dir.iterdir()):
        raise ValueError(f"refusing to restore into non-empty directory {data_dir}")
    data_dir.mkdir(parents=True, exist_ok=True)
    tar_path = _open_read(path, load_vault_key(get_settings().vault_key_b64))
    try:
        with tarfile.open(tar_path) as tar:
            for m in tar:
                if m.name == "MANIFEST.json":
                    continue
                target = (data_dir / m.name).resolve()
                if not str(target).startswith(str(data_dir.resolve()) + os.sep):
                    raise ValueError("unsafe path in backup")
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "wb") as out:
                    src = tar.extractfile(m)
                    while chunk := src.read(CHUNK):
                        out.write(chunk)
                if m.name.startswith("vault/"):
                    target.chmod(0o440)
    finally:
        tar_path.unlink(missing_ok=True)
    dump = data_dir / "database.dump"
    if res["manifest"]["database"] == "sqlite":
        dump.rename(data_dir / "nexus.db")
    else:
        if not database_url:
            raise ValueError("--database-url is required to restore a PostgreSQL dump (into an empty database)")
        subprocess.run(["psql", "--quiet", "--set", "ON_ERROR_STOP=1", "--file", str(dump),
                        database_url.replace("postgresql+psycopg2://", "postgresql://")], check=True, stdout=subprocess.DEVNULL)
        dump.unlink()
    return {"restored_to": str(data_dir), "members": res["members"], "audit_head_at_backup": res["manifest"]["audit_chain"].get("head")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("create", "verify", "restore"):
        p = sub.add_parser(name)
        p.add_argument("path", type=Path)
        if name == "restore":
            p.add_argument("--data-dir", type=Path, required=True)
            p.add_argument("--database-url", default="")
    a = ap.parse_args()
    try:
        if a.cmd == "create":
            m = create(a.path)
            print(f"backup written: {a.path} ({len(m['members'])} members, archive encrypted: {m['archive_encrypted']})")
            if not m["archive_encrypted"]:
                print("WARNING: NEXUS_VAULT_KEY is not set - this backup is NOT encrypted. Protect it accordingly.", file=sys.stderr)
        elif a.cmd == "verify":
            r = verify(a.path)
            print(json.dumps({k: v for k, v in r.items() if k != "manifest"}, indent=1))
            return 0 if r["ok"] else 2
        else:
            print(json.dumps(restore(a.path, a.data_dir, a.database_url), indent=1))
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
