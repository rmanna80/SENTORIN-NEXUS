"""Phase 5: reporting and exports, administration, encryption at rest, backup and recovery."""
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from engines.reporting.render import to_csv
from tests import helpers as H
from tests.conftest import PASSWORD, drain, login, new_case, run_analysis, upload

API = "/api/v1"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def case(client, alice, users):
    c = new_case(client, alice, "ENT-1", "Enterprise case", description="Fictional case for report tests")
    items = upload(client, alice, c["id"], [
        ("a.jpg", H.jpeg(H.scene(61, texts=[((80, 80), "BAY 9 EXIT", 50)]), exif_dt="2026:04:02 10:00:00")),
        ("r1.txt", b"INCIDENT REPORT (FICTIONAL)\n\nOn 2026-04-02 at 09:10 the east gate sensor recorded the gate opening for a delivery.\n\nSee Attachment A.\n"),
        ("r2.txt", b"WITNESS STATEMENT (FICTIONAL)\n\nOn 2026-04-02 the east gate sensor recorded the gate opening for a delivery at 09:48.\n"),
        ("formula.csv", b"record_id,note,amount\n1,=HYPERLINK(\"http://evil.example\"),10\n2,+SUM(1;1),11\n3,@cmd,12\n4,-2+3,13\n"),
    ], acquired_by="Ofc. Test")
    c["items"] = {i["original_filename"]: i for i in items}
    drain()
    client.post(f"{API}/hypotheses", json={"case_id": c["id"], "statement": "The east gate opened for a delivery at 09:10."}, headers=alice)
    run_analysis(client, alice, c["id"])
    client.post(f"{API}/cases/{c['id']}/members", json={"user_id": users["sam"], "access": "investigator"}, headers=alice)
    return c


def test_all_report_types_generate_from_records_as_drafts(client, alice, case):
    types = client.get(f"{API}/reports/types", headers=alice).json()
    assert len(types["types"]) == 12 and types["formats"] == ["csv", "docx", "json", "pdf"]
    for t in types["types"]:
        r = client.post(f"{API}/reports", json={"case_id": case["id"], "type": t}, headers=alice)
        assert r.status_code == 201, (t, r.text)
        body = r.json()
        h = body["content"]["header"]
        assert body["status"] == "draft" and h["case_id"] == case["id"] and h["author"].endswith("<alice@test.local>") and h["generated_at"]
        assert "verified by an investigator" in h["verification_summary"] and isinstance(h["models"], list)
        titles = [s["title"] for s in body["content"]["sections"]]
        assert "Known limitations" in titles and any("Unresolved findings" in x for x in titles)
        assert len(body["content_sha256"]) == 64
    assert client.post(f"{API}/reports", json={"case_id": case["id"], "type": "guilt_assessment"}, headers=alice).status_code == 400


def test_report_content_matches_database(client, alice, case):
    r = client.post(f"{API}/reports", json={"case_id": case["id"], "type": "contradictions"}, headers=alice).json()
    rows = r["content"]["sections"][0]["table"]["rows"]
    cons = client.get(f"{API}/contradictions", params={"case_id": case["id"]}, headers=alice).json()["items"]
    assert len(rows) == len(cons) >= 1 and "09:10" in str(rows) and "09:48" in str(rows)
    integ = client.post(f"{API}/reports", json={"case_id": case["id"], "type": "evidence_integrity"}, headers=alice).json()
    irows = integ["content"]["sections"][0]["table"]["rows"]
    assert len(irows) == 4 and all(row[3] == "MATCH" and row[4] == "intact" for row in irows)
    assert {row[2] for row in irows} == {i["sha256"] for i in case["items"].values()}
    meth = client.post(f"{API}/reports", json={"case_id": case["id"], "type": "methodology"}, headers=alice).json()
    engines = {row[1] for row in meth["content"]["sections"][0]["table"]["rows"]}
    assert {"pp-ocrv3", "yolox-tiny-coco"} <= engines
    coc = client.post(f"{API}/reports", json={"case_id": case["id"], "type": "chain_of_custody"}, headers=alice).json()
    assert len(coc["content"]["sections"][0]["table"]["rows"]) >= 12


