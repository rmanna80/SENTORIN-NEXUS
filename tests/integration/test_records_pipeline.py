"""Ledgers, call logs and e-mail go through the real pipeline: record patterns become cited findings, rows and
messages become readable timeline entries, quoted replies are not treated as independent statements."""
from datasets.synthetic import small_records as sr
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"


def test_records_emails_and_identifiers_end_to_end(client, alice):
    rows, calls = sr.ledger_rows(), sr.call_rows()
    c = new_case(client, alice, "REC-1", "Records case")
    upload(client, alice, c["id"], list(sr.files().items()))
    drain()
    run_analysis(client, alice, c["id"])
    q = {"case_id": c["id"]}

    fs = client.get(f"{API}/findings", params={**q, "limit": 200}, headers=alice).json()["items"]
    rec = [f for f in fs if f["category"] == "record_pattern"]
    text = " | ".join(f["description"] for f in rec)
    assert "6 of 6 amounts for 'Elm Services'" in text and "A limit of 5,000 is stated in the case documents" in text
    assert "'INV-5001' appears on 2 rows for 'Birch Co'" in text
    assert "recorded for 2 different parties: Alder Ltd, Fir Trading" in text                  # one account, two names
    assert "'555-0002' is recorded for 2 different parties: Elm Services, Sam Roe" in text      # vendor line = a desk phone
    assert "'Sam Roe' created the record for 'Elm Services' and is also recorded as approver on 6 of 6" in text
    assert "calls between 555-0002 and 555-0777" in text and "before an entry for 'Elm Services'" in text
    assert "states a total of 4,124.00 for INV-9002" in text and "records 4,924.00" in text    # invoice vs ledger amount
    assert "is dated 2026-03-20, after the entry for INV-9002" in text                           # invoice dated after payment
    # every record finding survived verification with citations that quote the rows they rest on, and offers ordinary explanations
    for f in rec:
        assert f["citations"] and all(ci["quote"] for ci in f["citations"]) and f["alternative_explanations"] and f["review_status"] == "new"
    assert any(ci["quote"].startswith("row ") and "Elm Services" in ci["quote"] for f in rec for ci in f["citations"])

    # the reply quotes the first message: that is neither a second source nor a conflict
    assert not [f for f in fs if f["category"] in ("source_dependency", "contradiction")]

    tl = client.get(f"{API}/timelines", params=q, headers=alice).json()
    kinds = {}
    for e in tl["events"]:
        kinds.setdefault(e["kind"], []).append(e)
    assert len(kinds["message_sent"]) == 2 and kinds["message_sent"][0]["title"] == "E-mail from Kim Yu to Ann Lee: Elm contract"
    assert kinds["message_sent"][0]["start_utc"].startswith("2026-02-10T14:15")               # 09:15 -0500
    assert len(kinds["record_entry"]) == len(rows) + len(calls) + 2                           # ledger + calls + two dated vendor rows
    assert any(e["title"].startswith("Payment P9000: Elm Services, 4900.00 (approved by Sam Roe)") for e in kinds["record_entry"])
    assert any(e["title"] == "Call 555-0002 to 555-0777, 180 s" for e in kinds["record_entry"])
    assert not tl["gaps"]                                                                       # table rows do not create "unaccounted intervals"
    only = client.get(f"{API}/timelines", params={**q, "kinds": "message_sent"}, headers=alice).json()["events"]
    assert len(only) == 2

    idx = client.get(f"{API}/entities", params=q, headers=alice).json()
    assert idx["person_names_enabled"] is True                                                 # on unless the deployment switches it off
    people_listed = {i["label"] for i in idx["items"] if i["kind"] == "person"}
    assert {"Kim Yu", "Ann Lee"} <= people_listed, people_listed                               # named in the e-mail headers
    assert all(set(i) == {"kind", "key", "label", "mentions", "evidence_count", "evidence"} for i in idx["items"])   # an index: no score, no rank
    phone = next(i for i in idx["items"] if i["kind"] == "phone" and i["key"] == "5550002")
    assert phone["evidence_count"] == 3
    d = client.get(f"{API}/entities/detail", params={**q, "kind": "phone", "key": "5550002"}, headers=alice).json()
    assert d["mentions"] == phone["mentions"] and d["citations"][0]["quote"] and any(w["key"] == "5550777" for w in d["mentioned_with"])
    assert client.get(f"{API}/entities/detail", params={**q, "kind": "phone", "key": "nope"}, headers=alice).status_code == 404

    recs = {r["filename"]: r for r in client.get(f"{API}/records", params=q, headers=alice).json()["tables"]}
    assert recs["ledger.csv"]["kind"] == "payments" and recs["ledger.csv"]["roles"]["amount"] == "amount"
    assert recs["ledger.csv"]["by_party"][0]["entries"] and recs["calls.csv"]["kind"] == "calls" and recs["calls.csv"]["by_pair"][0]["count"] >= 6


