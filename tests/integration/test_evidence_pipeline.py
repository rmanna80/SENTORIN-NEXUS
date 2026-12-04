import hashlib

import pytest
from sqlalchemy import select

from nexus_core.db import session_scope
from nexus_core.models import CustodyEvent, Evidence, ModelExecution
from nexus_core.storage import Vault
from tests import helpers as H
from tests.conftest import drain, new_case, upload

API = "/api/v1"
REPORT = (b"INCIDENT REPORT\n\nReport No. IR-2231\n\nOn 2026-03-14 at 21:40 the reporting officer arrived at 1200 Harbor Road. "
          b"The alarm panel showed the rear door opened at 21:12.\n\nSee Attachment B and photo IMG_0042.jpg for details.\n")


@pytest.fixture(scope="module")
def case(client, alice):
    c = new_case(client, alice, "PIPE-1", "Pipeline case")
    img = H.jpeg(H.scene(3, texts=[((90, 80), "WAREHOUSE 14 DOCK B", 54), ((900, 760), "SN KX-4471-B", 17)]),
                 exif_dt="2026:03:14 21:47:10", gps=(35.2271, -80.8431))
    items = upload(client, alice, c["id"], [("scene.jpg", img), ("report.txt", REPORT), ("memo.pdf", H.pdf(["Memo page one about the dock.", "Second page mentions pallet 9."])),
                                            ("scan.pdf", H.scanned_pdf("SCANNED NOTICE\nGate code changed on 2026-03-10\nContact the night supervisor")),
                                            ("notes.docx", H.docx(["Follow-up with the alarm vendor.", "Camera 4 was offline."], "Case notes")),
                                            ("ledger.csv", b"invoice_id,amount,vendor\n" + b"".join(f"{1000 + i},{100 + i}.00,Harbor Logistics LLC\n".encode() for i in range(12)) + b"1012,98000.00,Harbor Logistics LLC\n")],
                   acquired_by="Ofc. Test", acquired_at="2026-03-15 08:30", acquired_from="Scene", acquisition_method="camera card copy")
    c["items"] = {i["original_filename"]: i for i in items}
    c["raw_image"] = img
    drain()
    return c


def detail(client, h, item):
    return client.get(f"{API}/evidence/{item['id']}", headers=h).json()


def test_upload_records_hash_custody_and_preserves_original(client, alice, case):
    item = case["items"]["scene.jpg"]
    assert item["sha256"] == hashlib.sha256(case["raw_image"]).hexdigest() and item["evidence_number"] == "EV-0001"
    r = client.get(f"{API}/evidence/{item['id']}/file", headers=alice)
    assert r.content == case["raw_image"] and r.headers["x-evidence-sha256"] == item["sha256"]
    chain = client.get(f"{API}/chain-of-custody", params={"evidence_id": item["id"]}, headers=alice).json()
    actions = [e["action"] for e in chain["items"]]
    assert actions[:2] == ["acquisition", "upload"] and {"hash_verification", "derived_artifact", "processing", "download"} <= set(actions)
    assert chain["chain"]["ok"] and chain["items"][1]["prev_event_id"] == chain["items"][0]["id"]
    with session_scope() as db:
        ev = db.get(Evidence, item["id"])
        assert Vault().get(ev.storage_key) == case["raw_image"]  # byte-identical after all processing


