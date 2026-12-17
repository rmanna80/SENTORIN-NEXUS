"""Signed audit checkpoints: a chain rewritten consistently (as a database superuser could) is still caught."""
import pytest
from sqlalchemy import select, text

from nexus_core.config import reset_settings
from nexus_core.db import get_engine, session_scope
from nexus_core.guards import ALL_TABLES, CHECKPOINT_TABLES, install_append_only, remove_append_only
from nexus_core.models import AuditCheckpoint, AuditEvent, CustodyEvent
from security.audit import _audit_payload, _custody_payload, _h, audit, verify_audit_chain, verify_custody_chain
from security.checkpoints import (
    Signer,
    configured_signer,
    create_checkpoint,
    export_latest,
    generate_signing_key_b64,
    maybe_checkpoint,
    public_key_b64,
    verify_checkpoints,
)
from tests.conftest import login, new_case, upload

API = "/api/v1"
KEY = generate_signing_key_b64()


@pytest.fixture
def signing_key(monkeypatch):
    monkeypatch.setenv("NEXUS_AUDIT_SIGNING_KEY", KEY)
    monkeypatch.setenv("NEXUS_CHECKPOINT_MINUTES", "5")
    reset_settings()
    yield Signer.from_b64(KEY)
    monkeypatch.delenv("NEXUS_AUDIT_SIGNING_KEY")
    reset_settings()


def _sign(force: bool = False) -> AuditCheckpoint | None:
    with session_scope() as db:
        c = create_checkpoint(db, configured_signer(), force=force)
        return db.merge(c) if c is not None else None


def test_without_a_key_nothing_is_signed(client, alice):
    with session_scope() as db:
        assert configured_signer() is None
        assert maybe_checkpoint(db) is None


def test_without_a_key_existing_checkpoints_are_reported_unchecked(client, alice, signing_key, monkeypatch):
    with session_scope() as db:
        audit(db, actor="system", action="test.checkpoint.unchecked")
    _sign()
    monkeypatch.delenv("NEXUS_AUDIT_SIGNING_KEY")
    reset_settings()
    with session_scope() as db:
        res = verify_checkpoints(db)
    assert res["ok"] and res["checked"] is False and "not checked" in res["problem"]
    monkeypatch.setenv("NEXUS_AUDIT_SIGNING_KEY", KEY)
    reset_settings()


def test_checkpoints_sign_the_logs_and_verify(client, alice, signing_key):
    c = new_case(client, alice, "CHK-1", "Checkpoint case")
    upload(client, alice, c["id"], [("chk.txt", b"Gate log: van arrived 22:10, left 22:40.")])
    first = _sign()
    assert first is not None and first.key_id == signing_key.key_id and first.custody_chains >= 1
    assert _sign() is None  # nothing changed since
    with session_scope() as db:
        audit(db, actor="system", action="test.checkpoint")
    second = _sign()
    assert second is not None and second.audit_seq > first.audit_seq
    with session_scope() as db:
        res = verify_checkpoints(db)
        assert res["ok"], res
        assert res["verified"] == res["checkpoints"] >= 2
        latest = export_latest(db)
        assert latest["seq"] == second.seq and latest["digest"] == res["latest"]["digest"]
    with session_scope() as db:  # the worker's call honours the interval
        audit(db, actor="system", action="test.checkpoint.interval")
        assert maybe_checkpoint(db) is None


def test_a_consistently_rewritten_audit_event_is_caught(client, alice, signing_key):
    """The attacker edits the newest event and recomputes its hash: the chain alone still verifies."""
    with session_scope() as db:
        ev = audit(db, actor="audra", action="test.rewrite.target", detail={"note": "original"})
        seq = ev.seq
    _sign(force=True)
    eng = get_engine()
    with session_scope() as db:
        e = db.execute(select(AuditEvent).where(AuditEvent.seq == seq)).scalar_one()
        original_actor, original_hash = e.actor, e.hash
        payload = {**_audit_payload(e), "actor": "someone-else"}
        forged_hash = _h(e.prev_hash, payload)
    with eng.begin() as conn:
        remove_append_only(conn)
        conn.execute(text("UPDATE audit_events SET actor='someone-else', hash=:h WHERE seq=:s"), {"h": forged_hash, "s": seq})
    try:
        with session_scope() as db:
            assert verify_audit_chain(db)["ok"]  # the plain chain cannot tell
            res = verify_checkpoints(db)
            assert not res["ok"]
            assert f"audit log up to event {seq} no longer matches" in res["problem"]
    finally:
        with eng.begin() as conn:
            conn.execute(text("UPDATE audit_events SET actor=:a, hash=:h WHERE seq=:s"), {"a": original_actor, "h": original_hash, "s": seq})
            install_append_only(conn)
    with session_scope() as db:
        assert verify_checkpoints(db)["ok"]


def test_a_consistently_rewritten_custody_chain_is_caught(client, alice, signing_key):
    c = new_case(client, alice, "CHK-2", "Custody rewrite case")
    item = upload(client, alice, c["id"], [("c.txt", b"Receipt for one blue holdall, tagged 114.")])[0]
    _sign(force=True)
    eng = get_engine()
    with session_scope() as db:
        last = db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == item["id"])
                          .order_by(CustodyEvent.seq.desc()).limit(1)).scalar_one()
        cseq, original_actor, original_hash = last.seq, last.actor, last.hash
        forged = _h(last.prev_hash, {**_custody_payload(last), "actor": "nobody"})
    with eng.begin() as conn:
        remove_append_only(conn)
        conn.execute(text("UPDATE chain_of_custody_events SET actor='nobody', hash=:h WHERE seq=:s"), {"h": forged, "s": cseq})
    try:
        with session_scope() as db:
            assert verify_custody_chain(db, item["id"])["ok"]  # consistent on its own
            res = verify_checkpoints(db)
            assert not res["ok"] and "chains of custody" in res["problem"]
    finally:
        with eng.begin() as conn:
            conn.execute(text("UPDATE chain_of_custody_events SET actor=:a, hash=:h WHERE seq=:s"),
                         {"a": original_actor, "h": original_hash, "s": cseq})
            install_append_only(conn)
    with session_scope() as db:
        assert verify_checkpoints(db)["ok"]


