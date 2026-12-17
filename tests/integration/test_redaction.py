"""A redacted disclosure package: protected details are gone from every file and record in it, files that cannot be
checked are withheld and listed, originals are untouched, and other cases cannot see or use the list."""
import hashlib
import io
import json
import zipfile

import pymupdf

from datasets.synthetic import builders as b
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"
SECRETS = ("ortiz", "0142", "alder lane")


def _files():
    statement = ("Statement of Maya Ortiz taken on 3 March 2026 at 14 Alder Lane.\n\nMaya Ortiz said the caller rang from 555-0142 at about 9 pm. "
                 "She said Dr Hale examined her on 4 March 2026.\n")
    calls = "date,time,from,to,duration_s\n2026-03-03,21:02,555-0142,555-0700,180\n2026-03-03,21:40,555-0142,555-0700,60\n"
    return [("maya_ortiz_statement.txt", statement.encode()), ("calls.csv", calls.encode()),
            ("clinic_note.pdf", b.pdf(["Clinic note. Patient: Maya Ortiz, 14 Alder Lane. Examined by Dr Hale on 4 March 2026."])),
            ("school_report.docx", b.docx(["School report concerning Maya Ortiz.", "The teacher telephoned 555 0142 on 5 March 2026."])),
            ("scan.pdf", b.scanned_pdf("Handwritten note about Maya Ortiz")),
            ("photo.png", b.png(b.scene(seed=5)))]


def _zip(r):
    assert r.status_code == 200, r.text
    return zipfile.ZipFile(io.BytesIO(r.content))