def test_image_analysis_uses_real_local_models(client, alice, case):
    d = detail(client, alice, case["items"]["scene.jpg"])
    assert d["status"] in ("completed", "requires_review")
    texts = " | ".join(r["text"] for r in d["regions"])
    assert "WAREHOUSE 14 DOCK B" in texts and "KX-4471-B" in texts
    small = next(r for r in d["regions"] if "KX-4471" in r["text"])
    assert 880 <= small["x"] <= 920 and 740 <= small["y"] <= 790  # original pixel coordinates
    kinds = {o["kind"] for o in d["observations"]}
    assert {"quality", "colors", "integrity", "hidden_detail_coverage", "capture_time", "gps"} <= kinds
    assert {h["algorithm"] for h in d["hashes"]} == {"sha256", "phash", "dhash"}
    assert {v["kind"] for v in d["versions"]} >= {"preview", "ela"}
    meta = next(m for m in d["metadata"] if m["source"] == "exif")["data"]
    assert meta["exif"]["DateTimeOriginal"] == "2026:03:14 21:47:10" and abs(meta["gps"]["lat"] - 35.2271) < 1e-3
    with session_scope() as db:
        runs = {m.model_name: m for m in db.execute(select(ModelExecution).where(ModelExecution.evidence_id == d["id"])).scalars()}
    assert "PP-OCRv3" in runs["pp-ocrv3"].model_version and runs["yolox-tiny-coco"].ok and runs["yolox-tiny-coco"].duration_ms > 0
    assert "sha256:427cc366d34e" in runs["yolox-tiny-coco"].model_version


def test_preview_is_reencoded_and_full_res_matches_pixels(client, alice, case):
    item = case["items"]["scene.jpg"]
    prev = client.get(f"{API}/evidence/{item['id']}/view", headers=alice)
    assert prev.headers["content-type"] == "image/jpeg" and prev.content != case["raw_image"] and b"Exif" not in prev.content[:200]
    full = client.get(f"{API}/evidence/{item['id']}/full", headers=alice)
    assert full.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_documents_parsed_with_page_and_passage_provenance(client, alice, case):
    pages = client.get(f"{API}/evidence/{case['items']['memo.pdf']['id']}/pages", headers=alice).json()
    assert [p["page_number"] for p in pages["items"]] == [1, 2] and pages["items"][1]["extraction_method"] == "pdf-native-text"
    assert "pallet 9" in pages["items"][1]["passages"][0]["text"] and pages["renderable"]
    png = client.get(f"{API}/evidence/{case['items']['memo.pdf']['id']}/pages/2/image", headers=alice)
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get(f"{API}/evidence/{case['items']['memo.pdf']['id']}/pages/9/image", headers=alice).status_code == 404
    scan = client.get(f"{API}/evidence/{case['items']['scan.pdf']['id']}/pages", headers=alice).json()
    assert scan["items"][0]["extraction_method"].startswith("ocr-tesseract") and "Gate code changed" in scan["items"][0]["text"]
    assert detail(client, alice, case["items"]["scan.pdf"])["status"] == "requires_review"  # OCR-read pages need a human check
    d = detail(client, alice, case["items"]["report.txt"])
    assert d["document"]["doc_type"] == "incident_report"
    ents = {(e["type"], e["normalized"]) for e in d["entities"]}
    assert ("attachment_ref", "attachment B") in ents and ("file_ref", "img_0042.jpg") in ents and ("location", "1200 harbor road") in ents
    assert detail(client, alice, case["items"]["notes.docx"])["document"]["title"] == "Case notes"
    led = client.get(f"{API}/evidence/{case['items']['ledger.csv']['id']}/pages", headers=alice).json()
    assert led["items"][0]["tables"][0]["columns"] == ["invoice_id", "amount", "vendor"] and len(led["items"][0]["tables"][0]["rows"]) == 13


def test_exact_duplicate_detected_not_reprocessed(client, alice, case):
    dup = upload(client, alice, case["id"], [("scene_copy.jpg", case["raw_image"])])[0]
    assert dup["duplicate_of_id"] == case["items"]["scene.jpg"]["id"] and dup["status"] == "completed"
    assert "Exact duplicate" in dup["status_detail"]
    assert drain() == 0


