"""Agent 10 - Reporting Analyst: compiles review reports from database records only."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus_core.models import (
    Anomaly,
    Case,
    Contradiction,
    CustodyEvent,
    DetectedObject,
    Document,
    Event,
    Evidence,
    Finding,
    GraphEdge,
    GraphNode,
    Hypothesis,
    ModelExecution,
    Observation,
    Report,
    Timeline,
    User,
)
from nexus_core.storage import Vault
from security.audit import verify_custody_chain

REPORT_TYPES = {
    "case_summary": "Case Summary", "evidence_inventory": "Evidence Inventory", "image_examination": "Image Examination Report",
    "document_comparison": "Document Comparison Report", "timeline": "Timeline Report", "evidence_relationships": "Evidence Relationship Report",
    "contradictions": "Contradiction Report", "anomalies": "Anomaly Report", "hypothesis_review": "Hypothesis Review Report",
    "evidence_integrity": "Evidence Integrity Report", "chain_of_custody": "Chain-of-Custody Report", "methodology": "AI Analysis Methodology Report",
}
LIMITATIONS = [
    "This report was compiled automatically from system records. It assists review and does not determine facts or guilt.",
    "Object labels come from a general-purpose detector with 80 categories and uncalibrated scores.",
    "OCR and machine transcripts contain recognition errors; quotations from them must be checked against the original.",
    "Contradictions are detected between similarly worded sentences with different values; other conflicts can be missed and some flagged pairs may not concern the same matter.",
    "Timestamps without a stated time zone were interpreted in the configured default time zone.",
    "Automated image integrity checks cannot establish whether an image has been manipulated.",
]


def _findings_section(fs: list[Finding], evnum: dict[str, str], title: str) -> dict:
    rows = [[f"#{f.number}", f.category, f.classification, f.review_status, f.title,
             ", ".join(sorted({evnum.get(c.evidence_id, "?") for c in f.citations})), f.uncertainty] for f in fs]
    return {"title": title, "paragraphs": [] if rows else ["None recorded."],
            "table": {"columns": ["Finding", "Category", "Classification", "Review status", "Title", "Evidence", "Uncertainty"], "rows": rows}}


def build_content(db: Session, case: Case, rtype: str, author: User) -> dict:
    if rtype not in REPORT_TYPES:
        raise ValueError("unknown report type")
    evs = db.execute(select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.evidence_number)).scalars().all()
    evnum = {e.id: e.evidence_number for e in evs}
    fs = db.execute(select(Finding).where(Finding.case_id == case.id, Finding.review_status != "superseded").order_by(Finding.number)).scalars().all()
    models = sorted({f"{m.model_name} ({m.model_version})" for m in db.execute(select(ModelExecution).where(ModelExecution.case_id == case.id)).scalars()})
    verified = sum(1 for f in fs if f.review_status == "verified")
    header = {"title": f"{REPORT_TYPES[rtype]} - {case.case_number}", "type": rtype, "case_id": case.id, "case_number": case.case_number,
              "case_title": case.title, "author": f"{author.full_name} <{author.email}>", "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
              "status": "draft", "synthetic": case.is_synthetic, "models": models,
              "verification_summary": f"{verified} of {len(fs)} current findings verified by an investigator; "
                                      f"{sum(1 for f in fs if f.review_status in ('new', 'under_review'))} awaiting review"}
    sections: list[dict] = []
    unresolved = [f for f in fs if f.review_status in ("new", "under_review", "inconclusive", "partially_verified")]

    def inventory() -> dict:
        return {"title": "Evidence inventory", "table": {
            "columns": ["Evidence", "File", "Kind", "Type", "Size (bytes)", "SHA-256", "Status", "Uploaded (UTC)", "Note"],
            "rows": [[e.evidence_number, e.original_filename, e.kind, e.detected_type, e.size_bytes, e.sha256, e.status,
                      e.uploaded_at.isoformat(timespec="seconds"), e.status_detail] for e in evs]}}

    if rtype == "case_summary":
        sections.append({"title": "Case", "paragraphs": [case.description or "(no description)", f"Status: {case.status}. Category: {case.category}.",
                                                         f"Investigator-supplied context: {case.context or '(none)'}"]})
        sections.append({"title": "Evidence coverage", "paragraphs": [
            f"{len(evs)} item(s): " + ", ".join(f"{sum(1 for e in evs if e.status == s)} {s}" for s in sorted({e.status for e in evs}))]})
        sections.append(_findings_section([f for f in fs if f.review_status == "verified"], evnum, "Findings verified by an investigator"))
        sections.append(_findings_section(unresolved, evnum, "Unresolved findings (not verified)"))
    elif rtype == "evidence_inventory":
        sections.append(inventory())
    elif rtype == "image_examination":
        obs = db.execute(select(Observation).where(Observation.case_id == case.id).order_by(Observation.evidence_id)).scalars().all()
        objs = db.execute(select(DetectedObject).where(DetectedObject.case_id == case.id)).scalars().all()
        for e in (x for x in evs if x.kind == "image"):
            mine = [o for o in obs if o.evidence_id == e.id]
            labels: dict[str, int] = {}
            for o in objs:
                if o.evidence_id == e.id:
                    labels[o.label] = labels.get(o.label, 0) + 1
            sections.append({"title": f"{e.evidence_number} - {e.original_filename}", "paragraphs": [f"SHA-256 {e.sha256}. Status: {e.status}."],
                             "table": {"columns": ["Kind", "Classification", "Observation", "Method"],
                                       "rows": [[o.kind, o.classification, o.text, o.method] for o in mine]
                                       + [["objects", "computed_result", ", ".join(f"{n} x {k}" for k, n in sorted(labels.items())) or "none above threshold", "object detector"]]}})
        sections.append(_findings_section([f for f in fs if f.category == "cross_image"], evnum, "Cross-image candidate relationships"))
    elif rtype in ("document_comparison", "contradictions"):
        cs = db.execute(select(Contradiction).where(Contradiction.case_id == case.id)).scalars().all()
        sections.append({"title": "Conflicting statements (both passages shown; neither is judged accurate)",
                         "paragraphs": [] if cs else ["None recorded."],
                         "table": {"columns": ["Kind", "Source A", "Passage A", "Source B", "Passage B", "Differs on", "Method"],
                                   "rows": [[c.kind, evnum.get(c.evidence_a_id), c.quote_a, evnum.get(c.evidence_b_id), c.quote_b,
                                             "; ".join(f"{d['slot']}: {d['a']} vs {d['b']}" for d in c.differing), c.method] for c in cs]}})
        if rtype == "document_comparison":
            docs = db.execute(select(Document).where(Document.case_id == case.id)).scalars().all()
            sections.append({"title": "Documents", "table": {"columns": ["Evidence", "Title", "Type", "Pages", "Extractive summary"],
                                                             "rows": [[evnum.get(d.evidence_id), d.title, d.doc_type, d.page_count, d.summary] for d in docs]}})
    elif rtype == "timeline":
        tl = db.execute(select(Timeline).where(Timeline.case_id == case.id).order_by(Timeline.created_at.desc())).scalars().first()
        events = db.execute(select(Event).where(Event.case_id == case.id).order_by(Event.start_utc)).scalars().all()
        sections.append({"title": "Events (normalized to UTC; original values preserved)", "table": {
            "columns": ["UTC", "Precision", "Kind", "Classification", "Original value", "Evidence", "Text", "Uncertainty"],
            "rows": [[e.start_utc.isoformat(timespec="minutes") if e.start_utc else "(unplaced)", e.precision, e.kind, e.classification,
                      e.original_value, evnum.get(e.evidence_id), e.title[:300], e.uncertainty] for e in events if e.kind != "evidence_acquisition"]}})
        if tl:
            sections.append({"title": "Conflicting time records", "paragraphs": [c["description"] for c in tl.conflicts] or ["None recorded."]})
            sections.append({"title": "Intervals with no documented event", "paragraphs":
                             [f"{g['from_utc']} to {g['to_utc']} ({g['minutes']} min). {g['description']}" for g in tl.gaps] or ["None above threshold."]})
            sections.append({"title": "Time expressions not placed on the timeline", "table": {
                "columns": ["Evidence", "Expression", "Reason", "Text"],
                "rows": [[evnum.get(u["evidence_id"]), u["expression"], u["reason"], u["text"]] for u in tl.unplaced[:300]]}})
    elif rtype == "evidence_relationships":
        nodes = {n.id: n for n in db.execute(select(GraphNode).where(GraphNode.case_id == case.id)).scalars()}
        edges = db.execute(select(GraphEdge).where(GraphEdge.case_id == case.id)).scalars().all()
        sections.append({"title": "Relationships", "paragraphs": ["Hypothetical relationships are candidates only. Object-label links carry no evidential weight."],
                         "table": {"columns": ["From", "Relation", "To", "Observed / hypothetical", "Verification", "Explanation", "Uncertainty", "Method"],
                                   "rows": [[nodes[e.source_id].label, e.relation, nodes[e.target_id].label, "hypothetical" if e.hypothetical else "observed",
                                             e.verification_status, e.explanation, e.uncertainty, e.method] for e in edges
                                            if e.source_id in nodes and e.target_id in nodes and nodes[e.source_id].type != "object_label"]}})
    elif rtype == "anomalies":
        an = db.execute(select(Anomaly).where(Anomaly.case_id == case.id).order_by(Anomaly.category)).scalars().all()
        sections.append({"title": "Data-quality anomalies", "paragraphs": ["Severity describes the data issue only. An anomaly is not an indication of wrongdoing."],
                         "table": {"columns": ["Category", "Data-quality severity", "Description", "Why flagged", "Benign explanations", "Uncertainty", "How to verify", "Evidence"],
                                   "rows": [[a.category, a.data_quality_severity, a.description, a.reason, "; ".join(a.benign_explanations), a.uncertainty,
                                             a.verification_procedure, ", ".join(evnum.get(x, "?") for x in a.evidence_ids)] for a in an]}})
    elif rtype == "hypothesis_review":
        for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id)).scalars():
            a = h.analysis or {}
            sections.append({"title": f"Theory ({h.origin}): {h.statement[:160]}",
                             "paragraphs": [f"Status: {h.status}."] + [f"Skeptic - {c['kind']}: {c['text']}" for c in (a.get("skeptic") or {}).get("challenges", [])]
                             + a.get("limitations", []),
                             "table": {"columns": ["Claim", "Status", "Matching passages", "Conflicting passages"],
                                       "rows": [[c["claim"], c["status"], " | ".join(f"{s['evidence_number']}: {s['quote'][:160]}" for s in c["support"]),
                                                 " | ".join(f"{s['evidence_number']}: {s['quote'][:160]}" for s in c["conflict"])] for c in a.get("claims", [])]}})
        if not sections:
            sections.append({"title": "Theories", "paragraphs": ["No theories recorded."]})
    elif rtype == "evidence_integrity":
        vault = Vault()
        rows = []
        for e in evs:
            if e.status == "quarantined":
                rows.append([e.evidence_number, e.original_filename, e.sha256, "quarantined - not verified", "n/a"])
                continue
            ok, actual = vault.verify_original(e.storage_key, e.sha256)
            rows.append([e.evidence_number, e.original_filename, e.sha256, "MATCH" if ok else f"MISMATCH ({actual})",
                         "intact" if verify_custody_chain(db, e.id)["ok"] else "BROKEN"])
        sections.append({"title": "Stored originals re-hashed at report time", "table": {
            "columns": ["Evidence", "File", "Recorded SHA-256", "Verification", "Custody chain"], "rows": rows}})
        sections.append(_findings_section([f for f in fs if "integrity" in f.title.lower()], evnum, "Preliminary image integrity flags"))
    elif rtype == "chain_of_custody":
        evs_c = db.execute(select(CustodyEvent).where(CustodyEvent.case_id == case.id).order_by(CustodyEvent.seq)).scalars().all()
        users = {u.id: u.email for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()}
        sections.append({"title": "Custody events (hash-chained per evidence item)", "table": {
            "columns": ["Evidence", "Time (UTC)", "Action", "Actor", "Evidence SHA-256", "Context", "Event hash"],
            "rows": [[evnum.get(c.evidence_id), c.at, c.action, users.get(c.actor, c.actor), c.evidence_sha256[:16] + "...",
                      json.dumps(c.context)[:300], c.hash[:16] + "..."] for c in evs_c]}})
        sections.append({"title": "Chain verification", "paragraphs": [
            f"{e.evidence_number}: {'intact' if verify_custody_chain(db, e.id)['ok'] else 'BROKEN'}" for e in evs]})
    elif rtype == "methodology":
        ex = db.execute(select(ModelExecution).where(ModelExecution.case_id == case.id)).scalars().all()
        agg: dict[tuple, list[int]] = {}
        for m in ex:
            agg.setdefault((m.task, m.model_name, m.model_version), []).append(m.duration_ms)
        sections.append({"title": "Models and engines invoked for this case", "table": {
            "columns": ["Task", "Model / engine", "Version", "Invocations", "Median ms"],
            "rows": [[k[0], k[1], k[2], len(v), sorted(v)[len(v) // 2]] for k, v in sorted(agg.items())]}})
        sections.append({"title": "Methods", "paragraphs": [
            "Object detection: YOLOX-tiny (COCO, Apache-2.0) via ONNX Runtime, whole image plus overlapping tiles.",
            "OCR: Tesseract, whole image plus overlapping 2x-upscaled tiles; lines below the confidence floor are discarded.",
            "Retrieval: BM25 + hashed n-gram vectors fused by reciprocal rank; answers quote passages verbatim.",
            "Contradictions: similar sentences (TF-IDF cosine) with different values in the same slot (time/date/count/colour/amount).",
            "Anomalies: deterministic reconciliation rules; modified z-score (MAD) with Tukey fences; Isolation Forest for wide tables.",
            "Timeline: pattern-based temporal extraction; original strings preserved; assumptions recorded per event.",
            "Verification: every citation is checked for same-case evidence, passage ownership, verbatim quotation and locator bounds.",
            "No language model was used unless listed in the table above."]})
    if rtype not in ("case_summary",):
        sections.append(_findings_section(unresolved, evnum, "Unresolved findings (all categories)"))
    sections.append({"title": "Known limitations", "paragraphs": LIMITATIONS})
    return {"header": header, "sections": sections}


def create_report(db: Session, case: Case, rtype: str, author: User) -> Report:
    content = build_content(db, case, rtype, author)
    digest = hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()
    r = Report(org_id=case.org_id, case_id=case.id, type=rtype, title=content["header"]["title"], author_id=author.id,
               content=content, content_sha256=digest)
    db.add(r)
    db.flush()
    return r
