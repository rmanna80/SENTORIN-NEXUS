import pytest
from sqlalchemy import select, text

from nexus_core.db import get_engine, session_scope
from nexus_core.guards import install_append_only, remove_append_only
from nexus_core.models import AuditEvent, CustodyEvent
from security.audit import audit, verify_audit_chain, verify_custody_chain
from tests.conftest import drain, login, new_case, upload

API = "/api/v1"


def test_audit_chain_verifies_and_is_exposed(client, users, alice):
    new_case(client, alice, "AUD-1", "Audit case")
    with session_scope() as db:
        res = verify_audit_chain(db)
        assert res["ok"] and res["checked"] > 0
    sam = login(client, "sam@test.local")
    v = client.get(f"{API}/audit/verify", headers=sam).json()
    assert v["ok"] and len(v["head"]) == 64
    log = client.get(f"{API}/audit", params={"action": "case.create"}, headers=login(client, "audra@test.local")).json()
    assert any(e["detail"].get("case_number") == "AUD-1" for e in log["items"])


def test_database_refuses_update_and_delete_on_logs(client, alice):
    c = new_case(client, alice, "AUD-0", "Append-only case")
    upload(client, alice, c["id"], [("a.txt", b"A note that creates custody events.")])
    with session_scope() as db:
        audit(db, actor="system", action="test.append_only")
    for stmt in ("UPDATE audit_events SET action='tampered'", "DELETE FROM audit_events", "DELETE FROM chain_of_custody_events",
                 "UPDATE chain_of_custody_events SET actor='x'"):
        with pytest.raises(Exception, match="append-only"):
            with get_engine().begin() as conn:
                conn.execute(text(stmt))


def test_tampering_is_detected_when_triggers_are_bypassed(client, alice):
    """Simulates an attacker with DDL rights who drops the triggers and edits history: the hash chain exposes it."""
    c = new_case(client, alice, "AUD-2", "Tamper case")
    item = upload(client, alice, c["id"], [("n.txt", b"Night shift log entry for the east gate.")])[0]
    drain()
    eng = get_engine()
    with session_scope() as db:
        target = db.execute(select(AuditEvent).where(AuditEvent.action == "evidence.upload", AuditEvent.target_id == item["id"])).scalar_one()
        seq, original = target.seq, target.actor
        cust = db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == item["id"], CustodyEvent.action == "upload")).scalar_one()
        cseq, corig = cust.seq, cust.evidence_sha256
    with eng.begin() as conn:
        remove_append_only(conn)
        conn.execute(text("UPDATE audit_events SET actor='someone-else' WHERE seq=:s"), {"s": seq})
        conn.execute(text("UPDATE chain_of_custody_events SET evidence_sha256=:h WHERE seq=:s"), {"h": "f" * 64, "s": cseq})
    try:
        with session_scope() as db:
            res = verify_audit_chain(db)
            assert not res["ok"] and res["broken_at_seq"] == seq
            cres = verify_custody_chain(db, item["id"])
            assert not cres["ok"]
        d = client.get(f"{API}/evidence/{item['id']}", headers=alice).json()
        assert d["custody_chain"]["ok"] is False
    finally:
        with eng.begin() as conn:
            conn.execute(text("UPDATE audit_events SET actor=:a WHERE seq=:s"), {"a": original, "s": seq})
            conn.execute(text("UPDATE chain_of_custody_events SET evidence_sha256=:h WHERE seq=:s"), {"h": corig, "s": cseq})
            # the detail view above appended an 'access' custody event while the chain was broken; it is valid again once restored
            install_append_only(conn)
    with session_scope() as db:
        assert verify_audit_chain(db)["ok"] and verify_custody_chain(db, item["id"])["ok"]