def test_export_formats_draft_marking_and_approval(client, alice, case):
    rid = client.post(f"{API}/reports", json={"case_id": case["id"], "type": "case_summary"}, headers=alice).json()["id"]
    pdf = client.get(f"{API}/reports/{rid}/export", params={"format": "pdf"}, headers=alice)
    assert pdf.content[:5] == b"%PDF-" and "DRAFT" in pdf.headers["content-disposition"]
    import pymupdf
    text = "".join(p.get_text() for p in pymupdf.open(stream=pdf.content, filetype="pdf"))
    assert "DRAFT - AI-ASSISTED OUTPUT - NOT REVIEWED OR APPROVED" in text and "ENT-1" in text and "Known limitations" in text
    docx = client.get(f"{API}/reports/{rid}/export", params={"format": "docx"}, headers=alice)
    import docx as _docx
    paras = [p.text for p in _docx.Document(io.BytesIO(docx.content)).paragraphs]
    assert any("DRAFT" in p for p in paras)
    js = client.get(f"{API}/reports/{rid}/export", params={"format": "json"}, headers=alice).json()
    assert js["header"]["status"] == "draft"
    assert client.get(f"{API}/reports/{rid}/export", params={"format": "exe"}, headers=alice).status_code == 400
    # investigators cannot approve; a supervisor on the case can
    assert client.post(f"{API}/reports/{rid}/approve", headers=alice).status_code == 403
    sam = login(client, "sam@test.local")
    ok = client.post(f"{API}/reports/{rid}/approve", headers=sam).json()
    assert ok["status"] == "approved" and ok["approved_by"]
    assert client.post(f"{API}/reports/{rid}/approve", headers=sam).status_code == 409
    pdf2 = client.get(f"{API}/reports/{rid}/export", params={"format": "pdf"}, headers=alice)
    text2 = "".join(p.get_text() for p in pymupdf.open(stream=pdf2.content, filetype="pdf"))
    assert "APPROVED by Sam" in text2 and "NOT REVIEWED" not in text2 and "approved" in pdf2.headers["content-disposition"]
    log = client.get(f"{API}/audit", params={"case_id": case["id"], "action": "report."}, headers=sam).json()["items"]
    assert {"report.create", "report.export", "report.approve"} <= {e["action"] for e in log}


def test_csv_export_neutralises_formulas(client, alice, case):
    rid = client.post(f"{API}/reports", json={"case_id": case["id"], "type": "anomalies"}, headers=alice).json()["id"]
    data = client.get(f"{API}/reports/{rid}/export", params={"format": "csv"}, headers=alice).content.decode("utf-8-sig")
    for row in csv.reader(io.StringIO(data)):
        for cell in row:
            assert not cell.startswith(("=", "+", "@")), cell
    out = to_csv({"header": {"title": "t", "case_number": "c", "case_id": "i", "generated_at": "g", "author": "a", "status": "draft"},
                  "sections": [{"title": "s", "paragraphs": ["=1+1"], "table": {"columns": ["x"], "rows": [["=cmd|' /C calc'!A0"], ["-1"], ["@x"], ["ok"]]}}]}).decode("utf-8-sig")
    cells = [r[0] for r in csv.reader(io.StringIO(out)) if r]
    assert "'=1+1" in cells and "'=cmd|' /C calc'!A0" in cells and "'-1" in cells and "'@x" in cells and "ok" in cells


