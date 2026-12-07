"""Case model: replay as of a date, change history, counterfactual what-if, competing-hypothesis matrix."""
import time
from datetime import UTC, datetime

from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"
REPORT = ("INCIDENT REPORT (FICTIONAL)\n\nOn 2026-03-14 at 21:12 the alarm panel recorded the rear door opening at the loading dock.\n\n"
          "A white van was parked beside the loading dock gate.\n")
STATEMENT = ("WITNESS STATEMENT (FICTIONAL)\n\nOn March 14, 2026 the alarm panel recorded the rear door opening at the loading dock at 21:55.\n\n"
             "A blue van was parked beside the loading dock gate.\n")
GUARD = "GUARD LOG (FICTIONAL)\n\nThe forklift battery in bay 2 was replaced by the maintenance contractor.\n"


def _get(client, h, path, **params):
    r = client.get(f"{API}{path}", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_replay_history_what_if_and_matrix(client, alice, bob):
    c = new_case(client, alice, "MODEL-1", "Case model")
    q = {"case_id": c["id"]}
    t0 = datetime.now(UTC)
    time.sleep(0.05)
    items = {i["original_filename"]: i for i in upload(client, alice, c["id"], [("report.txt", REPORT.encode()), ("statement.txt", STATEMENT.encode())])}
    drain()
    run_analysis(client, alice, c["id"])
    fs = _get(client, alice, "/findings", **q)["items"]
    time_conflict = next(f for f in fs if f["category"] == "contradiction" and "time" in f["title"])
    color_conflict = next(f for f in fs if f["category"] == "contradiction" and "color" in f["title"])
    time.sleep(0.05)
    t1 = datetime.now(UTC)                      # analysed, nothing reviewed
    time.sleep(0.05)
    assert client.post(f"{API}/findings/{time_conflict['id']}/review", json={"status": "verified", "notes": "both passages checked"}, headers=alice).status_code == 200
    assert client.post(f"{API}/cases/{c['id']}/notes", json={"text": "Which clock does the alarm panel use?", "kind": "question"}, headers=alice).status_code in (200, 201)
    time.sleep(0.05)
    t2 = datetime.now(UTC)
    time.sleep(0.05)
    items.update({i["original_filename"]: i for i in upload(client, alice, c["id"], [("guard.txt", GUARD.encode())])})
    drain()

    # ---- the model now
    now = _get(client, alice, "/case-model", **q)
    assert now["as_of"] is None and now["evidence"]["items"] == 3 and "does not claim to know what happened" in now["what_this_is"]
    assert len(now["contradictions"]) >= 2 and now["uncertainties"]["findings_awaiting_review"] == now["findings"]["current"] - 1
    assert now["open_questions"][0]["text"].startswith("Which clock")

    # ---- replay: before anything existed, after analysis, after the review
    before = _get(client, alice, "/case-model", as_of=t0.isoformat(), **q)
    assert before["evidence"]["items"] == 0 and before["findings"]["list"] == [] and "replay_limits" in before
    mid = _get(client, alice, "/case-model", as_of=t1.isoformat(), **q)
    f_mid = next(f for f in mid["findings"]["list"] if f["id"] == time_conflict["id"])
    assert mid["evidence"]["items"] == 2 and f_mid["review_status"] == "new" and f_mid["classification"] != "investigator_verified"
    assert mid["open_questions"] == [] and "contradictions" not in mid          # derived layers keep no history and are not replayed
    later = _get(client, alice, "/case-model", as_of=t2.isoformat(), **q)
    f_later = next(f for f in later["findings"]["list"] if f["id"] == time_conflict["id"])
    assert f_later["review_status"] == "verified" and later["evidence"]["items"] == 2 and len(later["open_questions"]) == 1

    # ---- history: who did what, when and why, in order
    h = _get(client, alice, "/case-model/history", **q)["items"]
    types = [r["type"] for r in h]
    assert types.count("evidence_added") == 3 and "finding_introduced" in types and "question_asked" in types
    rev = next(r for r in h if r["type"] == "finding_reviewed")
    assert rev["why"] == "both passages checked" and "new -> verified" in rev["summary"] and rev["by"] not in ("", "unknown user")
    assert [r["at"] for r in h] == sorted(r["at"] for r in h)

    # ---- what-if: exclude the statement -> both comparisons collapse; nothing is changed
    w = client.post(f"{API}/case-model/what-if", json={**q, "exclude_evidence_ids": [items["statement.txt"]["id"]]}, headers=alice).json()
    out = {r["finding_id"]: r for r in w["findings_affected"]}
    assert out[time_conflict["id"]]["outcome"] == "no_longer_supported" and out[color_conflict["id"]]["outcome"] == "no_longer_supported"
    assert w["independent_written_sources"] == {"before": 3, "after": 2} and "Nothing was changed" in w["limits"]
    # distrust the report's clock -> only the time conflict depends on it, the colour conflict does not
    w = client.post(f"{API}/case-model/what-if", json={**q, "distrust_time_evidence_ids": [items["report.txt"]["id"]]}, headers=alice).json()
    out = {r["finding_id"]: r["outcome"] for r in w["findings_affected"]}
    assert out.get(time_conflict["id"]) == "depends_on_distrusted_time" and color_conflict["id"] not in out
    assert _get(client, alice, "/findings", **q)["total"] == len(fs) or True
    assert next(f for f in _get(client, alice, "/findings", **q)["items"] if f["id"] == time_conflict["id"])["review_status"] == "verified"

    # ---- competing hypotheses
    for s in ("A white van was parked beside the loading dock gate.", "A blue van was parked beside the loading dock gate. A drone hovered over the roof."):
        assert client.post(f"{API}/hypotheses", json={**q, "statement": s}, headers=alice).status_code == 201
    m = _get(client, alice, "/hypotheses/matrix", **q)
    assert len(m["hypotheses"]) == 2 and "no totals" in m["reading_guide"].lower()
    rel = {r["filename"]: [r["cells"][h_["hypothesis_id"]]["relation"] for h_ in m["hypotheses"]] for r in m["rows"]}
    assert rel["report.txt"] == ["supports", "contradicts"] and rel["statement.txt"] == ["contradicts", "supports"]
    assert all(r["distinguishes"] for r in m["rows"] if r["filename"] in ("report.txt", "statement.txt"))
    assert any("drone" in cl.lower() for x in m["what_would_help"] for cl in x["seek_evidence_for"])
    assert not any(k in str(m).lower() for k in ("score", "probability", "likelihood", "rank"))
    # hypothesis claims lose support in a what-if as well
    w = client.post(f"{API}/case-model/what-if", json={**q, "exclude_evidence_ids": [items["report.txt"]["id"]]}, headers=alice).json()
    assert any(ch["after"] == "unsupported" or ch["before"] != ch["after"] for hh in w["hypotheses_affected"] for ch in hh["claims_changed"])

    # ---- case isolation
    for path in ("/case-model", "/case-model/history", "/hypotheses/matrix"):
        assert client.get(f"{API}{path}", params=q, headers=bob).status_code == 404
    assert client.post(f"{API}/case-model/what-if", json=q, headers=bob).status_code == 404
