"""Case quality metrics are computed from real records: review outcomes, citations, coverage, source dependency."""
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"
SHARED = ("The night supervisor saw the dock floodlights flicker repeatedly before the shift handover. "
          "Nobody else was in the yard during the walk along the perimeter fence.")
DOCS = [("statement.txt", f"WITNESS STATEMENT (FICTIONAL)\n\n{SHARED}\n\nA blue van was parked beside the loading dock gate.\n"),
        ("report.txt", f"SUPPLEMENTAL REPORT (FICTIONAL)\n\n{SHARED}\n"),
        ("memo.txt", "MEMO (FICTIONAL)\n\nAs recorded in statement.txt, the lighting had been unreliable.\n"),
        ("guard.txt", "GUARD LOG (FICTIONAL)\n\nOn 2026-03-14 a white van was parked beside the loading dock gate.\n")]


def test_metrics_reflect_reviews_coverage_citations_and_source_dependency(client, alice, bob):
    c = new_case(client, alice, "QM-1", "Quality metrics case")
    upload(client, alice, c["id"], [(n, t.encode()) for n, t in DOCS])
    drain()
    run_analysis(client, alice, c["id"])
    q = {"case_id": c["id"]}
    m = client.get(f"{API}/metrics", params=q, headers=alice).json()

    assert m["evidence_review_coverage"]["value"] == 1.0 and m["evidence_review_coverage"]["items"] == 4
    assert m["citation_accuracy"]["value"] == 1.0 and m["citation_accuracy"]["citations"] > 0
    assert m["unsupported_claim_rate"]["value"] == 0.0
    # nothing reviewed yet: reported as unmeasured, never as a number
    assert m["investigator_acceptance_rate"]["value"] is None and m["investigator_acceptance_rate"]["reviewed"] == 0
    assert m["time_to_verified_finding"]["median_seconds_from_finding_to_verification"] is None
    assert m["false_association_rate_reviewed"]["value"] is None
    # statement + report (shared sentences) + memo (says it relies on the statement) are one source; the guard log is independent
    si = m["source_independence"]
    assert si["dependency_groups"] == 1 and si["items_in_groups"] == 3 and "identical sentence" in si["groups"][0]["basis"]
    assert "connection_recall" in m["requires_ground_truth"]["metrics"] and "convictions" in m["not_measured_by_design"]

    fs = client.get(f"{API}/findings", params=q, headers=alice).json()["items"]
    dep = [f for f in fs if f["category"] == "source_dependency"]
    assert len(dep) == 1 and len({ci["evidence_id"] for ci in dep[0]["citations"]}) == 3 and dep[0]["review_status"] == "new"
    assert "not corroboration" in dep[0]["description"] and dep[0]["alternative_explanations"]
    assert len(fs) >= 2
    assert client.post(f"{API}/findings/{fs[0]['id']}/review", json={"status": "verified", "notes": "checked both passages"}, headers=alice).status_code == 200
    assert client.post(f"{API}/findings/{fs[1]['id']}/review", json={"status": "rejected", "notes": "different events"}, headers=alice).status_code == 200
    m = client.get(f"{API}/metrics", params=q, headers=alice).json()
    acc = m["investigator_acceptance_rate"]
    assert acc["value"] == 0.5 and acc["accepted"] == 1 and acc["reviewed"] == 2 and acc["by_outcome"]["rejected"] == 1
    t = m["time_to_verified_finding"]
    assert t["verified_findings"] == 1 and t["median_seconds_from_finding_to_verification"] >= 0

    # case isolation applies to metrics like everything else
    assert client.get(f"{API}/metrics", params=q, headers=bob).status_code == 404
