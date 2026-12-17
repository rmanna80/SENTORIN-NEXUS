"""NXV2 envelope encryption, legacy objects, re-encryption and key changes (ported from Panopticon's PANO-ENC)."""
import hashlib
import io
import os
import tracemalloc

import pytest
from sqlalchemy import select

from nexus_core.db import session_scope
from nexus_core.models import CustodyEvent, Evidence
from nexus_core.storage import Vault, VaultError
from nexus_core.vault_maintenance import reencrypt
from security.encryption import encrypt_blob, generate_key_b64, load_vault_key
from security.envelope import (
    TAG,
    EnvelopeError,
    Header,
    KeyRing,
    decrypt_stream,
    encrypt_stream,
    key_id,
    rewrap,
)
from tests.conftest import new_case, upload

API = "/api/v1"
SK = "originals/ab/cd/object"


def _key() -> bytes:
    return load_vault_key(generate_key_b64())


def _seal(data: bytes, ring: KeyRing, chunk: int = 64, storage_key: str = SK) -> bytes:
    out = io.BytesIO()
    pieces = [data[i:i + 7] for i in range(0, len(data), 7)] or [b""]
    encrypt_stream(ring, storage_key, pieces, out, chunk_size=chunk)
    return out.getvalue()


def _open(blob: bytes, ring: KeyRing, storage_key: str = SK) -> bytes:
    return b"".join(decrypt_stream(ring, storage_key, io.BytesIO(blob)))


@pytest.mark.parametrize("size", [0, 1, 63, 64, 65, 128, 129, 1000])
def test_round_trip_at_chunk_boundaries(size):
    ring = KeyRing(_key())
    data = os.urandom(size)
    assert _open(_seal(data, ring), ring) == data


def test_every_kind_of_tampering_fails():
    ring = KeyRing(_key())
    data = os.urandom(300)
    blob = _seal(data, ring)
    header_len = len(Header.read(io.BytesIO(blob)).encode())
    chunks = [blob[header_len + i:header_len + i + 64 + TAG] for i in range(0, len(blob) - header_len, 64 + TAG)]
    head = blob[:header_len]
    attacks = {
        "bit flip": blob[:-1] + bytes([blob[-1] ^ 1]),
        "reordered": head + chunks[1] + chunks[0] + b"".join(chunks[2:]),
        "truncated (final chunk dropped)": head + b"".join(chunks[:-1]),
        "extended": blob + chunks[0],
        "header chunk size changed": blob[:5] + (32).to_bytes(4, "big") + blob[9:],
    }
    for name, forged in attacks.items():
        with pytest.raises(EnvelopeError):
            _open(forged, ring)
        assert name
    with pytest.raises(EnvelopeError, match="moved"):  # same bytes under another storage key
        _open(blob, ring, storage_key="originals/zz/zz/other")
    with pytest.raises(EnvelopeError, match="not configured"):
        _open(blob, KeyRing(_key()))


def test_every_object_has_its_own_data_key():
    ring = KeyRing(_key())
    a, b = _seal(b"same content", ring), _seal(b"same content", ring)
    assert a != b
    assert Header.read(io.BytesIO(a)).wrapped != Header.read(io.BytesIO(b)).wrapped


def test_a_key_change_rewraps_without_touching_the_chunks():
    old, new = _key(), _key()
    blob = _seal(os.urandom(500), KeyRing(old))
    out = io.BytesIO()
    assert rewrap(KeyRing(new, (old,)), SK, io.BytesIO(blob), out) == key_id(old)
    rewrapped = out.getvalue()
    old_header = len(Header.read(io.BytesIO(blob)).encode())
    new_header = len(Header.read(io.BytesIO(rewrapped)).encode())
    assert rewrapped[new_header:] == blob[old_header:]  # chunks byte for byte
    assert Header.read(io.BytesIO(rewrapped)).kid == key_id(new)
    assert _open(rewrapped, KeyRing(new)) == _open(blob, KeyRing(old))


def test_memory_stays_flat_for_large_objects(tmp_path):
    """32 MiB through the vault and back: peak Python allocation stays near two chunks."""
    v = Vault(tmp_path / "v", KeyRing(_key()))
    src = tmp_path / "big.bin"
    h = hashlib.sha256()
    with open(src, "wb") as f:
        for _ in range(32):
            block = os.urandom(1 << 20)
            h.update(block)
            f.write(block)
    tracemalloc.start()
    key = v.put_original(src, h.hexdigest())
    assert v.verify_original(key, h.hexdigest())[0]
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 8 * (1 << 20), f"peak {peak / (1 << 20):.1f} MiB"


