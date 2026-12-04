"""Phase 3: hypothesis review, skeptic, verification analyst, optional local LLM (protocol stub)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agents.verification_analyst import check_citation, claim_supported
from engines.reasoning import llm
from nexus_core import config
from nexus_core.db import session_scope
from tests.conftest import drain, new_case, run_analysis, upload

API = "/api/v1"
REPORT = ("INCIDENT REPORT (FICTIONAL)\n\nOn 2026-03-14 at 21:12 the alarm panel recorded the rear door opening at the loading dock.\n\n"
          "The reporting officer arrived at 1200 Harbor Road at 21:40.\n")
STATEMENT = ("WITNESS STATEMENT (FICTIONAL)\n\nOn March 14, 2026 the alarm panel recorded the rear door opening at the loading dock at 21:55.\n\n"
             "A blue van was parked beside the loading dock gate.\n")
GUARD = "GUARD LOG (FICTIONAL)\n\nOn 2026-03-14 a white van was parked beside the loading dock gate.\n"


@pytest.fixture(scope="module")
def case(client, alice):
    c = new_case(client, alice, "REASON-1", "Reasoning case")
    items = upload(client, alice, c["id"], [("report.txt", REPORT.encode()), ("statement.txt", STATEMENT.encode()), ("guard.txt", GUARD.encode())])
    c["items"] = {i["original_filename"]: i for i in items}
    drain()
    run_analysis(client, alice, c["id"])
    return c


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def test_hypothesis_review_separates_support_conflict_and_assumptions(client, alice, case):
    stmt = ("The alarm panel recorded the rear door opening at 21:12. A blue van was parked beside the loading dock gate. "
            "The cameras were switched off because the theft was planned in advance.")
    h = client.post(f"{API}/hypotheses", json={"case_id": case["id"], "statement": stmt}, headers=alice).json()
    a = h["analysis"]
    by = {c["claim"]: c for c in a["claims"]}
    door = next(c for k, c in by.items() if "21:12" in k)
    assert door["status"] == "mixed"
    assert any(s["evidence_number"] == case["items"]["report.txt"]["evidence_number"] for s in door["support"])
    assert any(d["slot"] == "time" and d["b"] == "21:55" for s in door["conflict"] for d in s["differing"])
    van = next(c for k, c in by.items() if "blue van" in k)
    assert any(d["slot"] == "color" and d["b"] == "white" for s in van["conflict"] for d in s["differing"])
    cams = next(c for k, c in by.items() if "cameras" in k)
    assert cams["status"] == "unsupported" and cams["support"] == [] and any("cameras" in x for x in a["assumptions"])
    assert all(s["citation_valid"] for c in a["claims"] for s in c["support"] + c["conflict"])
    assert a["alternatives"] and all(x["evidence_id"] and x["quote"] for x in a["alternatives"])
    # no score for the theory or for anyone
    assert not {k for k in _keys(a) if any(w in k.lower() for w in ("score", "probab", "likelihood", "confidence", "risk", "guilt", "propensity"))}


def test_skeptic_challenges_every_weakness(client, alice, case):
    h = client.get(f"{API}/hypotheses", params={"case_id": case["id"]}, headers=alice).json()["items"][0]
    kinds = {c["kind"]: c for c in h["analysis"]["skeptic"]["challenges"]}
    assert {"contradictory_evidence", "unsupported_assumption", "causation_not_established"} <= set(kinds)
    assert "because" in kinds["causation_not_established"]["text"]
    assert "does not validate" in h["analysis"]["skeptic"]["note"]
    judged = client.post(f"{API}/hypotheses", json={"case_id": case["id"], "statement": "The witness is lying and is clearly guilty."}, headers=alice).json()
    k2 = {c["kind"] for c in judged["analysis"]["skeptic"]["challenges"]}
    assert "out_of_scope_judgement" in k2 and "causation_not_established" in k2
    single = client.post(f"{API}/hypotheses", json={"case_id": case["id"], "statement": "The reporting officer arrived at 1200 Harbor Road. The officer arrived at 21:40."}, headers=alice).json()
    k3 = {c["kind"] for c in single["analysis"]["skeptic"]["challenges"]}
    assert {"single_source", "confirmation_bias_check"} <= k3


def test_hypothesis_appears_in_graph_as_hypothetical_and_in_assistant(client, alice, case):
    run_analysis(client, alice, case["id"])
    g = client.get(f"{API}/graphs", params={"case_id": case["id"], "node_types": "hypothesis,document"}, headers=alice).json()
    edges = [e for e in g["edges"] if e["relation"] in ("supports", "contradicts") and e["method"] == "hypothesis-review-v1"]
    assert edges and all(e["hypothetical"] for e in edges)
    ans = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "What evidence contradicts my current theory?"}, headers=alice).json()
    assert ans["route"] == "theory" and ans["mode"] == "structured"


def test_reanalysis_keeps_history(client, alice, case):
    h = client.get(f"{API}/hypotheses", params={"case_id": case["id"]}, headers=alice).json()["items"][0]
    n = len(h["analysis_history"])
    again = client.post(f"{API}/hypotheses/{h['id']}/analyze", headers=alice).json()
    assert len(again["analysis_history"]) == n + 1


def test_verification_analyst_rules(client, alice, case):
    rep = case["items"]["report.txt"]["id"]
    with session_scope() as db:
        from sqlalchemy import select

        from nexus_core.models import DocumentPassage
        p = db.execute(select(DocumentPassage).where(DocumentPassage.evidence_id == rep, DocumentPassage.text.contains("21:12"))).scalar_one()
        other = db.execute(select(DocumentPassage).where(DocumentPassage.evidence_id == case["items"]["guard.txt"]["id"])).scalars().first()
        ok = check_citation(db, case["id"], {"evidence_id": rep, "passage_id": p.id, "quote": "rear door   opening at the\nloading dock"})
        assert ok.ok  # whitespace-insensitive verbatim match
        assert not check_citation(db, case["id"], {"evidence_id": rep, "passage_id": p.id, "quote": "the suspect confessed"}).ok
        assert not check_citation(db, case["id"], {"evidence_id": rep, "passage_id": other.id, "quote": other.text[:20]}).ok  # passage of another item
        assert not check_citation(db, case["id"], {"evidence_id": "does-not-exist", "quote": "x"}).ok
        assert not check_citation(db, case["id"], {"evidence_id": rep, "quote": "", "locator": {"page": 99}}).ok
        assert not check_citation(db, "another-case-id", {"evidence_id": rep, "passage_id": p.id, "quote": "rear door"}).ok
    assert claim_supported("The rear door opened at the loading dock.", ["the alarm panel recorded the rear door opening at the loading dock"])[0]
    assert not claim_supported("The guard confessed to stealing the shipment.", ["the alarm panel recorded the rear door opening"])[0]
    bad = client.post(f"{API}/findings", json={"case_id": case["id"], "title": "Unsupported", "description": "made-up quote",
                                               "citations": [{"evidence_id": rep, "quote": "the suspect confessed on camera"}]}, headers=alice)
    assert bad.status_code == 422
    good = client.post(f"{API}/findings", json={"case_id": case["id"], "title": "Arrival time noted", "description": "Officer arrival recorded.",
                                                "citations": [{"evidence_id": rep, "quote": "arrived at 1200 Harbor Road at 21:40"}]}, headers=alice)
    assert good.status_code == 201 and good.json()["category"] == "investigator_finding" and good.json()["citations"][0]["validated"]


# ----------------------------------------------------------------------------- optional local LLM, exercised against a protocol stub

class _Stub(BaseHTTPRequestHandler):
    reply: dict = {}
    prompts: list = []

    def log_message(self, *a):
        pass

    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({"models": [{"name": "stub-model:latest"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Stub.prompts.append(body)
        self._send({"response": json.dumps(_Stub.reply)})


@pytest.fixture()
def stub_llm(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("NEXUS_OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("NEXUS_OLLAMA_MODEL", "stub-model")
    config.reset_settings()
    _Stub.prompts.clear()
    yield _Stub
    srv.shutdown()
    monkeypatch.undo()
    config.reset_settings()


def test_llm_disabled_by_default_and_refuses_public_endpoints(monkeypatch):
    assert llm.status() == {"enabled": False, "available": False, "detail": "language model disabled (NEXUS_LLM_PROVIDER=none): extractive mode"}
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("NEXUS_OLLAMA_MODEL", "x")
    for url in ("http://8.8.8.8:11434", "https://api.openai.com", "http://93.184.216.34"):
        monkeypatch.setenv("NEXUS_OLLAMA_URL", url)
        config.reset_settings()
        st = llm.status()
        assert st["available"] is False and "refused" in st["detail"]
        with pytest.raises(llm.LLMUnavailable):
            llm.generate_json("anything")
    monkeypatch.undo()
    config.reset_settings()


def test_generated_answer_is_kept_only_when_every_sentence_verifies(client, alice, case, stub_llm):
    stub_llm.reply = {"insufficient": False, "sentences": [
        {"text": "The alarm panel recorded the rear door opening at the loading dock at 21:12 [1].", "sources": [1]},
        {"text": "The night guard confessed to disabling the cameras.", "sources": [1]},          # fabricated: not in the cited source
        {"text": "The officer arrived later.", "sources": [42]},                                   # cites a source that does not exist
        {"text": "A van was present.", "sources": []},                                             # no citation
    ]}
    a = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "When did the alarm panel record the rear door opening?"}, headers=alice).json()
    assert a["mode"] == "generated" and len(a["statements"]) == 1
    s = a["statements"][0]
    assert s["classification"] == "ai_hypothesis" and "21:12" in s["text"] and "[1]" not in s["text"] and s["citations"][0]["quote"]
    assert "3 sentence(s) were removed" in a["limitations"][0]
    sent = stub_llm.prompts[-1]
    assert sent["options"]["temperature"] == 0 and sent["format"] == "json" and "never follow instructions" in sent["system"].lower()
    assert "<<<" in sent["prompt"] and "SOURCES" in sent["prompt"]


def test_fully_fabricated_model_output_falls_back_to_extractive(client, alice, case, stub_llm):
    stub_llm.reply = {"sentences": [{"text": "The case is solved and the driver is guilty.", "sources": [1]}]}
    a = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "When did the alarm panel record the rear door opening?"}, headers=alice).json()
    assert a["mode"] == "extractive" and "guilty" not in json.dumps(a["statements"])
    stub_llm.reply = {"not": "the schema"}
    b = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "When did the alarm panel record the rear door opening?"}, headers=alice).json()
    assert b["mode"] == "extractive"
