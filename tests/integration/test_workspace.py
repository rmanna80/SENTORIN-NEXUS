"""Unit workspaces: every playbook is well formed, the workspace reflects what the case holds, choosing a unit is
recorded on the case, and it is guidance only."""
from datasets.synthetic import small_records as sr
from nexus_core import playbooks as pb
from tests.conftest import drain, new_case, upload

API = "/api/v1"


def test_every_playbook_is_well_formed():
    assert len(pb.UNITS) >= 12 and "general" in pb.UNITS
    for uid, u in pb.UNITS.items():
        assert u["name"] and u["summary"] and u["tools"], uid
        assert all(s in pb.EVIDENCE for s in u["evidence"]), uid
        assert all(p in pb.S and use.endswith(".") for p, use in u["tools"]), uid
        assert set(pb.NEVER) <= set(u["wont"]), uid                       # the product's limits are stated in every workspace
        text = " ".join([u["summary"], *[use for _, use in u["tools"]]]).lower()
        assert not any(w in text for w in ("suspect", "guilt", "likely offender", "risk score")), uid


def test_workspace_reflects_the_case(client, alice, bob):
    c = new_case(client, alice, "WS-1", "Workspace case")
    q = {"case_id": c["id"]}
    empty = client.get(f"{API}/workspace", params=q, headers=alice).json()
    assert empty["unit"] == "general" and all(e["held"] == 0 for e in empty["evidence"]) and len(empty["units"]) == len(pb.UNITS)

    upload(client, alice, c["id"], list(sr.message_files().items()) + [(n, sr.files()[n]) for n in ("calls.csv", "ledger.csv", "policy.txt")])
    drain()
    w = client.get(f"{API}/workspace", params={**q, "unit": "narcotics"}, headers=alice).json()
    held = {e["signal"]: e["held"] for e in w["evidence"]}
    assert w["unit"] == "narcotics" and w["case_unit"] == "general"       # looking at a playbook does not change the case
    assert held["calls"] == 1 and held["messages"] == 2 and held["documents"] >= 1 and held["images"] == 0
    assert {"signal": "payments", "label": pb.EVIDENCE["payments"], "held": 1} in w["also_held"]
    assert w["tools"][0]["path"] == "messages" and w["tools"][0]["screen"] == "Messages & Contacts"
    assert "Rank people in a network by importance" in w["will_not_do"] and w["state"]["protected_details"] == 0
    assert client.get(f"{API}/workspace", params={**q, "unit": "nonsense"}, headers=alice).json()["unit"] == "general"

    # choosing the unit is an ordinary, audited case update
    assert client.patch(f"{API}/cases/{c['id']}", json={"category": "narcotics"}, headers=alice).status_code == 200
    assert client.get(f"{API}/workspace", params=q, headers=alice).json()["case_unit"] == "narcotics"
    assert client.get(f"{API}/workspace", params=q, headers=bob).status_code == 404
