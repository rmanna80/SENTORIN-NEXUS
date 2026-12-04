"""Phase 2/3: cross-image analysis, graph, timeline, contradictions, anomalies, findings lifecycle, orchestration."""
import pytest

from nexus_core import jobs
from tests import helpers as H
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"
LABELS = [((90, 80), "WAREHOUSE 14 DOCK B", 54), ((900, 760), "SN KX-4471-B", 20)]
REPORT = """INCIDENT REPORT (FICTIONAL)

Report No. IR-2231

On 2026-03-14 at 20:05 the night guard began the perimeter round at the east gate.

On 2026-03-14 at 21:12 the alarm panel recorded the rear door opening at the loading dock.

On 2026-03-14 at 21:40 the reporting officer arrived at 1200 Harbor Road and photographed the dock. Photograph dock_a.jpg was taken at 21:45.

The officer cleared the building the following morning.

On 2026-03-15 at 06:30 the day supervisor unlocked the office.

See Attachment C and photo IMG_9999.jpg for details. Serial No. KX-4471-B was noted on the crate.
"""
STATEMENT = """WITNESS STATEMENT (FICTIONAL)

On March 14, 2026 the alarm panel recorded the rear door opening at the loading dock at 21:55.

A blue van was parked beside the loading dock gate when I arrived. I counted three pallets stacked near the rear door.
"""
GUARD = """GUARD LOG (FICTIONAL)

On 2026-03-14 a white van was parked beside the loading dock gate. The guard counted five pallets stacked near the rear door.

Crate with Serial No. KX-4471-B was moved to bay 4 at 1200 Harbor Road.
"""
INVENTORY = (b"item_id,file_name,description,collected_time\n"
             b"1,dock_a.jpg,Overview of dock,21:45\n2,dock_b.jpg,Dock later,22:30\n3,office_c.jpg,Office interior,22:40\n"
             b"3,office_c.jpg,Office interior (corrected),23:10\n5,crate_d.jpg,Crate label,22:50\n6,missing_photo.jpg,Rear door close-up,22:55\n")
LEDGER = b"invoice_id,amount,vendor\n" + b"".join(f"{1000 + i},{100 + i}.00,Harbor Logistics LLC\n".encode() for i in range(12)) + b"1012,98000.00,Harbor Logistics LLC\n"


@pytest.fixture(scope="module")
def case(client, alice):
    c = new_case(client, alice, "INTEL-1", "Intelligence case")
    a = H.scene(30, texts=LABELS)
    files = [
        ("dock_a.jpg", H.jpeg(a, exif_dt="2026:03:14 23:05:00")),                                   # EXIF disagrees with report (21:45)
        ("dock_a_copy.jpg", H.jpeg(a.resize((1152, 774)), quality=70)),                              # near duplicate
        ("dock_b.jpg", H.jpeg(H.scene(30, texts=LABELS, extra_box=(520, 400, 720, 560)), exif_dt="2026:03:14 22:30:00")),  # same scene, changed
        ("office_c.jpg", H.jpeg(H.scene(31, texts=[((200, 300), "OFFICE 2", 40)]))),                  # unrelated scene
        ("crate_d.jpg", H.jpeg(H.scene(32, texts=[((300, 200), "SN KX-4471-B", 36)]))),               # different scene, same marking
        ("yard_e.jpg", H.jpeg(H.scene(33))),                                                         # unrelated, not in inventory
        ("report.txt", REPORT.encode()), ("statement.txt", STATEMENT.encode()), ("guard_log.txt", GUARD.encode()),
        ("evidence_inventory.csv", INVENTORY), ("ledger.csv", LEDGER),
    ]
    items = upload(client, alice, c["id"], files, acquired_by="Ofc. Test")
    c["items"] = {i["original_filename"]: i for i in items}
    drain()
    c["run"] = run_analysis(client, alice, c["id"])
    return c


def findings(client, h, case_id, **params):
    return client.get(f"{API}/findings", params={"case_id": case_id, "limit": 500, **params}, headers=h).json()["items"]


