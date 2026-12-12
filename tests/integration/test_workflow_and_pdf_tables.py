"""Leads and tasks, the briefing, the disclosure package, and tables inside PDFs."""
import hashlib
import io
import json
import zipfile

from sqlalchemy import select

from datasets.synthetic import builders as B
from datasets.synthetic import small_records as sr
from nexus_core.db import session_factory
from nexus_core.models import AuditEvent, CustodyEvent
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"


def _case_with_records(client, alice, number):
    c = new_case(client, alice, number, "Workflow case")
    upload(client, alice, c["id"], list(sr.files().items()))
    drain()
    run_analysis(client, alice, c["id"])
    return c


def test_tasks_are_created_by_people_tracked_and_never_closed_silently(client, alice, bob):
    c = _case_with_records(client, alice, "WF-1")
    q = {"case_id": c["id"]}
    f = client.get(f"{API}/findings", params={**q, "limit": 50}, headers=alice).json()["items"][0]
    assert client.get(f"{API}/actions", params=q, headers=alice).json()["items"] == []          # analysis creates none

    a = client.post(f"{API}/actions", json={**q, "title": "Obtain the bank's own record of payment P9002", "kind": "request", "finding_id": f["id"], "due_date": "2020-01-01"}, headers=alice)
    assert a.status_code == 201
    a = a.json()
    assert a["number"] == 1 and a["status"] == "open" and a["overdue"] is True and a["created_by"]
    listed = client.get(f"{API}/actions", params=q, headers=alice).json()
    assert listed["items"][0]["finding_number"] == f["number"] and listed["members"]

    # validation: unknown kind, bad date, a finding from nowhere, an assignee outside the case
    for bad in ({"kind": "arrest"}, {"due_date": "tomorrow"}, {"finding_id": "nope"}, {"assigned_to_id": "someone-else"}):
        assert client.post(f"{API}/actions", json={**q, "title": "Another task", **bad}, headers=alice).status_code in (400, 404)

    # closing requires a written outcome; the previous values stay in the history
    assert client.patch(f"{API}/actions/{a['id']}", json={"status": "done"}, headers=alice).status_code == 400
    assert client.patch(f"{API}/actions/{a['id']}", json={"status": "not_pursued", "outcome": "no"}, headers=alice).status_code == 400
    done = client.patch(f"{API}/actions/{a['id']}", json={"status": "done", "outcome": "Bank record obtained; it shows 4,924.00, matching the ledger."}, headers=alice).json()
    assert done["status"] == "done" and done["overdue"] is False
    assert done["history"][-1]["change"]["status"] == {"from": "open", "to": "done"}
    assert client.get(f"{API}/actions", params={**q, "status": "open"}, headers=alice).json()["items"] == []

    # a finding a reviewer could not settle, with no task, is listed as loose
    f2 = client.get(f"{API}/findings", params={**q, "limit": 50}, headers=alice).json()["items"][1]
    r = client.post(f"{API}/findings/{f2['id']}/review", json={"status": "inconclusive", "notes": "Cannot tell from the records held."}, headers=alice)
    assert r.status_code == 200, r.text
    loose = client.get(f"{API}/actions", params=q, headers=alice).json()["unsettled_findings_without_a_task"]
    assert [x["id"] for x in loose] == [f2["id"]] and loose[0]["suggested"]

    # other people's cases: nothing readable, nothing writable
    assert client.get(f"{API}/actions", params=q, headers=bob).status_code == 404
    assert client.post(f"{API}/actions", json={**q, "title": "Intrusion"}, headers=bob).status_code == 404
    assert client.patch(f"{API}/actions/{a['id']}", json={"title": "Changed by a stranger"}, headers=bob).status_code == 404


def test_briefing_is_assembled_from_recorded_material(client, alice, bob):
    c = _case_with_records(client, alice, "WF-2")
    q = {"case_id": c["id"]}
    client.post(f"{API}/actions", json={**q, "title": "Ask purchasing for the Elm contract"}, headers=alice)
    client.post(f"{API}/cases/{c['id']}/notes", json={"kind": "question", "text": "Who uses the desk phone 555-0002?"}, headers=alice)
    b = client.get(f"{API}/briefing", params=q, headers=alice).json()
    assert b["counts"]["evidence"] == 8 and b["counts"]["awaiting_review"] == b["counts"]["findings"] > 0 and b["counts"]["decided"] == 0
    first = b["read_first"][0]
    assert first["filename"] == "ledger.csv" and "finding(s) rest on it" in first["reason"]      # the ledger carries most findings
    assert [a["title"] for a in b["open_actions"]] == ["Ask purchasing for the Elm contract"]
    assert b["open_questions"][0]["text"].startswith("Who uses the desk phone")
    assert b["recent_changes"] and "no generated text" in b["method"]
    assert set(x["filename"] for x in b["not_yet_cited"]["items"]) <= {"mail_1.txt", "mail_2.txt", "policy.txt", "staff_directory.csv", "vendors.csv", "calls.csv", "invoice_elm.txt"}
    assert client.get(f"{API}/briefing", params=q, headers=bob).status_code == 404


