"""ARGUS interview records: what was asked, answered and noted comes in as a document and appears once on the
timeline; anything measured, a record made for another case, or a practice run is refused at the door."""
import copy
import hashlib
import json
from pathlib import Path

from engines.records import interview_record as ir
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"
FIXTURE = json.loads((Path(__file__).parents[1] / "fixtures" / "argus-interview-record.json").read_text())   # written by ARGUS 0.2.0


def sealed(rec: dict) -> dict:
    rec = copy.deepcopy(rec)
    rec["integrity"]["digest"] = hashlib.sha256(ir.canonical(rec)).hexdigest()
    return rec


def as_file(rec: dict, name: str = "ARGUS-live-2a960ead8165.interview-record.json") -> list[tuple[str, bytes]]:
    return [(name, json.dumps(rec, indent=1, sort_keys=True).encode())]


def test_a_record_written_by_argus_is_read_as_a_document_and_put_on_the_timeline_once(client, alice):
    assert ir.sealed_ok(FIXTURE) and ir.measurement_keys_in(FIXTURE) == []
    c = new_case(client, alice, "ARG-1", "Interview record case")
    ref = client.get(f"{API}/cases/{c['id']}/argus-reference", headers=alice).json()
    assert ref == {"schema": "nexus.case-reference", "case_id": c["id"], "case_number": "ARG-1", "instance": "Test Org", "issued_utc": ref["issued_utc"]}
    assert "title" not in ref and "Interview record case" not in json.dumps(ref), "the label carries nothing from the case"

    rec = sealed({**FIXTURE, "case_reference": ref})
    item, = upload(client, alice, c["id"], as_file(rec), acquired_by="Det. Alice", acquisition_method="ARGUS interview record export (no measurements)")
    assert item["accepted"] and item["kind"] == "data" and item["detected_type"] == "json"
    drain()
    ev = client.get(f"{API}/evidence/{item['id']}", headers=alice).json()
    assert ev["status"] == "completed" and ev["status_detail"] == "", ev["status_detail"]
    assert ev["document"]["doc_type"] == "interview_record" and ev["document"]["title"].startswith("ARGUS interview record - session 2a960ead")
    md = next(m["data"] for m in ev["metadata"] if m["source"] == "argus_interview_record")
    assert md["sealed"] is True and md["session"]["pseudonym"] == "P-INT01" and md["case_reference"]["case_number"] == "ARG-1"
    assert len(md["prompts"]) == 15 and md["prompts"][3] == {**md["prompts"][3], "name": "Yes or no", "prompt": "Did you travel here by car today?", "answer": "Yes"}
    assert md["notes"] == [{"t_s": 50.39, "prompt_name": "Question 1", "text": "Participant paused before answering; door opened in the corridor."}]
    assert md["consent"]["agreed"] is True and md["consent"]["raw_recording"] is False and md["consent"]["record_for_case_agreed"] is True
    assert ir.measurement_keys_in(md) == [], "nothing measured is stored, because nothing measured arrived"
    obs = next(o for o in ev["observations"] if o["kind"] == "interview_record")
    assert "holds no pulse, face or voice measurement" in obs["text"] and obs["classification"] == "extracted_metadata"

    pages = client.get(f"{API}/evidence/{item['id']}/pages", headers=alice).json()
    text = json.dumps(pages)
    assert "Did you travel here by car today? Answer given: Yes." in text and "door opened in the corridor" in text
    assert '"schema"' not in text, "shown as readable text, not as raw JSON"

    run_analysis(client, alice, c["id"])
    tl = client.get(f"{API}/timelines", params={"case_id": c["id"]}, headers=alice).json()
    sessions = [e for e in tl["events"] if e["kind"] == "interview_session"]
    assert len(sessions) == 1
    e = sessions[0]
    assert e["start_utc"].startswith("2026-12-24T10:33:19") and e["end_utc"].startswith("2026-12-24T10:35:52") and e["precision"] == "second"
    assert "interview session (Structured interview, 15 prompts, participant reference P-INT01)" in e["title"] and "clock may be wrong" in e["uncertainty"]
    assert not [x for x in tl["events"] if x["kind"] != "interview_session" and x["start_utc"] and x["start_utc"].startswith("2026-12-24T00:")], \
        "offsets inside the session are not mistaken for times of day"
    fs = client.get(f"{API}/findings", params={"case_id": c["id"], "limit": 200}, headers=alice).json()["items"]
    assert not [f for f in fs if "pulse" in f["description"].lower() or "truth" in f["description"].lower()]