def test_run_reports_real_coverage_and_steps(case):
    r = case["run"]
    assert r["steps_completed"] == r["steps_total"] == 10 and all(s["status"] == "succeeded" for s in r["steps"])
    fin = r["result"]["steps"]["finalize"]
    assert len(fin["coverage"]["analyzed"]) == 11 and fin["coverage"]["failed"] == [] and fin["findings_requiring_review"] > 0
    assert r["result"]["steps"]["provenance"]["originals_verified"] == 11


def test_cross_image_relations_and_negative_controls(client, alice, case):
    rel = {(frozenset((r["a_number"], r["b_number"])), r["relation"]) for r in case["run"]["result"]["steps"]["cross_image"]["relations"]}
    n = {name: i["evidence_number"] for name, i in case["items"].items()}
    assert (frozenset((n["dock_a.jpg"], n["dock_a_copy.jpg"])), "near_duplicate") in rel
    assert any(pair == frozenset((n["dock_a.jpg"], n["dock_b.jpg"])) for pair, _ in rel)
    unrelated = {n["office_c.jpg"], n["yard_e.jpg"]}
    assert not any(pair & unrelated for pair, _ in rel), "unrelated scenes must not be linked"
    assert not any(n["crate_d.jpg"] in pair for pair, _ in rel), "same marking in a different scene is not a scene match"
    changed = next(r for r in case["run"]["result"]["steps"]["cross_image"]["relations"] if {r["a_number"], r["b_number"]} == {n["dock_a.jpg"], n["dock_b.jpg"]})
    assert any(400 <= reg["x"] <= 760 and 330 <= reg["y"] <= 600 for reg in changed["changed_regions"]), changed["changed_regions"]
    shared = [f for f in findings(client, alice, case["id"], category="cross_image") if "KX-4471-B" in f["title"]]
    assert shared and shared[0]["classification"] == "possible_connection" and all("bbox" in c["locator"] for c in shared[0]["citations"])
    cmp = client.post(f"{API}/evidence/compare", json={"a": case["items"]["dock_a.jpg"]["id"], "b": case["items"]["yard_e.jpg"]["id"]}, headers=alice).json()
    assert cmp["relation"] == "none" and cmp["changed_regions"] == []


def test_contradictions_show_both_passages_and_never_pick_a_side(client, alice, case):
    cons = client.get(f"{API}/contradictions", params={"case_id": case["id"]}, headers=alice).json()["items"]
    slots = {d["slot"] for c in cons for d in c["differing"]}
    assert {"time", "color", "count"} <= slots
    t = next(c for c in cons if c["kind"] == "time_conflict")
    assert {"21:12", "21:55"} == {t["differing"][0]["a"], t["differing"][0]["b"]}
    assert "21:12" in t["quote_a"] + t["quote_b"] and "21:55" in t["quote_a"] + t["quote_b"]
    assert "has not been determined" in t["explanation"] and "not decide" in t["note"]
    for c in cons:
        assert "deceptive" not in c["explanation"].lower() and "lying" not in c["explanation"].lower()
    f = next(f for f in findings(client, alice, case["id"], category="contradiction") if "time" in f["title"])
    assert f["classification"] == "contradicted_claim" and len(f["citations"]) == 2 and all(c["validated"] and c["quote"] for c in f["citations"])
    assert f["alternative_explanations"] and f["verification_procedure"] and f["review_status"] == "new"


