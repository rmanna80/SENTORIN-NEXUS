"""Structured finding records: creation (after verification), revision history, supersession.

Findings are never silently replaced. A re-run that reproduces a finding leaves it
untouched; a re-run that changes it appends a revision; a re-run that no longer
reproduces it marks it *superseded* with the reason, and it stays in the record.
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from agents.verification_analyst import verify_finding_payload
from nexus_core.models import (
    Anomaly,
    Citation,
    Contradiction,
    DocumentPassage,
    Evidence,
    ExtractedEntity,
    Finding,
    Timeline,
)

AUTO_SOURCES = ("contradiction", "anomaly", "cross_image", "timeline", "shared_text")


def fingerprint(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def upsert_finding(db: Session, *, org_id: str, case_id: str, fp: str, title: str, description: str, category: str,
                   classification: str, source_type: str, source_id: str | None, method: str, citations: list[dict],
                   alternatives: list[str], uncertainty: str, verification_procedure: str, model_version: str = "",
                   actor: str = "service:nexus-worker") -> tuple[Finding | None, dict]:
    report = verify_finding_payload(db, case_id, citations)
    if not report["accepted"]:
        return None, report  # rejected by the Verification Analyst: nothing is stored as a finding
    f = db.execute(select(Finding).where(Finding.case_id == case_id, Finding.fingerprint == fp)).scalar_one_or_none()
    payload = dict(title=title[:500], description=description, category=category, classification=classification,
                   extraction_method=method, model_version=model_version, alternative_explanations=alternatives,
                   uncertainty=uncertainty, verification_procedure=verification_procedure)
    if f is None:
        n = (db.execute(select(func.max(Finding.number)).where(Finding.case_id == case_id)).scalar() or 0) + 1
        f = Finding(org_id=org_id, case_id=case_id, number=n, fingerprint=fp, source_type=source_type, source_id=source_id,
                    verification_report=report, **payload)
        db.add(f)
        db.flush()
        _write_citations(db, f, citations)
        return f, report
    # Never overwrite an investigator's work: fields a person corrected stay as corrected, and a
    # verified finding keeps its investigator-verified classification.
    locked = {k for r in f.revision_history if not str(r.get("by", "")).startswith("service:") for k in r.get("changes", {})}
    if f.review_status in ("verified", "partially_verified"):
        locked.add("classification")
    payload = {k: v for k, v in payload.items() if k not in locked}
    changed = {k: [getattr(f, k), v] for k, v in payload.items() if getattr(f, k) != v}
    if f.review_status == "superseded" and f.source_type in AUTO_SOURCES:
        changed["review_status"] = ["superseded", "new"]
        f.review_status = "new"
    if changed:
        f.revision_history = [*f.revision_history, {"revision": f.revision, "at": datetime.now(UTC).isoformat(), "by": actor,
                                                    "changes": {k: v[0] for k, v in changed.items()}, "reason": "re-analysis"}]
        f.revision += 1
        for k, v in payload.items():
            setattr(f, k, v)
        db.execute(delete(Citation).where(Citation.owner_type == "finding", Citation.owner_id == f.id))
        _write_citations(db, f, citations)
    f.verification_report = report
    f.affected_by_evidence = []
    return f, report


def _write_citations(db: Session, f: Finding, citations: list[dict]) -> None:
    for c in citations:
        db.add(Citation(org_id=f.org_id, case_id=f.case_id, owner_type="finding", owner_id=f.id, evidence_id=c["evidence_id"],
                        stance=c.get("stance", "supports"), passage_id=c.get("passage_id"), locator=c.get("locator") or {},
                        quote=c.get("quote", ""), extraction_method=c.get("method", ""), validated=True))
    db.flush()
    db.expire(f, ["citations"])


def supersede_missing(db: Session, case_id: str, current_fps: set[str], sources: tuple[str, ...] = AUTO_SOURCES) -> int:
    n = 0
    for f in db.execute(select(Finding).where(Finding.case_id == case_id, Finding.source_type.in_(sources),
                                              Finding.review_status != "superseded")).scalars():
        if f.fingerprint in current_fps:
            continue
        f.revision_history = [*f.revision_history, {
            "revision": f.revision, "at": datetime.now(UTC).isoformat(), "by": "service:nexus-worker",
            "changes": {"review_status": f.review_status},
            "reason": "not reproduced by the latest analysis run (evidence added, corrected or reprocessed)"}]
        f.revision += 1
        f.review_status = "superseded"
        n += 1
    return n


# ----------------------------------------------------------------------------- generation

def _pcit(p: DocumentPassage, quote: str, stance: str = "supports") -> dict:
    return {"evidence_id": p.evidence_id, "passage_id": p.id, "quote": quote, "stance": stance, "method": p.extraction_method,
            "locator": {"page": p.page_number, **{k: v for k, v in (p.locator or {}).items() if k in ("bbox", "t_start", "t_end", "frame_id")}}}


def generate_findings(db: Session, case_id: str, cross_image: dict | None = None) -> dict:
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
    if not evs:
        return {"created_or_kept": 0, "rejected": 0, "superseded": 0}
    org_id = next(iter(evs.values())).org_id
    passages = {p.id: p for p in db.execute(select(DocumentPassage).where(DocumentPassage.case_id == case_id)).scalars()}
    current: set[str] = set()
    rejected: list[dict] = []

    def put(**kw) -> None:
        f, report = upsert_finding(db, org_id=org_id, case_id=case_id, **kw)
        if f is None:
            rejected.append({"title": kw["title"], "report": report})
        else:
            current.add(kw["fp"])

    def num(eid: str) -> str:
        return evs[eid].evidence_number if eid in evs else "?"

    for c in db.execute(select(Contradiction).where(Contradiction.case_id == case_id)).scalars():
        pa, pb = passages.get(c.passage_a_id), passages.get(c.passage_b_id)
        if pa is None or pb is None:
            continue
        slots = ", ".join(sorted({d["slot"] for d in c.differing}))
        put(fp=fingerprint("contradiction", c.fingerprint), source_type="contradiction", source_id=c.id,
            title=f"Conflicting statements ({slots}): {num(c.evidence_a_id)} vs {num(c.evidence_b_id)}",
            description=c.explanation, category="contradiction", classification="contradicted_claim", method=c.method,
            citations=[_pcit(pa, c.quote_a), _pcit(pb, c.quote_b)],
            alternatives=["the statements describe different moments or different objects", "one source estimated or rounded",
                          "a transcription, OCR or data-entry error in either source", "honest differences in perception or recall"],
            uncertainty="Flagged because the two sentences are worded alike but give different values. They may not be about the same thing.",
            verification_procedure="Read both passages in context. If they do describe the same matter, seek an independent record (logs, device data, a third account).")
    for a in db.execute(select(Anomaly).where(Anomaly.case_id == case_id)).scalars():
        cits = []
        for loc in a.locators or []:
            p = passages.get(loc.get("passage_id") or "")
            if p is not None:
                cits.append(_pcit(p, p.text[:300] if loc.get("quote") else ""))
            elif loc.get("evidence_id") in evs:
                cits.append({"evidence_id": loc["evidence_id"], "quote": loc.get("quote", "") if loc.get("page") else "",
                             "locator": {k: v for k, v in loc.items() if k in ("page", "row", "column", "metadata")}, "method": a.method})
        if not cits:
            cits = [{"evidence_id": eid, "quote": "", "locator": {"record": "evidence"}, "method": a.method} for eid in a.evidence_ids if eid in evs]
        cat = {"missing_referenced_file": "missing_evidence", "missing_attachment": "missing_evidence",
               "inventory_item_not_uploaded": "missing_evidence",
               "shared_source_dependency": "source_dependency",
               **{k: "record_pattern" for k in ("amounts_just_below_limit", "duplicate_record_identifier", "shared_account", "shared_phone",
                                                "creator_also_approver", "calls_before_entries", "document_record_mismatch")}}.get(a.category, "data_quality_anomaly")
        put(fp=fingerprint("anomaly", a.fingerprint), source_type="anomaly", source_id=a.id,
            title=("Shared source dependency: " if cat == "source_dependency" else "") + a.description[:200],
            description=f"{a.description} Reason flagged: {a.reason}. Data-quality severity: {a.data_quality_severity}.",
            category=cat, classification="computed_result", method=a.method, citations=cits,
            alternatives=a.benign_explanations, uncertainty=a.uncertainty, verification_procedure=a.verification_procedure)
    tl = db.execute(select(Timeline).where(Timeline.case_id == case_id).order_by(Timeline.created_at.desc())).scalars().first()
    if tl is not None:
        for c in tl.conflicts:
            put(fp=fingerprint("timeline", c["type"], *sorted(c["evidence_ids"])), source_type="timeline", source_id=tl.id,
                title=f"Timeline discrepancy: {c['description'][:160]}", description=c["description"], category="timeline_discrepancy",
                classification="computed_result", method="timeline-rules-v1",
                citations=[{"evidence_id": eid, "quote": "", "locator": {"record": "timeline-event"}, "method": "timeline-rules-v1"} for eid in c["evidence_ids"]],
                alternatives=c.get("benign_explanations", []), uncertainty=f"Assumes time zone {tl.params.get('timezone_assumed')} where none is stated.",
                verification_procedure="Establish the device clock offset (compare the device clock against a reference) and confirm what the document's time refers to.")
    if cross_image:
        for r in cross_image.get("relations", []):
            if r["a"] not in evs or r["b"] not in evs:
                continue
            label = {"exact_pixels": "Pixel-identical images", "near_duplicate": "Near-duplicate photographs",
                     "same_scene_candidate": "Photographs that may show the same scene"}[r["relation"]]
            changes = f" {len(r['changed_regions'])} region(s) differ after alignment." if r["changed_regions"] else ""
            put(fp=fingerprint("cross_image", *sorted([r["a"], r["b"]]), r["relation"]), source_type="cross_image", source_id=None,
                title=f"{label}: {r['a_number']} and {r['b_number']}",
                description=(f"{label} (perceptual-hash distance {r['phash_distance']}, {r['orb_inliers']} geometrically consistent "
                             f"feature matches).{changes} Visual similarity is a candidate relationship, not proof that the same "
                             "object or place is shown."),
                category="cross_image", classification="possible_connection", method=cross_image["method"],
                citations=[{"evidence_id": r["a"], "quote": "", "locator": {"regions": r["changed_regions"][:6]}, "method": cross_image["method"]},
                           {"evidence_id": r["b"], "quote": "", "locator": {}, "method": cross_image["method"]}],
                alternatives=["two different places or objects that look alike", "the same scene photographed at different times",
                              "a re-saved or forwarded copy of one photograph"],
                uncertainty="Feature matching can link visually similar but unrelated scenes, especially with repetitive structures.",
                verification_procedure="Compare both originals side by side at full resolution; confirm with capture metadata and the photographer's log.")
        for s in cross_image.get("shared_text", []):
            occ = [o for o in s["occurrences"] if o["passage_id"] in passages]
            if len(occ) < 2:
                continue
            put(fp=fingerprint("shared_text", s["token"], *sorted(o["evidence_id"] for o in occ)), source_type="shared_text", source_id=None,
                title=f"Same marking '{s['token']}' read in {len(occ)} photographs",
                description=(f"OCR read the text '{s['token']}' in " + ", ".join(num(o["evidence_id"]) for o in occ) +
                             ". This is a candidate link between the photographs; OCR can misread characters."),
                category="cross_image", classification="possible_connection", method="ocr-shared-distinctive-token",
                citations=[_pcit(passages[o["passage_id"]], passages[o["passage_id"]].text) for o in occ],
                alternatives=["the same model or batch marking on different objects", "an OCR misread producing a coincidental match"],
                uncertainty="OCR confidence is an engine score, not a calibrated probability.",
                verification_procedure="Inspect each cited image region at full resolution and compare the marking character by character.")
    superseded = supersede_missing(db, case_id, current)
    db.flush()
    return {"created_or_kept": len(current), "rejected_by_verification": len(rejected), "rejected": rejected[:20], "superseded": superseded}


def mark_affected(db: Session, ev: Evidence) -> int:
    """After new evidence is processed, flag existing findings it could bear on:
    findings about missing items, and findings whose cited evidence shares a specific
    entity (identifier, file reference, exhibit reference, location) with the new item."""
    if not db.execute(select(func.count(Finding.id)).where(Finding.case_id == ev.case_id, Finding.review_status != "superseded")).scalar():
        return 0  # nothing to flag (e.g. bulk ingestion before the first analysis run)
    specific = ("identifier", "file_ref", "evidence_ref", "location", "attachment_ref")
    mine = {(e.type, e.normalized) for e in db.execute(select(ExtractedEntity).where(
        ExtractedEntity.evidence_id == ev.id, ExtractedEntity.type.in_(specific))).scalars()}
    sharing: set[str] = set()
    values = sorted({n for _, n in mine})[:500]
    if values:
        for e in db.execute(select(ExtractedEntity).where(ExtractedEntity.case_id == ev.case_id, ExtractedEntity.evidence_id != ev.id,
                                                          ExtractedEntity.type.in_(specific), ExtractedEntity.normalized.in_(values))).scalars():
            if (e.type, e.normalized) in mine:
                sharing.add(e.evidence_id)
    n = 0
    for f in db.execute(select(Finding).where(Finding.case_id == ev.case_id, Finding.review_status.notin_(("superseded",)))).scalars():
        cited = {c.evidence_id for c in f.citations}
        if ev.id in cited:
            continue
        if f.category == "missing_evidence" or cited & sharing or (f.category == "cross_image" and ev.kind == "image"):
            if ev.id not in (f.affected_by_evidence or []):
                f.affected_by_evidence = [*(f.affected_by_evidence or []), ev.id]
                n += 1
    return n
