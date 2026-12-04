"""AES-256-GCM authenticated encryption for vault objects and backups."""
from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"NXV1"


def generate_key_b64() -> str:
    return base64.b64encode(AESGCM.generate_key(256)).decode()


def load_vault_key(b64: str) -> bytes | None:
    if not b64:
        return None
    key = base64.b64decode(b64)
    if len(key) != 32:
        raise ValueError("NEXUS_VAULT_KEY must be 32 bytes, base64 encoded")
    return key


def encrypt_blob(key: bytes, data: bytes, aad: bytes = b"") -> bytes:
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, aad)


def decrypt_blob(key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    if blob[:4] != MAGIC:
        raise ValueError("object is not in NEXUS vault encryption format")
    return AESGCM(key).decrypt(blob[4:16], blob[16:], aad)
