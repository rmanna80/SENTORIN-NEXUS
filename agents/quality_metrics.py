"""Case quality metrics: how well is the analysis serving this investigation?

Two kinds of number, never mixed:

* **Measured from this case's own records** (returned here): how much of the evidence was analysed, whether every
  finding's citations still resolve, how investigators judged the findings they reviewed, and how long review took.
* **Needs known answers** (returned as ``requires_ground_truth``): recall of valid links, recall of contradictions
  and source-dependency accuracy can only be measured against a case whose answers are known. Those are produced
  by ``evaluations/run.py`` on a benchmark case, not on live casework.

Deliberately absent: arrests, charges, convictions or anything about a person. Those reward wrong associations and
confirmation bias; nothing in this module can be used to score people or investigators' outcomes.
"""
from __future__ import annotations

import statistics

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.anomaly_analyst import source_groups
from agents.verification_analyst import check_citation
from nexus_core.models import Citation, Evidence, Finding, ReviewRecord

ANALYSED = ("completed", "requires_review")
ACCEPTED = ("verified", "partially_verified")
JUDGED = ("verified", "partially_verified", "rejected", "inconclusive")
CONNECTION_SOURCES = ("cross_image", "shared_text")


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def case_metrics(db: Session, case_id: str) -> dict:
    evs = db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars().all()
    originals = [e for e in evs if not e.duplicate_of_id]
    analysed = [e for e in originals if e.status in ANALYSED]
    by_status: dict[str, int] = {}
    for e in originals:
        by_status[e.status] = by_status.get(e.status, 0) + 1

    fs = db.execute(select(Finding).where(Finding.case_id == case_id, Finding.review_status != "superseded")).scalars().all()
    cits = db.execute(select(Citation).where(Citation.case_id == case_id, Citation.owner_type == "finding",
                                             Citation.owner_id.in_([f.id for f in fs] or [""]))).scalars().all()
    valid = sum(1 for c in cits if check_citation(db, case_id, {"evidence_id": c.evidence_id, "passage_id": c.passage_id,
                                                                 "quote": c.quote, "locator": c.locator}).ok)
    cited_ids = {c.evidence_id for c in cits}
    uncited = [f for f in fs if not f.citations]

    judged = [f for f in fs if f.review_status in JUDGED]
    accepted = [f for f in judged if f.review_status in ACCEPTED]
    conn = [f for f in judged if f.source_type in CONNECTION_SOURCES]
    conn_rejected = [f for f in conn if f.review_status == "rejected"]
    conn_accepted = [f for f in conn if f.review_status in ACCEPTED]

    created = {f.id: f.created_at for f in fs}
    first_ok: dict[str, float] = {}
    for r in db.execute(select(ReviewRecord).where(ReviewRecord.case_id == case_id, ReviewRecord.to_status.in_(ACCEPTED))
                        .order_by(ReviewRecord.created_at)).scalars():
        if r.finding_id in created and r.finding_id not in first_ok:
            first_ok[r.finding_id] = max(0.0, (r.created_at - created[r.finding_id]).total_seconds())
    first_upload = min((e.uploaded_at for e in evs), default=None)
    first_verified_at = None
    if first_ok:
        first_verified_at = min(created[i].timestamp() + s for i, s in first_ok.items())

    groups = source_groups(db, case_id, evs)
    grouped = {i for g in groups for i in g["evidence_ids"]}
    documents = {c.evidence_id for c in cits if c.passage_id} | grouped

    return {
        "evidence_review_coverage": {
            "value": _rate(len(analysed), len(originals)), "analysed": len(analysed), "items": len(originals), "by_status": by_status,
            "exact_duplicates_analysed_through_original": len(evs) - len(originals),
            "items_cited_by_a_finding": len(cited_ids & {e.id for e in originals}),
            "meaning": "share of evidence items the analysis actually examined; failed and quarantined items are outside every finding"},
        "citation_accuracy": {
            "value": _rate(valid, len(cits)), "valid": valid, "citations": len(cits),
            "meaning": "citations that still resolve to the quoted passage, region or frame on re-check. It proves the source exists "
                       "and says what is quoted, not that the finding's interpretation is right - that is the reviewer's judgement"},
        "unsupported_claim_rate": {
            "value": _rate(len(uncited), len(fs)), "findings_without_citation": len(uncited), "findings": len(fs),
            "meaning": "findings presented with no evidence reference (the verification gate is designed to keep this at zero)"},
        "investigator_acceptance_rate": {
            "value": _rate(len(accepted), len(judged)), "accepted": len(accepted), "reviewed": len(judged), "awaiting_review": len(fs) - len(judged),
            "by_outcome": {s: sum(1 for f in judged if f.review_status == s) for s in JUDGED},
            "meaning": "of the findings a person has reviewed, the share marked verified or partially verified"},
        "time_to_verified_finding": {
            "median_seconds_from_finding_to_verification": round(statistics.median(first_ok.values()), 1) if first_ok else None,
            "seconds_from_first_upload_to_first_verified_finding":
                round(first_verified_at - first_upload.timestamp(), 1) if first_verified_at and first_upload else None,
            "verified_findings": len(first_ok),
            "meaning": "elapsed time on this system's clock. It is not a measure of time saved: that needs a comparison with "
                       "the same work done without the system"},
        "connection_precision_reviewed": {
            "value": _rate(len(conn_accepted), len(conn)), "accepted": len(conn_accepted), "reviewed": len(conn),
            "meaning": "of the surfaced links a person has reviewed, the share accepted"},
        "false_association_rate_reviewed": {
            "value": _rate(len(conn_rejected), len(conn)), "rejected": len(conn_rejected), "reviewed": len(conn),
            "meaning": "of the surfaced links a person has reviewed, the share rejected as wrong"},
        "source_independence": {
            "dependency_groups": len(groups), "items_in_groups": len(grouped),
            "independent_document_sources": len({i for i in documents if i not in grouped}) + len(groups) if documents else 0,
            "groups": [{"evidence_ids": g["evidence_ids"], "basis": g["basis"]} for g in groups],
            "meaning": "documents that share wording, are copies, or say they rely on one another count as one source"},
        "requires_ground_truth": {
            "metrics": ["connection_recall", "contradiction_recall", "source_dependency_accuracy"],
            "meaning": "cannot be known on live casework because the complete set of true links and conflicts is unknown; "
                       "measured on benchmark cases by evaluations/run.py"},
        "not_measured_by_design": ["arrests", "charges", "convictions", "any score about a person"],
    }