def test_other_cases_cannot_read_the_index_or_records(client, alice, bob):
    c = new_case(client, alice, "REC-2", "Private records case")
    for path in ("entities", "records"):
        assert client.get(f"{API}/{path}", params={"case_id": c["id"]}, headers=bob).status_code == 404


def test_many_similar_anomalies_are_reported_once(client, alice):
    """A long-tailed amount column and a batch uploaded without acquisition details each produce one finding, not
    one per row or per file (946 findings on the real-data test case before this rule)."""
    rows = [[f"2026-01-{1 + i % 27:02d}", f"Vendor {i % 30}", f"{50 + (i * 7) % 400}.00", str(900000 + i * 37)] for i in range(300)]
    for k, big in enumerate([25000, 31000, 48000, 52000, 77000, 91000, 120000]):
        rows[k * 40][2] = f"{big}.00"
    c = new_case(client, alice, "REC-9", "Long tail")
    files = [("spend.csv", sr.to_csv(["date", "vendor", "amount", "registration number"], rows))] + [(f"note_{i}.txt", f"Routine note number {i} about nothing in particular.".encode()) for i in range(6)]
    upload(client, alice, c["id"], files)
    drain()
    run_analysis(client, alice, c["id"])
    fs = client.get(f"{API}/findings", params={"case_id": c["id"], "limit": 200}, headers=alice).json()["items"]
    outliers = [f for f in fs if "lie far from the typical value" in f["description"] or "is unusual relative to the column" in f["description"]]
    assert len(outliers) == 1 and "7 of 300 values in column 'amount'" in outliers[0]["description"] and "120000 (row 241)" in outliers[0]["description"]
    assert len(outliers[0]["citations"]) == 5 and all(ci["quote"].startswith("row ") for ci in outliers[0]["citations"])
    assert not [f for f in fs if "registration number" in f["description"]]          # a number that is not a quantity is not tested
    acq = [f for f in fs if "acquisition details" in f["description"]]
    assert len(acq) == 1 and acq[0]["description"].startswith("7 of 7 items have no acquisition details")


def test_names_can_be_indexed_for_evidence_processed_before_the_index_was_on(client, alice):
    from sqlalchemy import delete, select

    from nexus_core.db import session_factory
    from nexus_core.models import AuditEvent, ExtractedEntity
    from scripts import index_names
    from security.audit import verify_audit_chain

    c = new_case(client, alice, "REC-NAMES", "Names added afterwards")
    upload(client, alice, c["id"], list(sr.files().items()))
    drain()
    q = {"case_id": c["id"]}

    def listed():
        return {i["label"]: i["mentions"] for i in client.get(f"{API}/entities", params=q, headers=alice).json()["items"] if i["kind"] == "person"}

    before = listed()
    assert {"Kim Yu", "Ann Lee"} <= set(before)
    with session_factory()() as db:                      # the state of a case processed while names were off
        db.execute(delete(ExtractedEntity).where(ExtractedEntity.case_id == c["id"], ExtractedEntity.type == "person"))
        db.commit()
    assert not listed()

    assert index_names.run(c["id"], dry_run=True)[c["id"]] > 0 and not listed()      # a dry run changes nothing
    added = index_names.run(c["id"])
    assert added[c["id"]] > 0 and listed() == before                                 # the same names, the same passages
    assert index_names.run(c["id"]) == {}                                            # running it again adds nothing
    with session_factory()() as db:
        assert verify_audit_chain(db)["ok"]
        ev = db.execute(select(AuditEvent).where(AuditEvent.case_id == c["id"], AuditEvent.action == "entities.index_names")).scalars().all()
        assert len(ev) == 1 and ev[0].detail["mentions_added"] == added[c["id"]]         # recorded once; the dry run and the repeat left no entry
