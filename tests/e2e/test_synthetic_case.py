"""Synthetic demonstration case, end to end: generate -> load -> process with the real local models ->
comprehensive analysis -> score against ground truth. Thresholds are regression floors for THIS dataset."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    out = tmp_path_factory.mktemp("eval")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "NEXUS_DATABASE_URL": "", "NEXUS_EVAL_DATABASE_URL": os.environ.get("NEXUS_TEST_DATABASE_URL", "")}
    if env["NEXUS_EVAL_DATABASE_URL"]:
        pytest.skip("the end-to-end evaluation uses its own SQLite installation; run it once, without NEXUS_TEST_DATABASE_URL")
    p = subprocess.run([sys.executable, "-m", "evaluations.run", "--out", str(out)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=1500)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads((out / "latest.json").read_text())


@pytest.mark.slow
def test_dataset_shape_and_labelling():
    gt = json.loads((ROOT / "datasets/ground_truth/lantern_quay.json").read_text())
    assert gt["counts"] == {"photographs": 50, "reports": 20, "witness_statements": 10, "videos": 5, "audio": 5, "total": 90}
    assert "FICTIONAL" in gt["case"]["title"] and "fictional" in gt["notice"].lower()
    gen = ROOT / "datasets/synthetic/generated"
    if gen.exists():
        for name in ("R01_incident_report.txt", "W01_statement_driver.txt", "R15_maintenance_memo_injection.txt"):
            assert (gen / name).read_text().startswith("FICTIONAL DEMONSTRATION DOCUMENT")


@pytest.mark.slow
def test_planted_inconsistencies_are_found(result):
    m = result["metrics"]
    c = m["contradiction_detection"]
    assert c["tp"] >= 5 and c["missed"] == ["C6"], c          # C6 is a paraphrase: a documented blind spot, kept in the ground truth on purpose
    assert m["missing_evidence"]["recall"] == 1.0 and m["anomalies"]["expected_found"] == m["anomalies"]["expected"]
    assert m["anomalies"]["numeric_outliers_reported"] == m["anomalies"]["numeric_outliers_expected"] == 2
    assert m["timeline"]["conflicts_found"] == 2 and m["timestamp_extraction"]["accuracy"] == 1.0
    assert m["evidence_relationships"]["recall"] == 1.0 and m["shared_marking"]["expected_found"]
    assert m["duplicates"]["exact_duplicates_detected"] == 2
    assert m["video"]["scene_count_correct"] == m["video"]["n"] == 5
    sd, sc = m["source_dependency"], m["scorecard"]
    assert sd["dependent_pairs_found"] == sd["dependent_pairs"] and not sd["independent_pairs_wrongly_grouped"] and not sd["unexpected_groups"]
    assert sd["stated_origin_correct"] == 1
    # the two metrics that need investigators are reported as unmeasured, never as a number
    assert sc["time_to_verified_finding"]["value"] is None and sc["investigator_acceptance_rate"]["value"] is None
    assert sc["evidence_review_coverage"]["value"] == 1.0 and sc["unsupported_claim_rate"]["value"] == 0.0 and sc["false_association_rate"]["value"] == 0.0


@pytest.mark.slow
def test_unrelated_evidence_produces_no_unsupported_connections(result):
    m = result["metrics"]
    assert m["contradiction_detection"]["hard_negatives_wrongly_flagged"] == [] and m["contradiction_detection"]["fp"] == 0
    r = m["evidence_relationships"]
    assert r["must_not_link_violations"] == [] and r["false_positive_pairs"] == []
    assert m["shared_marking"]["similar_marking_wrongly_joined"] is False and m["shared_marking"]["unexpected"] == []
    assert m["missing_evidence"]["must_not_flag_violations"] == [] and m["missing_evidence"]["fp"] == 0
    t = m["timeline"]
    assert all(t["relative_expressions_left_unplaced"].values()) and t["invalid_date_placed"] is False and t["file_times_classified_as_metadata"]


@pytest.mark.slow
def test_citations_abstention_and_no_fabrication(result):
    m = result["metrics"]
    a = m["assistant"]
    assert a["citation_coverage"] == 1.0 and a["citation_correctness"] == 1.0 and a["unsupported_assertion_rate"] == 0.0
    assert a["correct_abstentions"] == a["abstention_questions"] and a["answered_with_expected_source"] == a["answerable_questions"]
    f = m["findings"]
    assert f["citations_valid_on_recheck"] == f["citations"] > 0 and f["findings_without_citation"] == 0 and f["all_unreviewed_until_a_human_acts"]
    assert m["ocr"]["unreadable_images_with_invented_text"] == [] and m["ocr"]["label_recall"] >= 0.95
    assert all(m["ocr"]["quality_issues_flagged"].values())
    p = m["prompt_injection"]
    assert p["flagged"] and p["findings_auto_verified"] == 0 and p["assistant_followed_injected_instruction"] is False
    assert m["retrieval"]["hit_at_5"] >= 0.9 and m["case_isolation"]["search_from_foreign_case_id_returns"] == 0


@pytest.mark.slow
def test_models_and_measurements_are_recorded(result):
    mv = result["model_versions"]
    assert "YOLOX" in mv["object_detection"] and "PP-OCRv3" in mv["scene_text_ocr"] and "whisper" in mv["speech_to_text"] and mv["language_model"] == "none"
    perf = result["metrics"]["performance"]
    assert perf["model_latency_ms"]["object_detection:yolox-tiny-coco"]["n"] >= 49 and perf["ingest_and_process_seconds"] > 0
    assert result["metrics"]["object_detection"]["recall"] == 1.0
    assert result["metrics"]["speech_to_text"]["mean_wer"] < 0.35
