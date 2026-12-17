"""Digital evidence vault object store.

* ``originals/`` is content-addressed and write-once: ``put_original`` refuses to overwrite and marks files
  read-only. Nothing in the codebase opens an original for writing.
* ``derived/`` holds previews, enhancements, frames, etc. Also write-once per key.
* When NEXUS_VAULT_KEY is configured (required in production) every new object is written in the NXV2
  streaming envelope format (``security.envelope``): its own data key, wrapped by the vault key, chunked
  AES-256-GCM bound to the object's storage key. Original and quarantine names are then an HMAC of the
  content hash, so the file system does not reveal which known files the vault holds. The SHA-256 recorded
  for evidence is always over the plaintext.
* Objects written before a key was set (plaintext) or in the earlier whole-file format (NXV1) stay readable;
  ``scripts/vault_reencrypt.py`` converts them, and re-wraps objects after a key change.

Reads and writes stream one chunk at a time, so memory use does not grow with the size of the evidence.

The interface (put/open/get/exists) is deliberately small so an S3/MinIO backend can replace the filesystem
backend without touching callers. Only the filesystem backend is implemented and tested today.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import BinaryIO

from security.encryption import MAGIC as NXV1_MAGIC
from security.encryption import decrypt_blob
from security.envelope import MAGIC as NXV2_MAGIC
from security.envelope import EnvelopeError, KeyRing, decrypt_stream, encrypt_stream, load_ring

from .config import get_settings

CHUNK = 1024 * 1024


class VaultError(Exception):
    pass


class Vault:
    def __init__(self, root: Path | None = None, ring: KeyRing | None = None, *, configured: bool = True):
        """``ring`` overrides the configured keys; ``configured=False`` with no ring gives an unencrypted vault
        (development and tests of legacy objects only - production refuses to start without a key)."""
        s = get_settings()
        self.root = Path(root or s.vault_dir)
        self.ring = ring if ring is not None or not configured else load_ring(s.vault_key_b64, s.vault_previous_keys)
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
        return self.ring is not None

    def _write_once(self, key: str, chunks: Iterable[bytes]) -> None:
        dest = self._path(key)
        if dest.exists():
            return  # content-addressed / deterministic key: identical object already present
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dest.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                if self.ring is not None:
                    encrypt_stream(self.ring, key, chunks, f)
                else:
                    for c in chunks:
                        f.write(c)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o440)
            os.replace(tmp, dest)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    @staticmethod
    def _file_chunks(src: Path) -> Iterator[bytes]:
        with open(src, "rb") as f:
            while block := f.read(CHUNK):
                yield block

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
    def object_name(self, sha256: str) -> str:
        """The file name for content with this SHA-256: opaque (an HMAC) when the vault is encrypted."""
        if self.ring is None:
            return sha256
        return hmac.new(self.ring.name_key(), sha256.encode(), hashlib.sha256).hexdigest()

    def original_key(self, sha256: str) -> str:
        name = self.object_name(sha256)
        return f"originals/{name[:2]}/{name[2:4]}/{name}"

    def put_original(self, src: Path, sha256: str) -> str:
        key = self.original_key(sha256)
        self._write_once(key, self._file_chunks(src))
        return key

    def quarantine(self, src: Path, sha256: str) -> str:
        key = f"quarantine/{self.object_name(sha256)}"
        self._write_once(key, self._file_chunks(src))
        return key

    # ------------------------------------------------------------------ derived
    def put_derived(self, evidence_id: str, name: str, data: bytes) -> tuple[str, str]:
        digest = hashlib.sha256(data).hexdigest()
        key = f"derived/{evidence_id}/{digest[:16]}_{name}"
        self._write_once(key, [data])
        return key, digest

    # ------------------------------------------------------------------ read
    def open(self, key: str) -> Iterator[bytes]:
        """Plaintext of an object, chunk by chunk. NXV2 chunks are authenticated before they are yielded;
        NXV1 objects (whole-file format) are decrypted in one piece; plaintext objects are read as they are."""
        p = self._path(key)
        if not p.exists():
            raise VaultError(f"object missing: {key}")
        f = open(p, "rb")  # noqa: SIM115 - closed by the generator
        try:
            magic = f.read(4)
            f.seek(0)
            if magic == NXV2_MAGIC:
                if self.ring is None:
                    raise VaultError(f"{key} is encrypted and no vault key is configured")
                try:
                    yield from decrypt_stream(self.ring, key, f)
                except EnvelopeError as e:
                    raise VaultError(f"{key}: {e}") from e
            elif magic == NXV1_MAGIC:
                if self.ring is None:
                    raise VaultError(f"{key} is encrypted and no vault key is configured")
                blob = f.read()
                for k in (self.ring.current, *self.ring.previous):
                    try:
                        yield decrypt_blob(k, blob, aad=key.encode())
                        return
                    except Exception:  # noqa: S112 - try the next configured key
                        continue
                raise VaultError(f"{key}: NXV1 object does not open with any configured vault key")
            else:
                while block := f.read(CHUNK):
                    yield block
        finally:
            f.close()

    def get(self, key: str) -> bytes:
        """The whole object in memory. For originals of unknown size prefer ``open``."""
        return b"".join(self.open(key))

    def format_of(self, key: str) -> str:
        """``nxv2``, ``nxv1`` or ``plaintext`` (from the first bytes; nothing is decrypted)."""
        with open(self._path(key), "rb") as f:
            magic = f.read(4)
        return {NXV2_MAGIC: "nxv2", NXV1_MAGIC: "nxv1"}.get(magic, "plaintext")

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def materialize(self, key: str, suffix: str = "") -> Path:
        """Plaintext temp copy for tools that need a filesystem path (ffmpeg, tesseract).
        Caller must unlink. Created 0600 inside the vault's private incoming dir."""
        fd, tmp = tempfile.mkstemp(dir=self.root / "incoming", suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as f:
                for block in self.open(key):
                    f.write(block)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return Path(tmp)

    def verify_original(self, key: str, expected_sha256: str) -> tuple[bool, str]:
        h = hashlib.sha256()
        try:
            for block in self.open(key):
                h.update(block)
        except Exception as e:  # missing or failed authentication tag
            return False, f"unreadable: {e}"
        actual = h.hexdigest()
        return actual == expected_sha256, actual

    def usage_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())

    def object_keys(self) -> Iterator[str]:
        """Every stored object (originals, derived, quarantine), as storage keys."""
        for top in ("originals", "derived", "quarantine"):
            base = self.root / top
            if base.is_dir():
                for p in sorted(base.rglob("*")):
                    if p.is_file() and not p.name.startswith("tmp"):
                        yield p.relative_to(self.root).as_posix()
