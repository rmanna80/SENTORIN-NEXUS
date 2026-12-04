"""Digital evidence vault object store.

* ``originals/`` is content-addressed by SHA-256 and write-once: ``put_original`` refuses
  to overwrite and marks files read-only. Nothing in the codebase opens an original for writing.
* ``derived/`` holds previews, enhancements, frames, etc. Also write-once per key.
* When NEXUS_VAULT_KEY is configured every object is AES-256-GCM encrypted at rest
  (``security.encryption``); the SHA-256 recorded for evidence is always over the plaintext.

The interface (put/get/exists/delete-derived) is deliberately small so an S3/MinIO backend
can replace the filesystem backend without touching callers. Only the filesystem backend
is implemented and tested today.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import BinaryIO

from security.encryption import decrypt_blob, encrypt_blob, load_vault_key

from .config import get_settings

CHUNK = 1024 * 1024


class VaultError(Exception):
    pass


class Vault:
    def __init__(self, root: Path | None = None, key: bytes | None = None):
        s = get_settings()
        self.root = Path(root or s.vault_dir)
        self.key = key if key is not None else load_vault_key(s.vault_key_b64)
        (self.root / "originals").mkdir(parents=True, exist_ok=True)
        (self.root / "derived").mkdir(parents=True, exist_ok=True)
        (self.root / "incoming").mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ helpers
    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root.resolve()) + os.sep):
            raise VaultError("storage key escapes vault root")
        return p

    @property
    def encrypted(self) -> bool:
        return self.key is not None

    def _write_once(self, key: str, data: bytes) -> None:
        dest = self._path(key)
        if dest.exists():
            return  # content-addressed / deterministic key: identical object already present
        dest.parent.mkdir(parents=True, exist_ok=True)
        blob = encrypt_blob(self.key, data, aad=key.encode()) if self.key else data
        fd, tmp = tempfile.mkstemp(dir=dest.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o440)
        os.replace(tmp, dest)

    # ------------------------------------------------------------------ incoming
    def spool(self, stream: BinaryIO, max_bytes: int) -> tuple[Path, str, int]:
        """Stream an upload to a private temp file while hashing. Returns (path, sha256, size)."""
        h = hashlib.sha256()
        size = 0
        fd, tmp = tempfile.mkstemp(dir=self.root / "incoming")
        try:
            with os.fdopen(fd, "wb") as f:
                while chunk := stream.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise VaultError(f"upload exceeds limit of {max_bytes} bytes")
                    h.update(chunk)
                    f.write(chunk)
        except Exception:
            Path(tmp).unlink(missing_ok=True)
            raise
        return Path(tmp), h.hexdigest(), size

    # ------------------------------------------------------------------ originals
    @staticmethod
    def original_key(sha256: str) -> str:
        return f"originals/{sha256[:2]}/{sha256[2:4]}/{sha256}"

    def put_original(self, src: Path, sha256: str) -> str:
        key = self.original_key(sha256)
        self._write_once(key, src.read_bytes())
        return key

    def quarantine(self, src: Path, sha256: str) -> str:
        key = f"quarantine/{sha256}"
        self._write_once(key, src.read_bytes())
        return key

    # ------------------------------------------------------------------ derived
    def put_derived(self, evidence_id: str, name: str, data: bytes) -> tuple[str, str]:
        digest = hashlib.sha256(data).hexdigest()
        key = f"derived/{evidence_id}/{digest[:16]}_{name}"
        self._write_once(key, data)
        return key, digest

    # ------------------------------------------------------------------ read
    def get(self, key: str) -> bytes:
        p = self._path(key)
        if not p.exists():
            raise VaultError(f"object missing: {key}")
        blob = p.read_bytes()
        return decrypt_blob(self.key, blob, aad=key.encode()) if self.key else blob

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def materialize(self, key: str, suffix: str = "") -> Path:
        """Plaintext temp copy for tools that need a filesystem path (ffmpeg, tesseract).
        Caller must unlink. Created 0600 inside the vault's private incoming dir."""
        fd, tmp = tempfile.mkstemp(dir=self.root / "incoming", suffix=suffix)
        with os.fdopen(fd, "wb") as f:
            f.write(self.get(key))
        return Path(tmp)

    def verify_original(self, key: str, expected_sha256: str) -> tuple[bool, str]:
        try:
            actual = hashlib.sha256(self.get(key)).hexdigest()
        except Exception as e:  # missing or failed authentication tag
            return False, f"unreadable: {e}"
        return actual == expected_sha256, actual

    def usage_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())