def test_admin_model_inventory_system_status_and_command_center(client, alice, case, users):
    admin = login(client, "admin@test.local")
    m = client.get(f"{API}/models", headers=admin).json()
    by = {x["task"]: x for x in m["models"]}
    assert by["object_detection"]["available"] and by["object_detection"]["license"] == "Apache-2.0" and by["object_detection"]["sha256_pinned"]
    assert by["scene_text_ocr"]["name"] == "pp-ocrv3" and by["speech_to_text"]["name"] == "whisper-onnx"
    assert by["language_model"]["available"] is False and by["vision_language_model"]["available"] is False
    assert by["object_detection"]["usage"]["invocations"] >= 1 and by["object_detection"]["usage"]["mean_latency_ms"] > 0
    assert m["external_ai_apis"].startswith("none") and "present" in m["hardware"]["gpu"]
    st = client.get(f"{API}/system/status", headers=admin).json()
    assert st["audit_chain"]["ok"] and st["vault_bytes"] > 0 and st["llm"]["enabled"] is False and st["limits"]["max_upload_mb"] > 0
    cc = client.get(f"{API}/command-center", headers=alice).json()
    assert cc["evidence"]["total"] == sum(cc["evidence"]["by_status"].values()) and cc["evidence"]["coverage"]["analyzed"] <= cc["evidence"]["total"]
    assert any(c["case_number"] == "ENT-1" for c in cc["active_cases"]) and cc["pending_reviews"] >= 1 and cc["queue_depth"] == 0
    assert client.get(f"{API}/command-center", headers=admin).json()["active_cases"] == []      # admin is not a member of any case
    sec = client.get(f"{API}/security-events", headers=admin).json()
    assert sec["total"] >= 1 and client.get(f"{API}/security-events", headers=alice).status_code == 403
    openapi = client.get("/api/openapi.json").json()
    for path in ("/api/v1/auth/login", "/api/v1/evidence/upload", "/api/v1/evidence/verify", "/api/v1/analysis/comprehensive", "/api/v1/analysis/images",
                 "/api/v1/findings", "/api/v1/timelines", "/api/v1/graphs", "/api/v1/search", "/api/v1/chat", "/api/v1/reports", "/api/v1/audit",
                 "/api/v1/chain-of-custody", "/api/v1/system/health", "/api/v1/models", "/api/v1/hypotheses", "/api/v1/anomalies", "/api/v1/contradictions"):
        assert path in openapi["paths"], path


def test_archived_case_is_read_only_and_reanalysis_endpoints(client, alice, case):
    r = client.post(f"{API}/analysis/documents", json={"case_id": case["id"]}, headers=alice)
    assert r.status_code == 202 and len(r.json()["queued_jobs"]) == 3
    drain()
    c2 = new_case(client, alice, "ENT-ARCH", "Archive me")
    sam = login(client, "sam@test.local")
    assert client.patch(f"{API}/cases/{c2['id']}", json={"status": "archived"}, headers=alice).status_code == 403   # investigators cannot archive
    client.post(f"{API}/cases/{c2['id']}/members", json={"user_id": client.get(f"{API}/auth/me", headers=sam).json()["id"], "access": "lead"}, headers=alice)
    assert client.patch(f"{API}/cases/{c2['id']}", json={"status": "archived"}, headers=sam).json()["archived_at"]
    up = client.post(f"{API}/evidence/upload", data={"case_id": c2["id"]}, files=[("files", ("x.txt", b"hello", "text/plain"))], headers=alice)
    assert up.status_code == 409
    assert c2["id"] not in {c["id"] for c in client.get(f"{API}/cases", headers=alice).json()["items"]}
    assert c2["id"] in {c["id"] for c in client.get(f"{API}/cases", params={"include_archived": True}, headers=alice).json()["items"]}


def _run(args, env):
    return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


