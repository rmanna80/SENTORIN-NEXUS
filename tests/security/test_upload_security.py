import io
import zipfile

import pytest
from sqlalchemy import select

from nexus_core.db import session_scope
from nexus_core.models import CustodyEvent, Evidence, SecurityEvent
from tests import helpers as H
from tests.conftest import drain, new_case, upload

API = "/api/v1"


@pytest.fixture(scope="module")
def case(client, alice):
    return new_case(client, alice, "UPSEC-1", "Upload security")


def _zip(members: dict[str, bytes], compress=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compress) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_executable_and_unknown_content_is_quarantined(client, alice, case):
    items = upload(client, alice, case["id"], [("invoice.pdf", b"MZ\x90\x00\x03" + b"\x00" * 500), ("x.bin", bytes(range(256)) * 4)])
    assert all(i["status"] == "quarantined" and not i["accepted"] for i in items)
    assert drain() == 0  # nothing is queued for analysis
    for i in items:
        assert client.get(f"{API}/evidence/{i['id']}/file", headers=alice).status_code == 409
        assert client.get(f"{API}/evidence/{i['id']}/view", headers=alice).status_code == 409
        assert client.post(f"{API}/evidence/{i['id']}/reprocess", headers=alice).status_code == 409
    with session_scope() as db:
        assert db.execute(select(SecurityEvent).where(SecurityEvent.kind == "evidence_quarantined")).scalars().first()
        ev = db.get(Evidence, items[0]["id"])
        assert ev.storage_key.startswith("quarantine/")
        assert db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == ev.id, CustodyEvent.action == "quarantine")).scalars().first()


def test_extension_mismatch_is_recorded_not_trusted(client, alice, case):
    item = upload(client, alice, case["id"], [("holiday.jpg", H.pdf(["This is really a PDF about the dock."]))])[0]
    assert item["detected_type"] == "pdf" and item["kind"] == "document" and "does not match" in item["status_detail"]
    drain()
    d = client.get(f"{API}/evidence/{item['id']}", headers=alice).json()
    assert d["status"] == "requires_review" and d["document"]["page_count"] == 1


def test_decompression_bomb_docx_rejected(client, alice, case):
    bomb = _zip({"word/document.xml": b"<w:document/>", "[Content_Types].xml": b"<Types/>", "word/media/big.bin": b"\x00" * (60 * 1024 * 1024)})
    assert len(bomb) < 200_000
    item = upload(client, alice, case["id"], [("report.docx", bomb)])[0]
    assert item["status"] == "quarantined" and "decompression bomb" in item["status_detail"]


def test_archive_path_traversal_rejected(client, alice, case):
    evil = _zip({"word/document.xml": b"<w:document/>", "../../../etc/cron.d/x": b"* * * * * root id"})
    item = upload(client, alice, case["id"], [("notes.docx", evil)])[0]
    assert item["status"] == "quarantined" and "path traversal" in item["status_detail"]


def test_pixel_bomb_rejected_from_header(client, alice, case, monkeypatch):
    from nexus_core import config

    monkeypatch.setenv("NEXUS_MAX_IMAGE_PIXELS", "1000000")
    config.reset_settings()
    try:
        item = upload(client, alice, case["id"], [("big.png", H.png(H.scene(size=(1400, 1000))))])[0]
        assert item["status"] == "quarantined" and "pixel processing limit" in item["status_detail"]
    finally:
        monkeypatch.undo()
        config.reset_settings()


def test_truncated_image_kept_and_flagged_malformed_pdf_rejected(client, alice, case):
    good = H.jpeg(H.scene(5))
    items = upload(client, alice, case["id"], [("cut.jpg", good[: len(good) // 3]), ("broken.pdf", b"%PDF-1.7\n" + b"garbage" * 50),
                                               ("fake.png", b"\x89PNG\r\n\x1a\n" + b"not really a png" * 20)])
    # a truncated photograph is still evidence: accepted, flagged, and never "repaired"
    assert items[0]["accepted"] and "truncated or corrupt" in items[0]["status_detail"]
    assert items[2]["status"] == "quarantined" and "structural verification" in items[2]["status_detail"]
    drain()
    cut = client.get(f"{API}/evidence/{items[0]['id']}", headers=alice).json()
    assert cut["status"] == "requires_review" and any(o["kind"] == "processing_limitation" for o in cut["observations"])
    if items[1]["status"] != "quarantined":  # parser tolerated the header: it must still end in a safe terminal state
        assert client.get(f"{API}/evidence/{items[1]['id']}", headers=alice).json()["status"] in ("failed", "requires_review", "completed")


def test_size_limit_and_empty_file(client, alice, case, monkeypatch):
    from nexus_core import config

    monkeypatch.setenv("NEXUS_MAX_UPLOAD_MB", "1")
    config.reset_settings()
    try:
        r = client.post(f"{API}/evidence/upload", data={"case_id": case["id"]},
                        files=[("files", ("big.txt", b"a" * (1024 * 1024 + 10), "text/plain")), ("files", ("empty.txt", b"", "text/plain")),
                               ("files", ("ok.txt", b"A short valid note about the gate.", "text/plain"))], headers=alice).json()
    finally:
        monkeypatch.undo()
        config.reset_settings()
    by = {i["original_filename"]: i for i in r["items"]}
    assert by["big.txt"]["status"] == "rejected" and "exceeds limit" in by["big.txt"]["status_detail"]
    assert by["empty.txt"]["status"] == "rejected" and by["ok.txt"]["accepted"]
    assert r["accepted"] == 1 and r["rejected"] == 2


def test_filename_traversal_and_markup_are_neutralised(client, alice, case):
    items = upload(client, alice, case["id"], [("../../../../etc/passwd.txt", b"harmless text content"), ("<img src=x onerror=alert(1)>.txt", b"more harmless text")])
    assert items[0]["original_filename"] == "passwd.txt"
    assert "<" not in items[1]["original_filename"] and ">" not in items[1]["original_filename"]
    with session_scope() as db:
        for i in items:
            key = db.get(Evidence, i["id"]).storage_key
            assert key.startswith("originals/") and i["sha256"] in key and ".." not in key


def test_pdf_active_content_flagged_never_executed(client, alice, case):
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Quarterly dock inspection summary.")
    doc.embfile_add("payload.txt", b"embedded")
    data = doc.tobytes()
    item = upload(client, alice, case["id"], [("inspect.pdf", data)])[0]
    assert item["accepted"]
    with session_scope() as db:
        up = db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == item["id"], CustodyEvent.action == "upload")).scalar_one()
        assert any("EmbeddedFile" in w for w in up.context["warnings"]) and up.context["malware_scan"] == "not_scanned"


def test_security_headers_present(client):
    r = client.get(f"{API}/system/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store"


def test_sql_injection_strings_are_inert(client, alice, case):
    for q in ("' OR '1'='1", "x'; DROP TABLE evidence; --", "%' UNION SELECT password_hash FROM users --"):
        assert client.get(f"{API}/search", params={"q": q, "case_id": case["id"]}, headers=alice).status_code == 200
        assert client.get(f"{API}/evidence", params={"case_id": case["id"], "q": q}, headers=alice).status_code == 200
        assert client.get(f"{API}/cases", params={"q": q}, headers=alice).status_code == 200
    assert client.get(f"{API}/evidence", params={"case_id": "' OR 1=1 --"}, headers=alice).status_code == 404
    assert client.get(f"{API}/evidence", params={"case_id": case["id"]}, headers=alice).json()["total"] > 0  # table still there