def test_on_demand_verification_detects_tampering(client, alice, case):
    item = case["items"]["notes.docx"]
    ok = client.post(f"{API}/evidence/verify", json={"evidence_id": item["id"]}, headers=alice).json()
    assert ok["match"] and ok["custody_chain"]["ok"] and ok["computed_sha256"] == item["sha256"]
    with session_scope() as db:
        key = db.get(Evidence, item["id"]).storage_key
    p = Vault().root / key
    original = p.read_bytes()
    p.chmod(0o640)
    p.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    try:
        bad = client.post(f"{API}/evidence/verify", json={"evidence_id": item["id"]}, headers=alice).json()
        assert bad["match"] is False and bad["computed_sha256"] != item["sha256"]
    finally:
        p.write_bytes(original)
    with session_scope() as db:
        ctx = [e.context for e in db.execute(select(CustodyEvent).where(CustodyEvent.evidence_id == item["id"], CustodyEvent.action == "hash_verification")).scalars()]
    assert any(c.get("match") is False for c in ctx) and any(c.get("match") is True for c in ctx)


def test_enhancement_creates_separate_documented_artifact(client, alice, case):
    item = case["items"]["scene.jpg"]
    before = detail(client, alice, item)
    r = client.post(f"{API}/evidence/{item['id']}/enhance", json={"op": "brightness_contrast", "params": {"contrast": 1.6, "brightness": 20}, "save": True}, headers=alice)
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG" and r.headers["x-version-id"]
    after = detail(client, alice, item)
    assert after["sha256"] == before["sha256"]
    v = next(v for v in after["versions"] if v["id"] == r.headers["x-version-id"])
    assert v["kind"] == "enhancement" and v["params"] == {"op": "brightness_contrast", "contrast": 1.6, "brightness": 20}
    assert client.get(f"{API}/evidence/{item['id']}/file", headers=alice).content == case["raw_image"]
    assert client.post(f"{API}/evidence/{item['id']}/enhance", json={"op": "super_resolution"}, headers=alice).status_code == 400
    assert client.post(f"{API}/evidence/{item['id']}/enhance", json={"op": "crop", "params": {}}, headers=alice).status_code == 400
    hist = client.get(f"{API}/evidence/{item['id']}/histogram", headers=alice).json()
    assert len(hist["r"]) == 256 and sum(hist["g"]) == 1280 * 860


def test_search_and_cited_assistant(client, alice, case):
    s = client.get(f"{API}/search", params={"q": "rear door alarm panel", "case_id": case["id"]}, headers=alice).json()
    assert s["passages"][0]["filename"] == "report.txt" and s["passages"][0]["page"] == 1
    s2 = client.get(f"{API}/search", params={"q": "KX-4471-B", "case_id": case["id"]}, headers=alice).json()
    assert s2["passages"][0]["source_kind"] == "image_ocr" and "bbox" in s2["passages"][0]["locator"]
    a = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "When did the alarm panel show the rear door opened?"}, headers=alice).json()
    assert a["mode"] == "extractive" and not a["insufficient"]
    cit = a["statements"][0]["citations"][0]
    assert cit["filename"] == "report.txt" and "21:12" in cit["quote"] and cit["passage_id"] and cit["locator"]["page"] == 1
    none = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "Who manufactured the getaway helicopter?"}, headers=alice).json()
    assert none["insufficient"] and none["statements"] == [] and "does not support a conclusion" in none["answer"]


def test_manual_region_annotation_and_reprocess(client, alice, case):
    item = case["items"]["scene.jpg"]
    r = client.post(f"{API}/evidence/{item['id']}/regions", json={"x": 10, "y": 20, "w": 100, "h": 50, "text": "scuff mark"}, headers=alice)
    assert r.status_code == 201 and r.json()["kind"] == "manual"
    j = client.post(f"{API}/evidence/{item['id']}/reprocess", headers=alice)
    assert j.status_code == 202
    drain()
    d = detail(client, alice, item)
    assert d["status"] in ("completed", "requires_review")
    assert sum(1 for x in d["regions"] if x["kind"] == "ocr" and "WAREHOUSE" in x["text"]) == 1  # no duplicated analysis rows