def test_measurements_are_refused_whoever_sends_them(client, alice):
    c = new_case(client, alice, "ARG-2", "Refusals")
    before = client.get(f"{API}/evidence", params={"case_id": c["id"]}, headers=alice).json()
    for where, value in (("top", {"signal_summary": {"status": "ok"}}), ("prompt", {"measurements": {"pulse_rate": {"value": 84.2, "change": 6.1}}}),
                         ("prompt", {"latency_s": 4.1}), ("note", {"speech": {"pause_count": 3}})):
        rec = copy.deepcopy(FIXTURE)
        target = rec if where == "top" else rec["prompts"][3] if where == "prompt" else rec["notes"][0]
        target.update(value)
        item, = upload(client, alice, c["id"], as_file(sealed(rec)))
        assert item["accepted"] is False and item["status"] == "rejected" and "measurement data" in item["status_detail"], item
        assert "never pulse, face or voice measurements" in item["status_detail"]
    after = client.get(f"{API}/evidence", params={"case_id": c["id"]}, headers=alice).json()
    assert after == before, "a refused record is not stored, numbered or queued"
    # an ordinary JSON export that happens to use such words is not an ARGUS record and is untouched by this rule
    other, = upload(client, alice, c["id"], [("export.json", json.dumps({"measurements": [1, 2, 3], "value": 4}).encode())])
    assert other["accepted"] is True


def test_a_record_cannot_land_in_another_case_and_a_practice_run_is_not_an_interview(client, alice):
    a, b = new_case(client, alice, "ARG-3", "Case A"), new_case(client, alice, "ARG-4", "Case B")
    ref_a = client.get(f"{API}/cases/{a['id']}/argus-reference", headers=alice).json()
    rec = sealed({**FIXTURE, "case_reference": ref_a})
    wrong, = upload(client, alice, b["id"], as_file(rec))
    assert wrong["accepted"] is False and "made for a different case (reference ARG-3)" in wrong["status_detail"]
    assert "Case A" not in wrong["status_detail"], "the refusal names the reference, not the other case's content"
    right, = upload(client, alice, a["id"], as_file(rec))
    assert right["accepted"] is True

    practice = sealed({**FIXTURE, "session": {**FIXTURE["session"], "source": "simulated"}})
    no, = upload(client, alice, b["id"], as_file(practice, "practice.json"))
    assert no["accepted"] is False and "practice session" in no["status_detail"]
    future = sealed({**FIXTURE, "schema_version": 2})
    v2, = upload(client, alice, b["id"], as_file(future, "v2.json"))
    assert v2["accepted"] is False and "not supported" in v2["status_detail"]
    broken, = upload(client, alice, b["id"], as_file({"schema": "argus.interview-record", "schema_version": 1, "prompts": "x"}, "broken.json"))
    assert broken["accepted"] is False and "not laid out as one" in broken["status_detail"]


def test_a_changed_or_unlabelled_record_is_kept_and_flagged_for_a_person(client, alice):
    c = new_case(client, alice, "ARG-5", "Review flags")
    changed = copy.deepcopy(FIXTURE)
    changed["notes"][0]["text"] = "Participant answered at once."                     # edited after ARGUS sealed it
    item, = upload(client, alice, c["id"], as_file(changed))
    assert item["accepted"] is True
    drain()
    ev = client.get(f"{API}/evidence/{item['id']}", headers=alice).json()
    assert ev["status"] == "requires_review"
    assert "does not match its own digest" in ev["status_detail"] and "names no case" in ev["status_detail"]
    quiet = copy.deepcopy(FIXTURE)
    quiet["consent"]["record_for_case_agreed"] = False                                 # hand-made: ARGUS itself will not write such a record
    item2, = upload(client, alice, c["id"], as_file(sealed(quiet), "no-yes.json"))
    drain()
    assert "agreed to it being filed with a case" in client.get(f"{API}/evidence/{item2['id']}", headers=alice).json()["status_detail"]
    imported = sealed({**FIXTURE, "session": {**FIXTURE["session"], "source": "imported"}})
    item3, = upload(client, alice, c["id"], as_file(imported, "from-import.json"))
    drain()
    assert "imported into ARGUS" in client.get(f"{API}/evidence/{item3['id']}", headers=alice).json()["status_detail"]
    assert next(m["data"] for m in ev["metadata"] if m["source"] == "argus_interview_record")["sealed"] is False


def test_only_people_who_may_add_evidence_get_a_case_reference(client, alice, bob):
    c = new_case(client, alice, "ARG-6", "Reference access")
    assert client.get(f"{API}/cases/{c['id']}/argus-reference", headers=bob).status_code == 404       # not a member: the case does not exist for them
    assert client.get(f"{API}/cases/{c['id']}/argus-reference").status_code == 401