def test_missing_evidence_and_inventory_anomalies(client, alice, case):
    an = client.get(f"{API}/anomalies", params={"case_id": case["id"], "limit": 500}, headers=alice).json()["items"]
    by = {}
    for a in an:
        by.setdefault(a["category"], []).append(a)
    assert any("IMG_9999.jpg" in a["description"] for a in by["missing_referenced_file"])
    assert any("Attachment C" in a["description"] for a in by["missing_attachment"])
    assert any("missing_photo.jpg" in a["description"] for a in by["inventory_item_not_uploaded"])
    assert any("'3'" in a["description"] for a in by["duplicate_record_conflict"])
    assert any("skip 4" in a["description"] for a in by["inventory_sequence_gap"])
    assert {case["items"]["yard_e.jpg"]["id"]} <= {e for a in by["uploaded_item_not_in_inventory"] for e in a["evidence_ids"]}
    out = [a for a in by["numeric_outlier"] if "98000" in a["description"]]
    assert len(by["numeric_outlier"]) == 1 and out and out[0]["data_quality_severity"] == "medium"
    for a in an:  # every anomaly is explained and never framed as wrongdoing
        assert a["reason"] and a["benign_explanations"] and a["verification_procedure"] and a["data_quality_severity"] in ("low", "medium", "high")
        assert not any(w in (a["description"] + a["reason"]).lower() for w in ("suspicious", "fraud", "guilty", "criminal"))


def test_timeline_events_conflicts_gaps_and_unplaced(client, alice, case):
    tl = client.get(f"{API}/timelines", params={"case_id": case["id"]}, headers=alice).json()
    ev = tl["events"]
    door = next(e for e in ev if e["kind"] == "reported_event" and "21:12" in e["original_value"])
    assert door["start_utc"].startswith("2026-03-14T21:12") and door["classification"] == "reported_statement" and "assumed UTC" in door["uncertainty"]
    assert door["locator"]["passage_id"] and door["original_value"]
    cap = next(e for e in ev if e["kind"] == "capture_time" and e["evidence_id"] == case["items"]["dock_a.jpg"]["id"])
    assert cap["classification"] == "extracted_metadata" and cap["original_value"] == "2026:03:14 23:05:00" and "camera clock" in cap["uncertainty"]
    conflict = next(c for c in tl["conflicts"] if c["type"] == "reported_vs_metadata_time")
    assert conflict["difference_minutes"] == 80 and "benign_explanations" in conflict
    assert tl["gaps"] and all("No documented event" in g["description"] for g in tl["gaps"])
    assert any(g["minutes"] > 400 for g in tl["gaps"])  # overnight interval between the last evening event and 06:30
    assert any("following morning" in u["expression"] for u in tl["unplaced"])
    assert not any(e["start_utc"] and "following morning" in e["original_value"] for e in ev)  # relative time is never resolved
    assert any("timeline_discrepancy" == f["category"] for f in findings(client, alice, case["id"]))
    # rebuilding in another zone changes normalized values, never the originals
    client.post(f"{API}/timelines", json={"case_id": case["id"], "timezone": "America/New_York"}, headers=alice)
    tl2 = client.get(f"{API}/timelines", params={"case_id": case["id"]}, headers=alice).json()
    door2 = next(e for e in tl2["events"] if e["kind"] == "reported_event" and "21:12" in e["original_value"])
    assert door2["start_utc"].startswith("2026-03-15T01:12") and door2["original_value"] == door["original_value"]
    assert client.post(f"{API}/timelines", json={"case_id": case["id"], "timezone": "Mars/Olympus"}, headers=alice).status_code == 400
    client.post(f"{API}/timelines", json={"case_id": case["id"]}, headers=alice)