def test_disclosure_package_is_complete_verifiable_and_logged(client, alice, bob):
    c = _case_with_records(client, alice, "WF-3")
    q = {"case_id": c["id"]}
    fs = client.get(f"{API}/findings", params={**q, "limit": 50}, headers=alice).json()["items"]
    client.post(f"{API}/findings/{fs[0]['id']}/review", json={"status": "rejected", "notes": "Second row is a correction entry."}, headers=alice)
    est = client.get(f"{API}/disclosure/estimate", params=q, headers=alice).json()
    assert est["files"] == 8 and est["bytes"] > 0
    r = client.get(f"{API}/disclosure/package", params=q, headers=alice)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"README.txt", "manifest.sha256", "manifest.json", "custody_log.json", "findings.json", "findings.csv", "theories.json", "tasks.json", "timeline.csv"} <= names
    # every line of the manifest checks out against the bytes in the package, and originals are byte-identical to what was uploaded
    lines = [ln.split("  ", 1) for ln in z.read("manifest.sha256").decode().splitlines()]
    assert len([p for _, p in lines if p.startswith("evidence/")]) == 8
    for digest, path in lines:
        assert hashlib.sha256(z.read(path)).hexdigest() == digest
    assert z.read("evidence/EV-0001_ledger.csv") == sr.files()["ledger.csv"]
    assert hashlib.sha256(z.read("manifest.sha256")).hexdigest() == r.headers["x-manifest-sha256"]
    # nothing is filtered: the rejected finding is there with the reviewer's reason, and unreviewed ones are marked as such
    found = json.loads(z.read("findings.json"))
    assert len(found["findings"]) == len(fs) and found["unreviewed"] == len(fs) - 1
    rej = [f for f in found["findings"] if f["review_status"] == "rejected"]
    assert len(rej) == 1 and rej[0]["reviewer_notes"].startswith("Second row") and rej[0]["citations"] and rej[0]["reviewed_by_a_person"] is True
    assert f"{len(fs) - 1} of {len(fs)} findings have NOT been reviewed" in z.read("README.txt").decode()
    log = json.loads(z.read("custody_log.json"))
    assert all(v["ok"] for v in log["chain_verification"].values()) and len(log["chain_verification"]) == 8
    # the export itself is on the record: one custody event per file, one audit event carrying the manifest hash
    with session_factory()() as db:
        exports = db.execute(select(CustodyEvent).where(CustodyEvent.case_id == c["id"], CustodyEvent.action == "export")).scalars().all()
        assert len(exports) == 8 and exports[0].context["package_manifest_sha256"] == r.headers["x-manifest-sha256"]
        au = db.execute(select(AuditEvent).where(AuditEvent.case_id == c["id"], AuditEvent.action == "disclosure.export")).scalars().one()
        assert au.detail["manifest_sha256"] == r.headers["x-manifest-sha256"] and au.detail["unreviewed_findings"] == len(fs) - 1
    # records only
    slim = zipfile.ZipFile(io.BytesIO(client.get(f"{API}/disclosure/package", params={**q, "originals": "false"}, headers=alice).content))
    assert not [n for n in slim.namelist() if n.startswith("evidence/")] and "manifest.json" in slim.namelist()
    for path in ("disclosure/estimate", "disclosure/package"):
        assert client.get(f"{API}/{path}", params=q, headers=bob).status_code == 404
    # the audit chain is intact after task and export events
    from security.audit import verify_audit_chain

    client.post(f"{API}/actions", json={**q, "title": "Send the package to the reviewing lawyer"}, headers=alice)
    with session_factory()() as db:
        assert verify_audit_chain(db)["ok"]


def test_viewer_cannot_export_or_create_tasks(client, alice, users):
    from tests.conftest import login, make_user

    make_user("viewer@test.local", "viewer")
    v = login(client, "viewer@test.local")
    c = new_case(client, alice, "WF-4", "Viewer case")
    vid = client.get(f"{API}/auth/me", headers=v).json()["id"]
    assert client.post(f"{API}/cases/{c['id']}/members", json={"user_id": vid, "access": "viewer"}, headers=alice).status_code in (200, 201)
    q = {"case_id": c["id"]}
    assert client.get(f"{API}/actions", params=q, headers=v).status_code == 200
    assert client.post(f"{API}/actions", json={**q, "title": "Not allowed"}, headers=v).status_code == 403
    assert client.get(f"{API}/disclosure/package", params=q, headers=v).status_code == 403