@pytest.mark.parametrize("encrypted", [True, False])
def test_encrypted_vault_backup_tamper_detection_and_restore(tmp_path, encrypted):
    """Runs a real, separate installation: own data dir, own key, real processes."""
    from security.encryption import generate_key_b64

    data = tmp_path / "data"
    env = {**os.environ, "NEXUS_DATA_DIR": str(data), "NEXUS_DATABASE_URL": "", "NEXUS_VAULT_KEY": generate_key_b64() if encrypted else "",
           "NEXUS_NEW_USER_PASSWORD": PASSWORD, "PYTHONPATH": str(ROOT)}
    env.pop("NEXUS_TEST_DATABASE_URL", None)
    assert _run(["scripts/create_user.py", "inv@backup.local", "Backup Tester", "investigator"], env).returncode == 0
    secret = b"CONFIDENTIAL FICTIONAL MEMO: the vault combination is 31-41-59."
    seed = f"""
import io
from fastapi.testclient import TestClient
from apps.api.main import app
from nexus_core import jobs
c = TestClient(app); c.__enter__()
h = {{"Authorization": "Bearer " + c.post("/api/v1/auth/login", json={{"email": "inv@backup.local", "password": "{PASSWORD}"}}).json()["access_token"]}}
case = c.post("/api/v1/cases", json={{"case_number": "BK-1", "title": "Backup case"}}, headers=h).json()
r = c.post("/api/v1/evidence/upload", data={{"case_id": case["id"]}}, files=[("files", ("memo.txt", io.BytesIO({secret!r}), "text/plain"))], headers=h).json()
jobs.drain()
print(r["items"][0]["id"], r["items"][0]["sha256"])
"""
    out = _run(["-c", seed], env)
    assert out.returncode == 0, out.stderr[-2000:]
    ev_id, sha = out.stdout.split()[-2:]
    assert sha == hashlib.sha256(secret).hexdigest()
    blobs = [p.read_bytes() for p in (data / "vault" / "originals").rglob("*") if p.is_file()]
    assert len(blobs) == 1 and (secret not in blobs[0]) == encrypted and (blobs[0][:4] == b"NXV1") == encrypted

    backup = tmp_path / "nexus.nxb"
    made = _run(["scripts/backup.py", "create", str(backup)], env)
    assert made.returncode == 0, made.stderr
    assert ("NOT encrypted" in made.stderr) == (not encrypted)
    raw = backup.read_bytes()
    assert (secret not in raw) == encrypted and (b"inv@backup.local" not in raw) == encrypted   # DB dump is protected too
    assert json.loads(_run(["scripts/backup.py", "verify", str(backup)], env).stdout)["ok"]

    tampered = tmp_path / "tampered.nxb"
    b = bytearray(raw)
    b[len(b) // 2] ^= 0x01
    tampered.write_bytes(bytes(b))
    assert _run(["scripts/backup.py", "verify", str(tampered)], env).returncode != 0
    truncated = tmp_path / "truncated.nxb"
    truncated.write_bytes(raw[: len(raw) - 4000])
    assert _run(["scripts/backup.py", "verify", str(truncated)], env).returncode != 0
    if encrypted:
        assert _run(["scripts/backup.py", "verify", str(backup)], {**env, "NEXUS_VAULT_KEY": generate_key_b64()}).returncode != 0   # wrong key

    restored = tmp_path / "restored"
    res = _run(["scripts/backup.py", "restore", str(backup), "--data-dir", str(restored)], env)
    assert res.returncode == 0, res.stderr
    assert _run(["scripts/backup.py", "restore", str(backup), "--data-dir", str(restored)], env).returncode != 0   # never overwrites
    check = f"""
from fastapi.testclient import TestClient
from apps.api.main import app
c = TestClient(app); c.__enter__()
h = {{"Authorization": "Bearer " + c.post("/api/v1/auth/login", json={{"email": "inv@backup.local", "password": "{PASSWORD}"}}).json()["access_token"]}}
v = c.post("/api/v1/evidence/verify", json={{"evidence_id": "{ev_id}"}}, headers=h).json()
f = c.get("/api/v1/evidence/{ev_id}/file", headers=h).content
print(v["match"], v["custody_chain"]["ok"], f == {secret!r})
"""
    after = _run(["-c", check], {**env, "NEXUS_DATA_DIR": str(restored)})
    assert after.returncode == 0, after.stderr[-2000:]
    assert after.stdout.split()[-3:] == ["True", "True", "True"]
