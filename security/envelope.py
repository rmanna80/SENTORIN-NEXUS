"""NXV2: streaming envelope encryption for vault objects (ported from Panopticon's PANO-ENC v1).

Layout of one object::

    "NXV2" | version (1) | chunk size (4) | key id length (1) | key id | wrapped key length (2) | wrapped key
    | chunk 0 | chunk 1 | ... | final chunk

* Every object has its own random 256-bit data key. It is stored in the header wrapped (AES-256-GCM) by the vault
  key that the header names, with the object's storage key bound in as associated data, so a wrapped key copied
  to another object does not open it.
* The content is cut into chunks (1 MiB of plaintext by default), each AES-256-GCM encrypted with nonce
  ``0x00000000 || chunk index`` and associated data ``SHA-256(fixed header fields || storage key) || index ||
  final flag`` (the STREAM construction). Reordering, dropping, truncating or extending chunks fails
  authentication; so does moving the file to another storage key. Exactly one chunk carries the final flag,
  even for empty content.
* The wrapped key is *not* part of the chunks' associated data, so a key change only rewrites the header:
  ``rewrap`` copies the chunks byte for byte without decrypting them.

Memory use is one chunk, whatever the size of the object.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"NXV2"
VERSION = 2
CHUNK_SIZE = 1 << 20
TAG = 16
_FIXED = struct.Struct(">4sBI")


class EnvelopeError(ValueError):
    """Malformed, tampered, truncated, moved, or encrypted under a key that is not available."""


def key_id(kek: bytes) -> str:
    """A short, stable name for a vault key (not secret: it identifies, it does not reveal)."""
    return hashlib.sha256(b"nexus-vault-key-id|" + kek).hexdigest()[:16]


@dataclass(frozen=True)
class KeyRing:
    """The current vault key, which encrypts, and earlier ones, which only decrypt (after a key change)."""
    current: bytes
    previous: tuple[bytes, ...] = ()

    @property
    def current_id(self) -> str:
        return key_id(self.current)

    def find(self, kid: str) -> bytes | None:
        for k in (self.current, *self.previous):
            if key_id(k) == kid:
                return k
        return None

    def name_key(self) -> bytes:
        """Key for opaque object names (HMAC), derived so that it is never used for encryption."""
        return hashlib.sha256(b"nexus-vault-object-names|" + self.current).digest()


def _dek_aad(storage_key: str, kid: str) -> bytes:
    return b"nexus-dek|" + storage_key.encode() + b"|" + kid.encode()


def _nonce(index: int) -> bytes:
    return b"\x00\x00\x00\x00" + index.to_bytes(8, "big")


@dataclass(frozen=True)
class Header:
    chunk_size: int
    kid: str
    wrapped: bytes  # nonce (12) || AES-GCM(KEK, DEK)

    def fixed(self) -> bytes:
        return _FIXED.pack(MAGIC, VERSION, self.chunk_size)

    def encode(self) -> bytes:
        kid = self.kid.encode()
        return self.fixed() + bytes([len(kid)]) + kid + len(self.wrapped).to_bytes(2, "big") + self.wrapped

    def chunk_aad_base(self, storage_key: str) -> bytes:
        return hashlib.sha256(self.fixed() + b"|" + storage_key.encode()).digest()

    @classmethod
    def read(cls, stream: BinaryIO) -> Header:
        fixed = stream.read(_FIXED.size)
        if len(fixed) != _FIXED.size:
            raise EnvelopeError("truncated header")
        magic, version, chunk_size = _FIXED.unpack(fixed)
        if magic != MAGIC:
            raise EnvelopeError("not an NXV2 object")
        if version != VERSION:
            raise EnvelopeError(f"unsupported NXV2 version {version}")
        if not 1 <= chunk_size <= 64 << 20:
            raise EnvelopeError("invalid chunk size")
        n = stream.read(1)
        kid_raw = stream.read(n[0]) if n else b""
        if not n or len(kid_raw) != n[0]:
            raise EnvelopeError("truncated header")
        m = stream.read(2)
        if len(m) != 2:
            raise EnvelopeError("truncated header")
        wrapped = stream.read(int.from_bytes(m, "big"))
        if len(wrapped) != int.from_bytes(m, "big") or len(wrapped) != 12 + 32 + TAG:
            raise EnvelopeError("corrupt header (wrapped key)")
        try:
            kid = kid_raw.decode("ascii")
        except UnicodeDecodeError as e:
            raise EnvelopeError("corrupt header (key id)") from e
        return cls(chunk_size, kid, wrapped)


def wrap(kek: bytes, dek: bytes, storage_key: str) -> tuple[str, bytes]:
    kid = key_id(kek)
    nonce = os.urandom(12)
    return kid, nonce + AESGCM(kek).encrypt(nonce, dek, _dek_aad(storage_key, kid))


def unwrap(ring: KeyRing, header: Header, storage_key: str) -> bytes:
    kek = ring.find(header.kid)
    if kek is None:
        raise EnvelopeError(f"encrypted under vault key {header.kid}, which is not configured "
                            "(set NEXUS_VAULT_KEY, or list the old key in NEXUS_VAULT_PREVIOUS_KEYS)")
    try:
        return AESGCM(kek).decrypt(header.wrapped[:12], header.wrapped[12:], _dek_aad(storage_key, header.kid))
    except InvalidTag as e:
        raise EnvelopeError("the object's key does not open: the file was altered or moved") from e


def _aad(base: bytes, index: int, final: bool) -> bytes:
    return base + index.to_bytes(8, "big") + (b"\x01" if final else b"\x00")


def encrypt_stream(ring: KeyRing, storage_key: str, plaintext: Iterable[bytes], out: BinaryIO,
                   chunk_size: int = CHUNK_SIZE) -> int:
    """Encrypt ``plaintext`` (any chunking) into ``out``. Returns the plaintext size."""
    dek = AESGCM.generate_key(256)
    kid, wrapped = wrap(ring.current, dek, storage_key)
    header = Header(chunk_size, kid, wrapped)
    out.write(header.encode())
    aead, base = AESGCM(dek), header.chunk_aad_base(storage_key)
    buf, index, size = bytearray(), 0, 0
    for piece in plaintext:
        size += len(piece)
        buf += piece
        while len(buf) > chunk_size:  # keep at least one byte back so the last chunk can be marked final
            out.write(aead.encrypt(_nonce(index), bytes(buf[:chunk_size]), _aad(base, index, False)))
            del buf[:chunk_size]
            index += 1
    out.write(aead.encrypt(_nonce(index), bytes(buf), _aad(base, index, True)))
    return size


def decrypt_stream(ring: KeyRing, storage_key: str, stream: BinaryIO) -> Iterator[bytes]:
    """Plaintext chunks of an NXV2 object, each authenticated before it is yielded."""
    header = Header.read(stream)
    aead, base = AESGCM(unwrap(ring, header, storage_key)), header.chunk_aad_base(storage_key)
    size = header.chunk_size + TAG
    index = 0
    current = stream.read(size)
    while True:
        following = stream.read(size)
        final = not following
        if len(current) < TAG:
            raise EnvelopeError("truncated object")
        try:
            plain = aead.decrypt(_nonce(index), current, _aad(base, index, final))
        except InvalidTag as e:
            raise EnvelopeError(f"chunk {index} failed authentication (altered, reordered, truncated or moved)") from e
        if not final and len(plain) != header.chunk_size:
            raise EnvelopeError("chunk size mismatch")
        yield plain
        if final:
            return
        current, index = following, index + 1


def rewrap(ring: KeyRing, storage_key: str, src: BinaryIO, out: BinaryIO) -> str:
    """Re-wrap an NXV2 object's data key under the current vault key, copying the chunks unchanged.

    Returns the key id it was under before. The chunks are not decrypted; the caller verifies the result."""
    header = Header.read(src)
    dek = unwrap(ring, header, storage_key)
    kid, wrapped = wrap(ring.current, dek, storage_key)
    out.write(Header(header.chunk_size, kid, wrapped).encode())
    while block := src.read(1 << 20):
        out.write(block)
    return header.kid


def load_ring(current_b64: str, previous_b64: str = "") -> KeyRing | None:
    """The configured key ring, or None when no vault key is set."""
    def decode(value: str) -> bytes:
        key = base64.b64decode(value.strip(), validate=True)
        if len(key) != 32:
            raise ValueError("vault keys must be 32 bytes, base64 encoded")
        return key

    if not current_b64:
        return None
    return KeyRing(decode(current_b64), tuple(decode(v) for v in previous_b64.split(",") if v.strip()))