def test_checkpoints_are_append_only_and_cannot_be_forged_or_removed(client, alice, signing_key):
    with session_scope() as db:
        audit(db, actor="system", action="test.checkpoint.forgery")
    _sign()
    _sign(force=True)
    for stmt in ("UPDATE audit_checkpoints SET signature='x'", "DELETE FROM audit_checkpoints"):
        with pytest.raises(Exception, match="append-only"):
            with get_engine().begin() as conn:
                conn.execute(text(stmt))

    with session_scope() as db:
        checkpoints = list(db.execute(select(AuditCheckpoint).order_by(AuditCheckpoint.seq)).scalars())
        middle = checkpoints[-2]
        saved = {k: getattr(middle, k) for k in ("seq", "id", "audit_seq", "audit_head", "custody_seq", "custody_root",
                                                 "custody_chains", "prev_checkpoint_digest", "signed_at", "key_id", "signature")}
    eng = get_engine()
    with eng.begin() as conn:
        remove_append_only(conn, ALL_TABLES)
        conn.execute(text("DELETE FROM audit_checkpoints WHERE seq=:s"), {"s": saved["seq"]})
    try:
        with session_scope() as db:
            res = verify_checkpoints(db)
            assert not res["ok"] and "before it is missing" in res["problem"]
    finally:
        with eng.begin() as conn:
            conn.execute(text("INSERT INTO audit_checkpoints (seq, id, audit_seq, audit_head, custody_seq, custody_root, custody_chains, "
                              "prev_checkpoint_digest, signed_at, key_id, signature) VALUES (:seq, :id, :audit_seq, :audit_head, "
                              ":custody_seq, :custody_root, :custody_chains, :prev_checkpoint_digest, :signed_at, :key_id, :signature)"), saved)
            install_append_only(conn, ALL_TABLES)

    # A checkpoint signed with someone else's key is refused, not merely skipped.
    intruder = Signer.from_b64(generate_signing_key_b64())
    with session_scope() as db:
        forged = create_checkpoint(db, intruder, force=True)
        forged_seq = forged.seq
    try:
        with session_scope() as db:
            res = verify_checkpoints(db)
            assert not res["ok"] and "does not know" in res["problem"]
    finally:
        with eng.begin() as conn:
            remove_append_only(conn, CHECKPOINT_TABLES)
            conn.execute(text("DELETE FROM audit_checkpoints WHERE seq=:s"), {"s": forged_seq})
            install_append_only(conn, CHECKPOINT_TABLES)
    with session_scope() as db:
        assert verify_checkpoints(db)["ok"]


def test_older_checkpoints_still_verify_after_a_key_change(client, alice, signing_key, monkeypatch):
    with session_scope() as db:
        audit(db, actor="system", action="test.checkpoint.rotation")
    _sign()
    new_key = generate_signing_key_b64()
    monkeypatch.setenv("NEXUS_AUDIT_SIGNING_KEY", new_key)
    reset_settings()
    with session_scope() as db:
        res = verify_checkpoints(db)
        assert not res["ok"] and "does not know" in res["problem"]
    monkeypatch.setenv("NEXUS_AUDIT_PREVIOUS_KEYS", public_key_b64(signing_key.private.public_key()))
    reset_settings()
    with session_scope() as db:
        audit(db, actor="system", action="test.checkpoint.rotation.after")
        assert create_checkpoint(db, configured_signer()) is not None
    with session_scope() as db:
        res = verify_checkpoints(db)
        assert res["ok"], res
        assert len(res["key_ids"]) == 2
    monkeypatch.delenv("NEXUS_AUDIT_PREVIOUS_KEYS")
    monkeypatch.setenv("NEXUS_AUDIT_SIGNING_KEY", KEY)
    reset_settings()


def test_the_api_reports_checkpoints(client, users, alice, signing_key, monkeypatch):
    with session_scope() as db:
        audit(db, actor="system", action="test.checkpoint.api")
    _sign()
    auditor = login(client, "sam@test.local")
    v = client.get(f"{API}/audit/verify", headers=auditor).json()
    assert v["chain_ok"] is True
    assert v["checkpoints"]["checkpoints"] >= 1
    latest = client.get(f"{API}/audit/checkpoints/latest", headers=auditor).json()
    assert latest["key_id"] == signing_key.key_id
    assert "BEGIN PUBLIC KEY" in latest["public_key_pem"]
    assert client.get(f"{API}/audit/checkpoints/latest", headers=alice).status_code == 403


def test_bad_keys_are_refused(monkeypatch):
    from security.checkpoints import SigningKeyError

    with pytest.raises(SigningKeyError):
        Signer.from_b64("not base64 at all!")
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    other_curve = ec.generate_private_key(ec.SECP384R1()).private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    with pytest.raises(SigningKeyError, match="P-256"):
        Signer.from_b64(base64.b64encode(other_curve).decode())