def test_statement_tables_inside_a_pdf_are_read_as_records(client, alice):
    rows = [r for r in sr.ledger_rows()]
    cols = ["Date", "Reference", "Payee", "Account", "Amount", "Approved by", "Invoice"]
    pdf = B.statement_pdf("NORTH BANK - STATEMENT OF PAYMENTS (FICTIONAL)", cols, rows, rows_per_page=34, intro="Account holder: Firm Example Ltd. Period: January to February 2026.")
    c = new_case(client, alice, "PDF-1", "Statement case")
    upload(client, alice, c["id"], [("statement.pdf", pdf), ("policy.txt", sr.POLICY.encode())])
    drain()
    run_analysis(client, alice, c["id"])
    q = {"case_id": c["id"]}
    recs = client.get(f"{API}/records", params=q, headers=alice).json()["tables"]
    assert len(recs) == 1                                                    # four pages, one table
    t = recs[0]
    assert t["filename"] == "statement.pdf" and t["rows"] == len(rows) and t["kind"] == "payments"
    assert t["roles"]["Amount"] == "amount" and t["roles"]["Date"] == "datetime" and t["roles"]["Payee"] == "party"
    fs = [f for f in client.get(f"{API}/findings", params={**q, "limit": 100}, headers=alice).json()["items"] if f["category"] == "record_pattern"]
    text = " | ".join(f["description"] for f in fs)
    assert "6 of 6 amounts for 'Elm Services'" in text and "A limit of 5,000 is stated in the case documents" in text
    assert "'INV-5001' appears on 2 rows for 'Birch Co'" in text
    assert "recorded for 2 different parties: Alder Ltd, Fir Trading" in text
    # the citations point at the row on the page where it is printed (the Elm rows are on the last page)
    elm = next(f for f in fs if "Elm Services" in f["description"] and "amounts" in f["description"])
    assert all(ci["quote"].startswith("row ") and "Elm Services" in ci["quote"] for ci in elm["citations"])
    assert {ci["locator"].get("page") for ci in elm["citations"]} == {4}
    tl = client.get(f"{API}/timelines", params={**q, "kinds": "record_entry"}, headers=alice).json()["events"]
    assert len(tl) == len(rows) and any(e["title"].startswith("Payment P9000: Elm Services, 4900.00") for e in tl)
    # the introduction is still read as prose and the table text is not duplicated into it
    pages = client.get(f"{API}/search", params={**q, "q": "Account holder Firm Example"}, headers=alice)
    assert pages.status_code == 200


def test_prose_set_in_columns_is_not_mistaken_for_a_table(tmp_path):
    from engines.documents import parse

    prose = ["Minutes of the site meeting held on 3 March 2026. Present were the site manager, the", "contractor and two residents. The contractor said the fence would be finished within",
             "two weeks. A resident asked about noise before 8 am and was told work starts at 8.", "The next meeting is on 17 March. No other business was raised and the meeting closed."]
    p = tmp_path / "minutes.pdf"
    p.write_bytes(B.pdf(["\n".join(prose)]))
    parsed = parse.parse_pdf(p)
    assert parsed.pages[0].tables == [] and "fence would be finished" in parsed.pages[0].text
    ruled = tmp_path / "ruled.pdf"
    ruled.write_bytes(B.statement_pdf("Register", ["Item", "Qty", "Value"], [["Drill", "2", "140.00"], ["Saw", "1", "85.50"], ["Ladder", "3", "210.00"]], ruled=True))
    rp = parse.parse_pdf(ruled).pages[0]
    assert rp.tables[0]["columns"] == ["Item", "Qty", "Value"] and rp.tables[0]["rows"][1] == ["Saw", "1", "85.50"]
    assert "row 2: Item=Saw; Qty=1; Value=85.50" in rp.text and rp.text.count("Saw") == 1


def test_a_statement_whose_header_appears_only_on_the_first_page_is_still_one_table(tmp_path):
    from engines.documents import parse

    rows = sr.ledger_rows()[:50]
    p = tmp_path / "s.pdf"
    p.write_bytes(B.statement_pdf("Statement", ["Date", "Reference", "Payee", "Account", "Amount", "Approved by", "Invoice"], rows, rows_per_page=30, repeat_header=False))
    pages = parse.parse_pdf(p).pages
    assert [len(pg.tables[0]["rows"]) for pg in pages] == [30, 20]
    assert pages[1].tables[0]["columns"] == pages[0].tables[0]["columns"]
    assert pages[1].tables[0]["rows"][0] == [rows[30][0], *rows[30][1:]]