def test_graph_structure_paths_and_edge_review_survive_rebuild(client, alice, case):
    g = client.get(f"{API}/graphs", params={"case_id": case["id"]}, headers=alice).json()
    types = {n["type"] for n in g["nodes"]}
    assert {"image", "document", "identifier", "location", "contradiction", "missing_reference", "reported_event"} <= types
    assert "object_label" not in types and "date" not in types  # weak nodes hidden unless requested
    rels = {e["relation"] for e in g["edges"]}
    assert {"mentioned_in", "references", "contradicts", "potentially_related_to", "requires_verification", "extracted_from", "occurred_before"} <= rels
    for e in g["edges"]:
        assert e["method"] and e["evidence_ids"] and e["explanation"] and e["verification_status"] and e["created_at"]
    assert all(e["hypothetical"] for e in g["edges"] if e["relation"] in ("potentially_related_to", "requires_verification"))
    by_label = {n["label"]: n for n in g["nodes"]}
    ident = next(n for n in g["nodes"] if n["type"] == "identifier" and n["label"] == "KX-4471-B")
    report = next(n for n in g["nodes"] if n["ref_id"] == case["items"]["report.txt"]["id"])
    guard = next(n for n in g["nodes"] if n["ref_id"] == case["items"]["guard_log.txt"]["id"])
    path = client.get(f"{API}/graphs/path", params={"case_id": case["id"], "source": report["id"], "target": guard["id"]}, headers=alice).json()["path"]
    assert path and path[0]["node_id"] == report["id"] and path[-1]["node_id"] == guard["id"]
    st = client.get(f"{API}/graphs/structure", params={"case_id": case["id"]}, headers=alice).json()
    assert st["connected_components"] and isinstance(st["missing_links"], list)
    node = client.get(f"{API}/graphs/nodes/{ident['id']}", headers=alice).json()
    assert len(node["neighbors"]) >= 2
    edge = next(e for e in g["edges"] if e["relation"] == "contradicts")
    assert client.patch(f"{API}/graphs/edges/{edge['id']}", json={"verification_status": "verified"}, headers=alice).status_code == 200
    client.post(f"{API}/graphs", json={"case_id": case["id"]}, headers=alice)
    g2 = client.get(f"{API}/graphs", params={"case_id": case["id"], "relations": "contradicts"}, headers=alice).json()
    assert any(e["verification_status"] == "verified" for e in g2["edges"])
    assert "not evidence" in g["note"] and by_label


def test_finding_review_workflow_and_history(client, alice, case):
    f = next(f for f in findings(client, alice, case["id"], category="missing_evidence") if "Attachment C" in f["title"])
    url = f"{API}/findings/{f['id']}"
    assert client.post(f"{url}/review", json={"status": "rejected"}, headers=alice).status_code == 400      # notes required
    assert client.post(f"{url}/review", json={"status": "superseded", "notes": "x"}, headers=alice).status_code == 400
    assert client.post(f"{url}/review", json={"status": "under_review"}, headers=alice).status_code == 200
    r = client.post(f"{url}/review", json={"status": "rejected", "notes": "Attachment C is the inventory; label missing from file name."}, headers=alice).json()
    assert r["review_status"] == "rejected" and r["revision"] == 3
    p = client.patch(url, json={"title": "Attachment C label missing from the inventory file name", "reason": "clarified after review"}, headers=alice).json()
    assert p["revision"] == 4 and p["revision_history"][-1]["changes"]["title"] == f["title"]
    full = client.get(url, headers=alice).json()
    assert [x["to_status"] for x in full["reviews"]] == ["under_review", "rejected"]
    v = next(x for x in findings(client, alice, case["id"], category="contradiction"))
    done = client.post(f"{API}/findings/{v['id']}/review", json={"status": "verified", "notes": "Both passages checked against originals."}, headers=alice).json()
    assert done["classification"] == "investigator_verified"


def test_rerun_is_idempotent_and_preserves_reviews(client, alice, case):
    before = {f["id"]: f for f in findings(client, alice, case["id"], include_superseded=True)}
    run_analysis(client, alice, case["id"])
    after = {f["id"]: f for f in findings(client, alice, case["id"], include_superseded=True)}
    assert set(before) == set(after), "re-analysis must not duplicate or drop findings"
    assert all(after[i]["review_status"] == before[i]["review_status"] and after[i]["revision"] == before[i]["revision"] for i in before)
    n_con = client.get(f"{API}/contradictions", params={"case_id": case["id"]}, headers=alice).json()["total"]
    n_an = client.get(f"{API}/anomalies", params={"case_id": case["id"]}, headers=alice).json()["total"]
    run_analysis(client, alice, case["id"])
    assert client.get(f"{API}/contradictions", params={"case_id": case["id"]}, headers=alice).json()["total"] == n_con
    assert client.get(f"{API}/anomalies", params={"case_id": case["id"]}, headers=alice).json()["total"] == n_an


