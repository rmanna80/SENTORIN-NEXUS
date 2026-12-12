"""Case-level isolation: a user who is not a member of a case can reach nothing in it,
through any endpoint, and the assistant/search never surface another case's content."""
import pytest

from tests import helpers as H
from tests.conftest import drain, login, new_case, run_analysis, upload

API = "/api/v1"
SECRET = "The orchid shipment was hidden under pallet ZQ-7781 at Pier 19 on 2026-02-02 at 03:15."


@pytest.fixture(scope="module")
def world(client, users, alice, bob):
    a = new_case(client, alice, "ISO-A", "Alice private case")
    b = new_case(client, bob, "ISO-B", "Bob case")
    ev_a = upload(client, alice, a["id"], [("secret.txt", SECRET.encode()), ("a.jpg", H.jpeg(H.scene(11, texts=[((100, 100), "ORCHID ZQ-7781", 40)])))])
    upload(client, bob, b["id"], [("note.txt", b"Routine patrol log. Nothing unusual at the marina on 2026-02-03 at 10:00.")])
    drain()
    hyp = client.post(f"{API}/hypotheses", json={"case_id": a["id"], "statement": "The orchid shipment was at Pier 19."}, headers=alice).json()
    run_analysis(client, alice, a["id"])
    run_analysis(client, bob, b["id"])
    rep = client.post(f"{API}/reports", json={"case_id": a["id"], "type": "case_summary"}, headers=alice).json()
    finding = client.get(f"{API}/findings", params={"case_id": a["id"]}, headers=alice).json()["items"]
    job = client.get(f"{API}/analysis/comprehensive", params={"case_id": a["id"]}, headers=alice).json()
    graph = client.get(f"{API}/graphs", params={"case_id": a["id"]}, headers=alice).json()
    return {"a": a, "b": b, "ev": ev_a, "hyp": hyp, "report": rep, "findings": finding, "job": job, "graph": graph}


def test_non_member_gets_404_everywhere(client, world, bob, users):
    a, ev = world["a"]["id"], world["ev"][0]["id"]
    gets = [f"/cases/{a}", f"/evidence?case_id={a}", f"/evidence/{ev}", f"/evidence/{ev}/file", f"/evidence/{ev}/view", f"/evidence/{ev}/pages",
            f"/evidence/{world['ev'][1]['id']}/full", f"/evidence/{ev}/transcript", f"/findings?case_id={a}", f"/observations?case_id={a}",
            f"/anomalies?case_id={a}", f"/contradictions?case_id={a}", f"/hypotheses?case_id={a}", f"/timelines?case_id={a}", f"/graphs?case_id={a}",
            f"/graphs/structure?case_id={a}", f"/analysis/jobs?case_id={a}", f"/analysis/comprehensive?case_id={a}", f"/analysis/jobs/{world['job']['job_id']}",
            f"/reports?case_id={a}", f"/reports/{world['report']['id']}", f"/reports/{world['report']['id']}/export?format=json",
            f"/chain-of-custody?evidence_id={ev}", f"/chain-of-custody?case_id={a}", f"/chat?case_id={a}", f"/geo?case_id={a}",
            f"/cases/{a}/notes", f"/entities?case_id={a}", f"/records?case_id={a}", f"/actions?case_id={a}", f"/briefing?case_id={a}",
            f"/disclosure/estimate?case_id={a}", f"/disclosure/package?case_id={a}", f"/search?q=orchid&case_id={a}", f"/graphs/nodes/{world['graph']['nodes'][0]['id']}"]
    if world["findings"]:
        gets.append(f"/findings/{world['findings'][0]['id']}")
    outsiders = {"bob (same org, not a member)": bob, "mallory (other org)": login(client, "mallory@other.local"),
                 "admin (same org, not a member)": login(client, "admin@test.local")}
    for who, h in outsiders.items():
        for path in gets:
            r = client.get(API + path, headers=h)
            assert r.status_code in (403, 404), f"{who} GET {path} -> {r.status_code}"
            assert "orchid" not in r.text.lower() and "ZQ-7781" not in r.text, f"{who} GET {path} leaked content"
        posts = [("/evidence/verify", {"evidence_id": ev}), ("/chat", {"case_id": a, "question": "Where was the orchid shipment?"}),
                 ("/analysis/comprehensive", {"case_id": a}), ("/hypotheses", {"case_id": a, "statement": "anything at all"}),
                 ("/reports", {"case_id": a, "type": "case_summary"}), ("/actions", {"case_id": a, "title": "Cross-case task"}), ("/timelines", {"case_id": a}),
                 (f"/evidence/{ev}/reprocess", {}), (f"/cases/{a}/notes", {"text": "x"}), (f"/hypotheses/{world['hyp']['id']}/analyze", {}),
                 ("/evidence/compare", {"a": world["ev"][1]["id"], "b": world["ev"][1]["id"]})]
        for path, body in posts:
            r = client.post(API + path, json=body, headers=h)
            assert r.status_code in (403, 404), f"{who} POST {path} -> {r.status_code}"
        up = client.post(f"{API}/evidence/upload", data={"case_id": a}, files=[("files", ("x.txt", b"hello", "text/plain"))], headers=h)
        assert up.status_code in (403, 404)