def test_legacy_objects_stay_readable(tmp_path):
    k = _key()
    v = Vault(tmp_path / "v", KeyRing(k))
    plain_key, nxv1_key = "originals/aa/aa/plain", "originals/bb/bb/nxv1"
    for key, blob in ((plain_key, b"written before a key was set"), (nxv1_key, encrypt_blob(k, b"earlier format", aad=nxv1_key.encode()))):
        p = v.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    assert v.get(plain_key) == b"written before a key was set" and v.format_of(plain_key) == "plaintext"
    assert v.get(nxv1_key) == b"earlier format" and v.format_of(nxv1_key) == "nxv1"
    with pytest.raises(VaultError):
        Vault(tmp_path / "v", configured=False).get(nxv1_key)


def test_production_refuses_to_start_without_keys(monkeypatch):
    from nexus_core.config import Settings

    monkeypatch.setenv("NEXUS_ENV", "production")
    for var in ("NEXUS_SECRET_KEY", "NEXUS_VAULT_KEY", "NEXUS_AUDIT_SIGNING_KEY"):
        monkeypatch.delenv(var, raising=False)
    problems = Settings().production_problems()
    assert any("NEXUS_VAULT_KEY" in p for p in problems)
    assert any("NEXUS_AUDIT_SIGNING_KEY" in p for p in problems)
    monkeypatch.setenv("NEXUS_ENV", "development")
    assert Settings().production_problems() == []


def test_reencryption_converts_legacy_objects_renames_them_and_records_custody(client, alice, tmp_path):
    """An installation that ran without a key: switching one on and running the tool encrypts everything.
    Runs on a copy of this test's object in its own vault folder, so the shared test vault is not touched."""
    c = new_case(client, alice, "ENC-1", "Re-encryption case")
    item = upload(client, alice, c["id"], [("legacy.txt", b"Written while the vault had no key. Statement of J. Doe.")])[0]
    with session_scope() as db:
        old_key = db.get(Evidence, item["id"]).storage_key
    shared = Vault()
    if shared.encrypted:
        pytest.skip("this session's vault is encrypted; the legacy case needs a plaintext object")
    root = tmp_path / "vault"
    (root / old_key).parent.mkdir(parents=True)
    (root / old_key).write_bytes((shared.root / old_key).read_bytes())
    assert Vault(root, configured=False).format_of(old_key) == "plaintext" and old_key.endswith(item["sha256"])

    ring = KeyRing(_key())
    keyed = Vault(root, ring)
    try:
        with session_scope() as db:
            dry = reencrypt(db, keyed, dry_run=True)
        assert dry["counts"] == {"plaintext_to_nxv2_renamed": 1}
        assert keyed.format_of(old_key) == "plaintext"  # a dry run changes nothing

        with session_scope() as db:
            done = reencrypt(db, keyed)
        assert not done["problems"], done["problems"]
        with session_scope() as db:
            ev = db.get(Evidence, item["id"])
            new_key = ev.storage_key
            assert new_key != old_key and item["sha256"] not in new_key
            assert keyed.format_of(new_key) == "nxv2" and keyed.verify_original(new_key, ev.sha256)[0]
            last = db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == ev.id)
                              .order_by(CustodyEvent.seq.desc()).limit(1)).scalar_one()
            assert last.action == "processing" and last.context["operation"] == "vault re-encryption"
        assert not (root / old_key).exists()
        assert b"J. Doe" not in (root / new_key).read_bytes()
        with session_scope() as db:
            assert set(reencrypt(db, keyed)["counts"]) == {"already_current"}

        # A key change: the new key encrypts, the old one only decrypts until the objects are re-wrapped.
        ring2 = KeyRing(_key(), (ring.current,))
        with session_scope() as db:
            rotated = reencrypt(db, Vault(root, ring2))
        assert rotated["counts"] == {"rewrap": 1} and not rotated["problems"]
        assert Vault(root, KeyRing(ring2.current)).verify_original(new_key, item["sha256"])[0]
        with pytest.raises(VaultError):
            Vault(root, KeyRing(ring.current)).get(new_key)  # the old key alone no longer opens it
    finally:
        with session_scope() as db:
            db.get(Evidence, item["id"]).storage_key = old_key