def test_new_evidence_flags_then_supersedes_without_deleting(client, alice, case):
    target = next(f for f in findings(client, alice, case["id"], category="missing_evidence") if "IMG_9999.jpg" in f["title"])
    upload(client, alice, case["id"], [("IMG_9999.jpg", H.jpeg(H.scene(77, texts=[((100, 100), "REAR DOOR", 40)])))])
    drain()
    flagged = client.get(f"{API}/findings/{target['id']}", headers=alice).json()
    assert flagged["affected_by_evidence"] and flagged["review_status"] == "new"   # flagged, not silently changed
    run_analysis(client, alice, case["id"])
    gone = client.get(f"{API}/findings/{target['id']}", headers=alice).json()
    assert gone["review_status"] == "superseded" and "not reproduced" in gone["revision_history"][-1]["reason"]
    assert target["id"] not in {f["id"] for f in findings(client, alice, case["id"])}
    assert target["id"] in {f["id"] for f in findings(client, alice, case["id"], review_status="superseded")}


def test_pause_resume_cancel_and_single_active_run(client, alice):
    c = new_case(client, alice, "INTEL-CTL", "Control case")
    upload(client, alice, c["id"], [("n.txt", b"Gate log. On 2026-01-05 at 10:00 the gate opened.")])
    drain()
    start = client.post(f"{API}/analysis/comprehensive", json={"case_id": c["id"]}, headers={**alice, "Idempotency-Key": "k1"}).json()
    again = client.post(f"{API}/analysis/comprehensive", json={"case_id": c["id"]}, headers={**alice, "Idempotency-Key": "k1"}).json()
    other = client.post(f"{API}/analysis/comprehensive", json={"case_id": c["id"]}, headers=alice).json()
    assert start["job_id"] == again["job_id"] == other["job_id"] and start["steps_total"] == 10 and start["steps_completed"] == 0
    assert jobs.run_one() and jobs.run_one()  # two real steps
    p = client.post(f"{API}/analysis/comprehensive/{start['job_id']}/pause", headers=alice).json()
    assert p["status"] == "paused" and p["steps_completed"] == 2
    assert drain() == 0  # nothing runs while paused
    assert client.post(f"{API}/analysis/comprehensive/{start['job_id']}/pause", headers=alice).status_code == 409
    r = client.post(f"{API}/analysis/comprehensive/{start['job_id']}/resume", headers=alice).json()
    assert r["status"] == "running"
    assert jobs.run_one()
    x = client.post(f"{API}/analysis/comprehensive/{start['job_id']}/cancel", headers=alice).json()
    assert x["status"] == "canceled" and x["steps_completed"] == 3 and drain() == 0
    assert client.post(f"{API}/analysis/comprehensive/{start['job_id']}/cancel", headers=alice).status_code == 409
    fresh = client.post(f"{API}/analysis/comprehensive", json={"case_id": c["id"]}, headers=alice).json()   # repeatable
    assert fresh["job_id"] != start["job_id"]
    drain()
    assert client.get(f"{API}/analysis/comprehensive", params={"case_id": c["id"]}, headers=alice).json()["status"] == "succeeded"


def test_failed_step_fails_the_run_visibly(client, alice, monkeypatch):
    from agents import orchestrator

    c = new_case(client, alice, "INTEL-FAIL", "Failure case")
    upload(client, alice, c["id"], [("n.txt", b"A note.")])
    drain()

    def boom(*a, **k):
        raise ValueError("simulated engine failure")

    monkeypatch.setitem(orchestrator.STEP_FUNCS, "timeline", boom)
    client.post(f"{API}/analysis/comprehensive", json={"case_id": c["id"]}, headers=alice)
    drain()
    p = client.get(f"{API}/analysis/comprehensive", params={"case_id": c["id"]}, headers=alice).json()
    assert p["status"] == "failed" and "timeline" in p["error"] and p["steps_completed"] == 3
    by = {s["step"]: s["status"] for s in p["steps"]}
    assert by["timeline"] == "failed" and by["findings"] == "failed" and by["inventory"] == "succeeded"