def test_search_and_assistant_never_cross_cases(client, world, bob, alice):
    r = client.get(f"{API}/search", params={"q": "orchid shipment pallet ZQ-7781 Pier 19"}, headers=bob).json()
    assert r["passages"] == [] and r["evidence"] == [] and r["findings"] == [] and r["cases"] == []
    ans = client.post(f"{API}/chat", json={"case_id": world["b"]["id"], "question": "Where was the orchid shipment hidden and under which pallet?"}, headers=bob).json()
    assert ans["insufficient"] and "ZQ-7781" not in str(ans) and "Pier 19" not in str(ans)
    mine = client.get(f"{API}/search", params={"q": "orchid shipment pallet"}, headers=alice).json()
    # Alice sees hits only from cases she belongs to (never Bob's ISO-B), each labelled with its case
    assert any(p["case_number"] == "ISO-A" for p in mine["passages"]) and all(p["case_number"] != "ISO-B" for p in mine["passages"])
    listing = client.get(f"{API}/cases", headers=bob).json()
    assert "ISO-A" not in {c["case_number"] for c in listing["items"]}
    cc = client.get(f"{API}/command-center", headers=bob).json()
    assert "ISO-A" not in str(cc) and "secret.txt" not in str(cc)


def test_cross_case_citation_is_rejected_by_verification(client, world, bob):
    # Bob tries to author a finding in HIS case that cites evidence from Alice's case.
    r = client.post(f"{API}/findings", json={"case_id": world["b"]["id"], "title": "Linking finding", "description": "cites foreign evidence",
                                             "citations": [{"evidence_id": world["ev"][0]["id"], "quote": "orchid"}]}, headers=bob)
    assert r.status_code == 422 and "orchid shipment" not in r.text
    assert client.post(f"{API}/evidence/compare", json={"a": world["ev"][1]["id"], "b": world["ev"][1]["id"]}, headers=bob).status_code == 404


def test_membership_grants_scoped_access_and_levels(client, world, alice, bob, users):
    a = world["a"]["id"]
    assert client.post(f"{API}/cases/{a}/members", json={"user_id": users["bob"], "access": "viewer"}, headers=bob).status_code == 404
    assert client.post(f"{API}/cases/{a}/members", json={"user_id": users["mallory"], "access": "viewer"}, headers=alice).status_code == 404  # other org
    assert client.post(f"{API}/cases/{a}/members", json={"user_id": users["bob"], "access": "viewer"}, headers=alice).status_code == 201
    try:
        assert client.get(f"{API}/cases/{a}", headers=bob).status_code == 200
        assert client.get(f"{API}/evidence/{world['ev'][0]['id']}", headers=bob).status_code == 200
        # viewer-level case access: an investigator role still cannot write, download or run analysis in this case
        assert client.get(f"{API}/evidence/{world['ev'][0]['id']}/file", headers=bob).status_code == 403
        assert client.post(f"{API}/analysis/comprehensive", json={"case_id": a}, headers=bob).status_code == 403
        assert client.post(f"{API}/evidence/upload", data={"case_id": a}, files=[("files", ("x.txt", b"hello", "text/plain"))], headers=bob).status_code == 403
        assert client.post(f"{API}/cases/{a}/members", json={"user_id": users["sam"], "access": "viewer"}, headers=bob).status_code == 403
    finally:
        assert client.delete(f"{API}/cases/{a}/members/{users['bob']}", headers=alice).status_code == 200
    assert client.get(f"{API}/cases/{a}", headers=bob).status_code == 404
    assert client.delete(f"{API}/cases/{a}/members/{users['alice']}", headers=alice).status_code == 400  # last lead cannot leave


def test_role_matrix(client, world, alice, users):
    a = world["a"]["id"]
    for name, access in (("vera", "investigator"), ("ana", "investigator"), ("audra", "investigator")):
        client.post(f"{API}/cases/{a}/members", json={"user_id": users[name], "access": access}, headers=alice)
    vera, ana, audra = (login(client, f"{n}@test.local") for n in ("vera", "ana", "audra"))
    ev = world["ev"][0]["id"]
    assert client.get(f"{API}/evidence/{ev}", headers=vera).status_code == 200
    assert client.get(f"{API}/evidence/{ev}/file", headers=vera).status_code == 403       # viewer role cannot download originals
    assert client.post(f"{API}/analysis/comprehensive", json={"case_id": a}, headers=vera).status_code == 403
    assert client.post(f"{API}/cases", json={"case_number": "X-V", "title": "x"}, headers=vera).status_code == 403
    assert client.get(f"{API}/evidence/{ev}/file", headers=ana).status_code == 403        # analyst: no download
    assert client.post(f"{API}/hypotheses", json={"case_id": a, "statement": "Analyst theory about the pier."}, headers=ana).status_code == 201
    if world["findings"]:
        f = world["findings"][0]["id"]
        assert client.post(f"{API}/findings/{f}/review", json={"status": "verified", "notes": "x"}, headers=ana).status_code == 403
    assert client.get(f"{API}/evidence/{ev}", headers=audra).status_code == 403           # auditor: logs only, no evidence
    assert client.get(f"{API}/audit", headers=audra).status_code == 200
    assert client.get(f"{API}/audit", headers=vera).status_code == 403
    assert client.get(f"{API}/models", headers=alice).status_code == 403
    assert client.get(f"{API}/security-events", headers=alice).status_code == 403