def test_redacted_package_end_to_end(client, alice, bob):
    c = new_case(client, alice, "RED-1", "Report concerning Maya Ortiz")
    items = upload(client, alice, c["id"], _files())
    drain()
    run_analysis(client, alice, c["id"])
    q = {"case_id": c["id"]}

    # nothing to redact yet: a redacted package is refused rather than produced unredacted
    assert client.get(f"{API}/disclosure/package", params={**q, "redacted": "true"}, headers=alice).status_code == 409
    for text, cat in (("Maya Ortiz", "protected_person"), ("555-0142", "contact_detail"), ("14 Alder Lane", "address")):
        r = client.post(f"{API}/redactions", json={**q, "text": text, "category": cat}, headers=alice)
        assert r.status_code == 201, r.text
    assert client.post(f"{API}/redactions", json={**q, "text": "maya  ortiz"}, headers=alice).status_code == 409          # already protected
    assert client.post(f"{API}/redactions", json={**q, "text": "ab"}, headers=alice).status_code == 422                   # would blank ordinary text
    assert client.post(f"{API}/redactions", json={**q, "text": "Dr Hale", "category": "nonsense"}, headers=alice).status_code == 422
    listed = client.get(f"{API}/redactions", params=q, headers=alice).json()
    assert [p["text"] for p in listed["items"]] == ["Maya Ortiz", "555-0142", "14 Alder Lane"]

    pv = client.get(f"{API}/redactions/preview", params=q, headers=alice).json()
    plans = {i["filename"]: i for i in pv["items"]}
    assert plans["maya_ortiz_statement.txt"]["plan"] == "text" and plans["maya_ortiz_statement.txt"]["places_in_stored_text"] >= 3 and plans["maya_ortiz_statement.txt"]["filename_matches"]
    assert plans["clinic_note.pdf"]["plan"] == "pdf" and plans["school_report.docx"]["plan"] == "text_only" and plans["photo.png"]["plan"] == "unchecked"
    assert pv["totals"]["withheld_unless_included"] == 1 and pv["totals"]["with_matches"] >= 4

    z = _zip(client.get(f"{API}/disclosure/package", params={**q, "redacted": "true"}, headers=alice))
    names = z.namelist()
    # 1. no protected detail is readable anywhere in the package: file names, text files, PDFs, records
    for n in names:
        assert not any(s in n.lower().replace("_", " ") for s in SECRETS), n
        data = z.read(n)
        text = " ".join(p.get_text() for p in pymupdf.open(stream=data, filetype="pdf")) if n.endswith(".pdf") else data.decode("utf-8", "ignore")
        low = text.lower()
        assert not any(s in low for s in SECRETS) and "5550142" not in low and "555 0142" not in low, n
        if n.endswith(".pdf"):
            assert b"Ortiz" not in data
    # 2. what each item became
    man = json.loads(z.read("manifest.json"))
    assert man["redacted"] is True and man["format"].endswith("-redacted") and "Ortiz" not in man["title"]
    by = {f["evidence_number"]: f for f in man["files"]}
    num = {i["original_filename"]: i["evidence_number"] for i in items}
    assert by[num["maya_ortiz_statement.txt"]]["redaction"] == "redacted" and by[num["calls.csv"]]["redaction"] == "redacted"
    assert by[num["clinic_note.pdf"]]["redaction"] == "redacted" and by[num["school_report.docx"]]["redaction"] == "text_only"
    assert by[num["school_report.docx"]]["path"].endswith(".extracted.txt")
    for held in ("scan.pdf", "photo.png"):                                      # cannot be checked by reading: listed with the hash, bytes withheld
        assert by[num[held]]["redaction"] == "withheld" and by[num[held]]["path"] is None and by[num[held]]["original_sha256"]
    assert not [n for n in names if n.endswith((".png", ".docx"))]
    st = z.read(by[num["maya_ortiz_statement.txt"]]["path"]).decode()
    assert "Dr Hale examined her" in st and st.count("[REDACTED - protected person]") == 2 and "[REDACTED - address]" in st      # the rest is intact
    # 3. hashes: the released copy is what the manifest says; the original's hash is still recorded
    for f in man["files"]:
        if f["path"]:
            assert hashlib.sha256(z.read(f["path"])).hexdigest() == f["released_sha256"]
            assert f"{f['released_sha256']}  {f['path']}" in z.read("manifest.sha256").decode()
    # 4. the log says what was done without repeating the details; findings are all still there
    log = json.loads(z.read("redaction_log.json"))
    assert log["withheld"] == 2 and log["protected_details_entered"] == 3 and log["places_redacted_in_evidence_by_category"]["protected_person"] >= 4
    assert any("no readable text layer" in i["reason"] for i in log["items"]) and "THIS IS A REDACTED COPY" in z.read("README.txt").decode()
    full = _zip(client.get(f"{API}/disclosure/package", params=q, headers=alice))
    assert len(json.loads(full.read("findings.json"))["findings"]) == len(json.loads(z.read("findings.json"))["findings"])
    # 5. the unredacted package and the stored originals are unchanged
    assert b"Maya Ortiz" in full.read(f"evidence/{num['maya_ortiz_statement.txt']}_maya_ortiz_statement.txt") and "redaction_log.json" not in full.namelist()
    orig = client.get(f"{API}/evidence/{items[0]['id']}/file", headers=alice)
    assert hashlib.sha256(orig.content).hexdigest() == items[0]["sha256"]

    # a person may choose to include what could not be checked; the package says so
    z2 = _zip(client.get(f"{API}/disclosure/package", params={**q, "redacted": "true", "include_unchecked": "true"}, headers=alice))
    log2 = json.loads(z2.read("redaction_log.json"))
    assert log2["included_unchecked"] == 1 and any(n.endswith(".png") for n in z2.namelist()) and "INCLUDE them unchecked" in z2.read("README.txt").decode()
    assert log2["withheld"] == 1                                                # the scanned PDF is still withheld: its text layer cannot be checked

    # the audit log records that details were added and a redacted copy produced, never the details
    with_audit = client.get(f"{API}/audit/verify", headers=alice)
    assert with_audit.status_code in (200, 403)
    from sqlalchemy import select

    from nexus_core.db import session_factory
    from nexus_core.models import AuditEvent, CustodyEvent
    from security.audit import verify_audit_chain
    with session_factory()() as db:
        assert verify_audit_chain(db)["ok"]
        evs = db.execute(select(AuditEvent).where(AuditEvent.case_id == c["id"])).scalars().all()
        assert sum(1 for e in evs if e.action == "redaction.add") == 3 and any(e.action == "disclosure.export" and e.detail.get("redacted") for e in evs)
        assert not any(s in json.dumps(e.detail).lower() for e in evs for s in ("ortiz", "0142", "alder"))
        assert any(cu.context.get("redacted_copy") for cu in db.execute(select(CustodyEvent).where(CustodyEvent.case_id == c["id"], CustodyEvent.action == "export")).scalars())

    # removing a detail stops it being redacted; another organisation's user can neither see nor change the list
    gone = listed["items"][1]["id"]
    for call in (client.get(f"{API}/redactions", params=q, headers=bob), client.get(f"{API}/redactions/preview", params=q, headers=bob),
                 client.post(f"{API}/redactions", json={**q, "text": "Dr Hale"}, headers=bob), client.delete(f"{API}/redactions/{gone}", headers=bob),
                 client.get(f"{API}/disclosure/package", params={**q, "redacted": "true"}, headers=bob)):
        assert call.status_code == 404
    assert client.delete(f"{API}/redactions/{gone}", headers=alice).status_code == 200
    assert client.delete(f"{API}/redactions/{gone}", headers=alice).status_code == 404
    z3 = _zip(client.get(f"{API}/disclosure/package", params={**q, "redacted": "true"}, headers=alice))
    assert "555-0142" in z3.read(by[num["calls.csv"]]["path"]).decode()
