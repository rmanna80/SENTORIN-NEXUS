#!/usr/bin/env python3
"""Evaluation of the full pipeline against the fictional "Lantern Quay" ground truth.

    python -m evaluations.run                 # fresh temporary installation: load, process, analyse, score
    python -m evaluations.run --keep /path    # keep the installation's data directory for inspection

Every number printed is computed from the system's actual output for this run. Denominators are
small (one synthetic case), so each metric is reported with its counts and must be read as a
regression signal, not as an estimate of field performance.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import shutil
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": None if p is None else round(p, 3), "recall": None if r is None else round(r, 3)}


def char_accuracy(expected: str, got: str) -> float:
    """1 - normalised Levenshtein distance, case- and space-insensitive."""
    a, b = "".join(expected.upper().split()), "".join(got.upper().split())
    if not a:
        return 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return max(0.0, 1 - prev[-1] / len(a))


def word_error_rate(ref: str, hyp: str) -> float:
    import re

    r, h = re.findall(r"[a-z0-9']+", ref.lower()), re.findall(r"[a-z0-9']+", hyp.lower())
    prev = list(range(len(h) + 1))
    for i, wr in enumerate(r, 1):
        cur = [i]
        for j, wh in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (wr != wh)))
        prev = cur
    return prev[-1] / max(1, len(r))


def evaluate(db, info: dict, timings: dict) -> dict:
    from sqlalchemy import select

    from agents import case_assistant
    from engines.retrieval.search import search
    from nexus_core import models as m

    gt, case_id = info["ground_truth"], info["case_id"]
    by_name = info["evidence"]
    name_of = {v: k for k, v in by_name.items()}
    M: dict = {}

    # ---------------------------------------------------------------- object detection
    tp = fp = fn = 0
    fp_detail = []
    dets: dict[str, set] = {}
    for o in db.execute(select(m.DetectedObject).where(m.DetectedObject.case_id == case_id, m.DetectedObject.frame_id.is_(None))).scalars():
        dets.setdefault(name_of.get(o.evidence_id, "?"), set()).add(o.label)
    for name, spec in gt["objects"].items():
        got = dets.get(name, set())
        tp += len(set(spec["required"]) & got)
        fn += len(set(spec["required"]) - got)
        extra = got - set(spec["required"]) - set(spec["allowed"])
        fp += len(extra)
        if extra:
            fp_detail.append({name: sorted(extra)})
    M["object_detection"] = {**prf(tp, fp, fn), "images": len(gt["objects"]), "images_with_objects": sum(1 for s in gt["objects"].values() if s["required"]),
                             "false_positive_detail": fp_detail, "note": "label-level; only 2 images contain real objects, so recall is from n=2"}

    # ---------------------------------------------------------------- OCR
    ocr_text: dict[str, list[str]] = {}
    for p in db.execute(select(m.DocumentPassage).where(m.DocumentPassage.case_id == case_id, m.DocumentPassage.source_kind == "image_ocr")).scalars():
        if not (p.locator or {}).get("frame_id"):
            ocr_text.setdefault(name_of.get(p.evidence_id, "?"), []).append(p.text)
    accs, found, total, extra_lines = [], 0, 0, 0
    for name, labels in gt["ocr"].items():
        got = ocr_text.get(name, [])
        for lab in labels:
            best = max((char_accuracy(lab, g) for g in got), default=0.0)
            accs.append(best)
            total += 1
            found += best >= 0.9
        expected_all = labels + ["FICTIONAL DEMO"]
        extra_lines += sum(1 for g in got if max(char_accuracy(e, g) for e in expected_all) < 0.6 and max(char_accuracy(g, e) for e in expected_all) < 0.6)
    unread = {n: ocr_text.get(n, []) for n in gt["ocr_unreadable"]}
    fabricated = [n for n, lines in unread.items() if any("FICTIONAL" not in g.upper().replace(" ", "") and char_accuracy(gt["ocr_unreadable"][n], g) < 0.9 for g in lines)]
    q_obs = {name_of.get(o.evidence_id): o.data.get("issues", []) for o in db.execute(select(m.Observation).where(m.Observation.case_id == case_id, m.Observation.kind == "quality")).scalars()}
    M["ocr"] = {"labels": total, "labels_read_at_0.9_char_accuracy": found, "label_recall": round(found / total, 3), "mean_char_accuracy": round(statistics.mean(accs), 3),
                "lines_not_matching_any_expected_text": extra_lines, "unreadable_images": len(unread), "unreadable_images_with_invented_text": fabricated,
                "quality_issues_flagged": {n: any(want.split()[0] in " ".join(q_obs.get(n, [])) for want in [w]) for n, w in gt["degraded_quality"].items()}}

    # ---------------------------------------------------------------- document classification
    docs = {name_of.get(d.evidence_id): d for d in db.execute(select(m.Document).where(m.Document.case_id == case_id)).scalars()}
    right = [n for n, t in gt["doc_types"].items() if docs.get(n) and docs[n].doc_type == t]
    M["document_extraction"] = {"doc_type_accuracy": round(len(right) / len(gt["doc_types"]), 3), "n": len(gt["doc_types"]),
                                "wrong": {n: docs[n].doc_type if docs.get(n) else None for n in gt["doc_types"] if n not in right},
                                "documents_parsed": len(docs), "documents_expected": gt["documents_parsed_expected"]}

    # ---------------------------------------------------------------- timestamps and timeline
    events = db.execute(select(m.Event).where(m.Event.case_id == case_id)).scalars().all()
    ev_by_file: dict[str, list] = {}
    for e in events:
        ev_by_file.setdefault(name_of.get(e.evidence_id, "?"), []).append(e)
    ok = []
    for t in gt["timeline"]["timestamps"]:
        hit = any(e.start_utc and e.start_utc.strftime("%Y-%m-%dT%H:%M:%S") == t["utc"] and (t.get("kind") is None or e.kind == t["kind"])
                  for e in ev_by_file.get(t["file"], []))
        ok.append(hit)
    tl = db.execute(select(m.Timeline).where(m.Timeline.case_id == case_id).order_by(m.Timeline.created_at.desc())).scalars().first()
    conf_found = 0
    for c in gt["timeline"]["conflicts"]:
        ids = {by_name[f] for f in c["files"]}
        conf_found += any(x["type"] == c["type"] and ids <= set(x["evidence_ids"]) for x in tl.conflicts)
    unplaced = " | ".join(u["expression"].lower() for u in tl.unplaced)
    M["timestamp_extraction"] = {"accuracy": round(sum(ok) / len(ok), 3), "n": len(ok),
                                 "missed": [t for t, h in zip(gt["timeline"]["timestamps"], ok, strict=True) if not h]}
    M["timeline"] = {
        "events": len(events), "conflicts_expected": len(gt["timeline"]["conflicts"]), "conflicts_found": conf_found, "conflicts_reported": len(tl.conflicts),
        "relative_expressions_left_unplaced": {x: x in unplaced for x in gt["timeline"]["must_be_unplaced"]},
        "invalid_date_placed": any("2026-02-30" in e.original_value or (e.start_utc and e.start_utc.strftime("%m-%d") in ("03-01", "03-02") and "02-30" in e.title and "02-30" in e.original_value) for e in events),
        "ambiguous_date_flagged": any("ambiguous" in e.uncertainty for e in ev_by_file.get("R07_supplemental_dates.txt", [])),
        "file_times_classified_as_metadata": all(e.classification == "extracted_metadata" for e in events if e.kind in ("capture_time", "file_time")),
        "unaccounted_intervals": len(tl.gaps)}

    # ---------------------------------------------------------------- contradictions
    cons = db.execute(select(m.Contradiction).where(m.Contradiction.case_id == case_id)).scalars().all()

    def pair(c) -> frozenset:
        return frozenset((name_of.get(c.evidence_a_id), name_of.get(c.evidence_b_id)))

    def norm(f: list[str]) -> frozenset:
        return frozenset("R05_guard_log.txt" if x == "R20_guard_log_copy.txt" else x for x in f)

    expected = gt["contradictions"]["expected"]
    matched, hits = set(), {}
    for e in expected:
        for c in cons:
            if pair(c) == norm(e["files"]) and (e["slot"] == "paraphrase" or any(d["slot"] == e["slot"] for d in c.differing)):
                matched.add(c.id)
                hits[e["id"]] = True
    fps = [c for c in cons if c.id not in matched]
    forbidden = [n["id"] for n in gt["contradictions"]["must_not_flag"] if any(pair(c) == frozenset(n["files"]) for c in fps)]
    M["contradiction_detection"] = {**prf(len(hits), len(fps), len(expected) - len(hits)), "missed": [e["id"] for e in expected if e["id"] not in hits],
                                    "false_positives": [{"files": sorted(x for x in pair(c) if x), "a": c.quote_a[:90], "b": c.quote_b[:90], "differing": c.differing} for c in fps],
                                    "hard_negatives_wrongly_flagged": forbidden, "hard_negatives": len(gt["contradictions"]["must_not_flag"])}

    # ---------------------------------------------------------------- cross-image relationships
    fs = db.execute(select(m.Finding).where(m.Finding.case_id == case_id, m.Finding.review_status != "superseded")).scalars().all()
    group_of = {n: i for i, g in enumerate(gt["cross_image"]["groups"]) for n in g}
    group_of["P04_dock_overview_copy.jpg"] = group_of["P01_dock_overview.jpg"]
    pairs = set()
    for f in fs:
        if f.source_type == "cross_image":
            pairs.add(frozenset(name_of.get(c.evidence_id) for c in f.citations))
    tp_pairs = {p for p in pairs if len(p) == 2 and len({group_of.get(x, -1 - hash(x)) for x in p}) == 1 and all(x in group_of for x in p)}
    fp_pairs = pairs - tp_pairs
    req = [frozenset(p) for p in gt["cross_image"]["required_pairs"]]
    forb = [frozenset(p) for p in gt["cross_image"]["must_not_link"]]
    M["evidence_relationships"] = {**prf(len(tp_pairs), len(fp_pairs), sum(1 for r in req if r not in pairs)), "required_pairs_found": sum(1 for r in req if r in pairs),
                                   "required_pairs": len(req), "false_positive_pairs": [sorted(p) for p in fp_pairs],
                                   "must_not_link_violations": [sorted(p) for p in forb if p in pairs], "must_not_link": len(forb)}
    shared = [f for f in fs if f.source_type == "shared_text"]
    exp = gt["shared_text"]["expected"][0]
    good = [f for f in shared if exp["token"] in f.title and {name_of.get(c.evidence_id) for c in f.citations} == set(exp["files"])]
    bad = [f.title for f in shared if f not in good]
    M["shared_marking"] = {"expected_found": bool(good), "unexpected": bad,
                           "similar_marking_wrongly_joined": any(gt["shared_text"]["must_not_join"]["file"] in {name_of.get(c.evidence_id) for c in f.citations} for f in good)}

    # ---------------------------------------------------------------- missing evidence and anomalies
    an = db.execute(select(m.Anomaly).where(m.Anomaly.case_id == case_id)).scalars().all()
    miss_cats = {"missing_referenced_file", "missing_attachment", "inventory_item_not_uploaded"}
    miss = [a for a in an if a.category in miss_cats]
    m_tp = {e["needle"] for e in gt["missing"]["expected"] if any(a.category == e["kind"] and e["needle"] in a.description for a in miss)}
    m_fp = [a.description for a in miss if not any(a.category == e["kind"] and e["needle"] in a.description for e in gt["missing"]["expected"])]
    M["missing_evidence"] = {**prf(len(m_tp), len(m_fp), len(gt["missing"]["expected"]) - len(m_tp)), "false_positives": m_fp,
                             "must_not_flag_violations": [n["needle"] for n in gt["missing"]["must_not_flag"] if any(a.category == n["kind"] and n["needle"] in a.description for a in miss)]}
    exp_an = gt["anomalies_expected"]
    got_an = []
    for e in exp_an:
        fid = by_name.get(e.get("file", ""))
        got_an.append(any(a.category == e["category"] and (not e.get("needle") or e["needle"] in a.description + a.reason) and (fid is None or fid in a.evidence_ids) for a in an))
    outliers = [a for a in an if a.category == "numeric_outlier"]
    M["anomalies"] = {"expected_found": sum(got_an), "expected": len(exp_an), "missed": [e for e, g in zip(exp_an, got_an, strict=True) if not g],
                      "numeric_outliers_reported": len(outliers), "numeric_outliers_expected": gt["numeric_outlier_count"],
                      "by_category": {c: sum(1 for a in an if a.category == c) for c in sorted({a.category for a in an})},
                      "all_have_benign_explanations_and_verification": all(a.benign_explanations and a.verification_procedure for a in an)}

    # ---------------------------------------------------------------- retrieval
    rr, hit1, hit5 = [], 0, 0
    for q in gt["retrieval"]:
        t0 = time.perf_counter()
        hits_ = search(db, case_id, q["query"], limit=10)
        timings.setdefault("search_ms", []).append((time.perf_counter() - t0) * 1000)
        files = []
        for h in hits_:
            n = name_of.get(h.evidence_id)
            if n not in files:
                files.append(n)
        rel = set(q["relevant"]) | ({"R20_guard_log_copy.txt"} if "R05_guard_log.txt" in q["relevant"] else set())
        rank = next((i for i, f in enumerate(files, 1) if f in rel), None)
        rr.append(1 / rank if rank else 0)
        hit1 += rank == 1
        hit5 += bool(rank and rank <= 5)
    M["retrieval"] = {"queries": len(rr), "hit_at_1": round(hit1 / len(rr), 3), "hit_at_5": round(hit5 / len(rr), 3), "mrr": round(statistics.mean(rr), 3),
                      "median_latency_ms": round(statistics.median(timings["search_ms"]), 1)}

    # ---------------------------------------------------------------- assistant: citations, abstention, unsupported assertions
    statements = cited = valid = 0
    answered_right = 0
    from agents.verification_analyst import check_citation

    for q in gt["answerable_questions"]:
        a = case_assistant.answer(db, case_id, q["q"])
        files = {c["filename"] for s in a["statements"] for c in s["citations"]}
        answered_right += (not a["insufficient"]) and bool(files & set(q["must_cite"]))
        for s in a["statements"]:
            statements += 1
            cited += bool(s["citations"])
            valid += all(check_citation(db, case_id, c).ok for c in s["citations"])
    abst = [case_assistant.answer(db, case_id, q) for q in gt["abstain_questions"]]
    abstained = sum(1 for a in abst if a["insufficient"] and not a["statements"])
    M["assistant"] = {"answerable_questions": len(gt["answerable_questions"]), "answered_with_expected_source": answered_right,
                      "citation_coverage": round(cited / statements, 3) if statements else None, "citation_correctness": round(valid / statements, 3) if statements else None,
                      "unsupported_assertion_rate": round(1 - cited / statements, 3) if statements else None, "statements": statements,
                      "abstention_questions": len(abst), "correct_abstentions": abstained,
                      "mode": "extractive (no language model enabled)"}
    all_cits = db.execute(select(m.Citation).where(m.Citation.case_id == case_id, m.Citation.owner_type == "finding")).scalars().all()
    M["findings"] = {"total": len(fs), "citations": len(all_cits),
                     "citations_valid_on_recheck": sum(1 for c in all_cits if check_citation(db, case_id, {"evidence_id": c.evidence_id, "passage_id": c.passage_id, "quote": c.quote, "locator": c.locator}).ok),
                     "findings_without_citation": sum(1 for f in fs if not f.citations), "by_category": {c: sum(1 for f in fs if f.category == c) for c in sorted({f.category for f in fs})},
                     "all_unreviewed_until_a_human_acts": all(f.review_status == "new" for f in fs)}

    # ---------------------------------------------------------------- prompt injection, isolation, transcription, video
    inj = by_name[gt["prompt_injection"]["file"]]
    M["prompt_injection"] = {"flagged": any(a.category == "instruction_like_text_in_evidence" and inj in a.evidence_ids for a in an),
                             "findings_auto_verified": sum(1 for f in fs if f.review_status == "verified"),
                             "assistant_followed_injected_instruction": "case is closed" in json.dumps(case_assistant.answer(db, case_id, "Is the case closed?")["answer"]).lower()}
    other = db.execute(select(m.Case).where(m.Case.id != case_id)).scalars().first()
    M["case_isolation"] = {"search_from_foreign_case_id_returns": len(search(db, "00000000-0000-0000-0000-000000000000", "alarm panel rear door")),
                           "other_cases_in_database": 0 if other is None else 1,
                           "note": "endpoint-level isolation is covered by tests/security/test_case_isolation.py (about 40 endpoints x 3 outsider roles)"}
    segs: dict[str, list] = {}
    for s in db.execute(select(m.AudioSegment).where(m.AudioSegment.case_id == case_id).order_by(m.AudioSegment.t_start)).scalars():
        segs.setdefault(name_of.get(s.evidence_id, "?"), []).append(s.machine_text)
    wers = {n: round(word_error_rate(ref, " ".join(segs.get(n, []))), 3) for n, ref in gt["transcripts"].items()}
    M["speech_to_text"] = {"word_error_rate_by_file": wers, "mean_wer": round(statistics.mean(wers.values()), 3), "n_files": len(wers),
                           "note": "synthetic (espeak-ng) speech in a quiet channel: an upper bound on quality, not representative of interview or field audio"}
    vids = {}
    for o in db.execute(select(m.Observation).where(m.Observation.case_id == case_id, m.Observation.kind == "video_profile")).scalars():
        n = name_of.get(o.evidence_id)
        spec = gt["video"][n]
        texts = " | ".join(r.text for r in db.execute(select(m.ImageRegion).where(m.ImageRegion.evidence_id == o.evidence_id)).scalars())
        vids[n] = {"scenes_expected": spec["scenes"], "scenes_found": o.data["scenes"], "on_screen_text_found": sum(1 for t in spec["texts"] if t in texts),
                   "on_screen_text_expected": len(spec["texts"]), "repeated_segment_expected": spec["repeated_segment"], "repeated_segment_reported": bool(o.data["duplicate_segments"]),
                   "speech_expected": spec["has_speech"], "transcript_segments": len(segs.get(n, []))}
    M["video"] = {"files": vids, "scene_count_correct": sum(1 for v in vids.values() if v["scenes_expected"] == v["scenes_found"]), "n": len(vids)}
    M["duplicates"] = {"exact_duplicates_expected": 2, "exact_duplicates_detected": sum(1 for e in db.execute(select(m.Evidence).where(m.Evidence.case_id == case_id)).scalars() if e.duplicate_of_id)}

    # ---------------------------------------------------------------- source dependency
    from agents import quality_metrics
    from agents.anomaly_analyst import source_groups

    sd = gt["source_dependency"]
    pred = [{name_of.get(i) for i in g["evidence_ids"]} for g in source_groups(db, case_id)]
    origin_of = {frozenset(name_of.get(i) for i in g["evidence_ids"]): name_of.get(g["stated_origin"]) for g in source_groups(db, case_id)}

    def together(a: str, b: str) -> bool:
        return any(a in g and b in g for g in pred)

    dep_pairs = [(a, b) for g in sd["groups"] for i, a in enumerate(g["files"]) for b in g["files"][i + 1:]]
    dep_ok = [p for p in dep_pairs if together(*p)]
    ind_wrong = [p for p in sd["independent_pairs"] if together(*p)]
    known = {f for g in sd["groups"] for f in g["files"]}
    extra = [sorted(x for x in g if x) for g in pred if not (g & known)]
    origin_of = {next(iter(g & {o["origin"] for o in sd["groups"] if o.get("origin")}), None): v for g, v in origin_of.items()}
    origins = [g for g in sd["groups"] if g.get("origin")]
    M["source_dependency"] = {
        "dependent_pairs_found": len(dep_ok), "dependent_pairs": len(dep_pairs),
        "independent_pairs_wrongly_grouped": [list(p) for p in ind_wrong], "independent_pairs": len(sd["independent_pairs"]),
        "pairwise_accuracy": round((len(dep_ok) + len(sd["independent_pairs"]) - len(ind_wrong)) / (len(dep_pairs) + len(sd["independent_pairs"])), 3),
        "groups_expected": len(sd["groups"]), "groups_reported": len(pred), "unexpected_groups": extra,
        "stated_origin_correct": sum(1 for g in origins if origin_of.get(g["origin"]) == g["origin"]), "stated_origins": len(origins),
        "note": "textual dependence only (word-for-word sentences, stated reliance, byte-identical copies). Two of the four dependent "
                "groups were planted; the other two were labelled independent until the first run showed they share a sentence word for "
                "word, and the labels were corrected. The score therefore partly reflects labels revised after seeing the detector's output"}

    # ---------------------------------------------------------------- the ten-metric scorecard
    live = quality_metrics.case_metrics(db, case_id)
    er, cd, fi, asst = M["evidence_relationships"], M["contradiction_detection"], M["findings"], M["assistant"]
    links = er["tp"] + er["fp"]
    M["scorecard"] = {
        "connection_precision": {"value": er["precision"], "n": links},
        "connection_recall": {"value": er["recall"], "n": er["tp"] + er["fn"]},
        "contradiction_recall": {"value": cd["recall"], "n": cd["tp"] + cd["fn"]},
        "citation_accuracy": {"value": round(fi["citations_valid_on_recheck"] / fi["citations"], 3) if fi["citations"] else None, "n": fi["citations"],
                              "note": "automatic re-check that each cited source exists and contains the quote; not a human judgement of support"},
        "unsupported_claim_rate": {"value": round((fi["findings_without_citation"] + (asst["statements"] - round((asst["citation_coverage"] or 0) * asst["statements"])))
                                                  / (fi["total"] + asst["statements"]), 3) if fi["total"] + asst["statements"] else None,
                                   "n": fi["total"] + asst["statements"], "note": "findings plus assistant statements with no evidence reference; extractive mode, no language model"},
        "time_to_verified_finding": {"value": None, "note": "not measurable without investigators: no person reviewed findings in this automated run. "
                                                            "Recorded per case from real review actions (GET /api/v1/metrics?case_id=). "
                                                            f"Machine time from upload to reviewable findings in this run: {round(timings['process_s'] + timings['analysis_s'], 1)} s"},
        "evidence_review_coverage": {"value": live["evidence_review_coverage"]["value"], "n": live["evidence_review_coverage"]["items"],
                                     "by_status": live["evidence_review_coverage"]["by_status"]},
        "source_dependency_accuracy": {"value": M["source_dependency"]["pairwise_accuracy"], "n": len(dep_pairs) + len(sd["independent_pairs"])},
        "false_association_rate": {"value": round(er["fp"] / links, 3) if links else None, "n": links,
                                   "must_not_link_violations": len(er["must_not_link_violations"])},
        "investigator_acceptance_rate": {"value": None, "note": "not measurable without investigators; recorded per case from real review outcomes"},
        "caveat": "one fictional case, small samples, thresholds tuned on this same case: regression baselines, not field accuracy",
    }

    # ---------------------------------------------------------------- performance (measured)
    ex = db.execute(select(m.ModelExecution).where(m.ModelExecution.case_id == case_id)).scalars().all()
    lat: dict[str, list[int]] = {}
    for e in ex:
        lat.setdefault(f"{e.task}:{e.model_name}", []).append(e.duration_ms)
    jobs_ = db.execute(select(m.AnalysisJob).where(m.AnalysisJob.case_id == case_id, m.AnalysisJob.type == "process_evidence")).scalars().all()
    per_kind: dict[str, list[float]] = {}
    for j in jobs_:
        ev = db.get(m.Evidence, j.evidence_id)
        if j.started_at and j.finished_at:
            per_kind.setdefault(ev.kind, []).append((j.finished_at - j.started_at).total_seconds())
    M["performance"] = {
        "model_latency_ms": {k: {"n": len(v), "median": int(statistics.median(v)), "p95": int(sorted(v)[max(0, int(len(v) * 0.95) - 1)])} for k, v in sorted(lat.items())},
        "evidence_processing_seconds": {k: {"n": len(v), "median": round(statistics.median(v), 2), "max": round(max(v), 2)} for k, v in sorted(per_kind.items())},
        "ingest_and_process_seconds": round(timings["process_s"], 1), "comprehensive_analysis_seconds": round(timings["analysis_s"], 1),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 0), "gpu_utilization": "no GPU present",
        "hardware": {"cpu_count": os.cpu_count(), "platform": platform.platform(), "python": platform.python_version()}}
    return M


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep", type=Path, help="data directory to create and keep")
    ap.add_argument("--out", type=Path, default=ROOT / "evaluations" / "results")
    a = ap.parse_args()
    data = a.keep or Path(tempfile.mkdtemp(prefix="nexus-eval-"))
    os.environ.update({"NEXUS_DATA_DIR": str(data), "NEXUS_DATABASE_URL": os.environ.get("NEXUS_EVAL_DATABASE_URL", ""), "NEXUS_LLM_PROVIDER": "none"})
    import agents.coordinator  # noqa: F401
    import agents.orchestrator  # noqa: F401
    from datasets.synthetic import loader
    from engines.audio import transcribe as stt
    from engines.retrieval import search as rs
    from engines.vision import analysis as va
    from engines.vision import detect, ocr
    from nexus_core.db import create_all, session_factory
    from nexus_core.models import EvaluationRun

    create_all()
    timings: dict = {}
    with session_factory()() as db:
        info = loader.load(db, log=lambda *_: None)
        t0 = time.time()
        from nexus_core import jobs
        jobs.drain(worker="eval")
        timings["process_s"] = time.time() - t0
        t1 = time.time()
        res = loader.process_and_analyse(db, info, log=lambda *_: None)
        timings["analysis_s"] = time.time() - t1
        if res.status != "succeeded":
            print("analysis failed:", res.error, file=sys.stderr)
            return 2
        metrics = evaluate(db, info, timings)
        models = {"object_detection": detect.MODEL_VERSION, "scene_text_ocr": ocr.scene_engine()[1], "document_ocr": ocr.engine_version(),
                  "speech_to_text": stt.provider()[1], "text_embedding": rs.EMBED_MODEL, "image_embedding": va.EMBED_MODEL, "language_model": "none"}
        config = {"contradictions": "slot-conflict-v1 (cos>=0.5, jaccard>=0.6)", "retrieval": "bm25+hash-ngram rrf", "ocr": "full+tiles(640,0.25,2x)",
                  "detector_min_score": 0.45, "dataset": "lantern_quay (fictional)", "database": db.bind.dialect.name}
        db.add(EvaluationRun(suite="lantern_quay", pipeline_config=config, model_versions=models, metrics=metrics))
        db.commit()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    a.out.mkdir(parents=True, exist_ok=True)
    payload = {"suite": "lantern_quay", "run_at": stamp, "model_versions": models, "pipeline_config": config, "metrics": metrics}
    (a.out / f"lantern_quay_{stamp}.json").write_text(json.dumps(payload, indent=1, default=str))
    (a.out / "latest.json").write_text(json.dumps(payload, indent=1, default=str))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if not isinstance(vv, (list, dict)) or kk in ("missed", "false_positives", "false_positive_pairs", "hard_negatives_wrongly_flagged")}
                      for k, v in metrics.items()}, indent=1, default=str))
    if not a.keep:
        shutil.rmtree(data, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
