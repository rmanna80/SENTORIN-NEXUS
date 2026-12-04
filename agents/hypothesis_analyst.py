"""Agent 7 (Hypothesis Analyst) and Agent 8 (Skeptic Analyst).

A hypothesis here is an interpretation of documented events. The analysis reports, per
claim, which passages lexically support it, which carry conflicting values, and what is
not supported by anything in the case. It produces no score about any person, and no
overall "likelihood" for the theory: support is shown as evidence, not as a number.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.verification_analyst import check_citation
from engines.documents.parse import split_sentences
from engines.reasoning.contradictions import claim_vs_passage
from engines.retrieval.search import search, stems
from nexus_core.models import (
    AudioSegment,
    Contradiction,
    DocumentPassage,
    Evidence,
    Hypothesis,
    Observation,
    Timeline,
)

METHOD = "hypothesis-review-v1"
SUPPORT_COVERAGE = 0.6
_CAUSAL = re.compile(r"\b(because|therefore|thus|hence|caused|led to|resulted in|as a result|in order to|so that|proves?|must have|obviously|clearly)\b", re.I)
_PERSON_JUDGEMENT = re.compile(r"\b(guilty|liar|lying|lied|criminal type|dangerous person|looks? (?:suspicious|guilty)|is the (?:killer|thief|perpetrator|offender))\b", re.I)


def _claims(statement: str) -> list[str]:
    out = []
    for s in split_sentences(statement):
        parts = re.split(r";\s+|,\s+(?:and|but|then)\s+|\s+and then\s+", s)
        out += [p.strip() for p in parts if len(stems(p)) >= 2]
    return out[:20]


def analyze_hypothesis(db: Session, h: Hypothesis) -> dict:
    case_id = h.case_id
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
    claims_out = []
    cited_evidence: set[str] = set()
    for claim in _claims(h.statement):
        hits = search(db, case_id, claim, limit=8, source_kinds=["document", "transcript", "image_ocr"])
        support, conflict = [], []
        for hit in hits:
            base = {"evidence_id": hit.evidence_id, "evidence_number": hit.evidence_number, "passage_id": hit.passage_id,
                    "page": hit.page_number, "locator": hit.locator, "quote": hit.text[:400], "source_kind": hit.source_kind}
            confl = claim_vs_passage(claim, hit.passage_id, hit.evidence_id, hit.text)
            if confl:
                sent, diffs, _ = confl[0]
                conflict.append({**base, "quote": sent.text, "differing": diffs})
            elif hit.coverage >= SUPPORT_COVERAGE:
                support.append({**base, "term_coverage": hit.coverage})
        for c in support + conflict:
            chk = check_citation(db, case_id, {"evidence_id": c["evidence_id"], "passage_id": c["passage_id"], "quote": c["quote"]})
            c["citation_valid"] = chk.ok
        support = [c for c in support if c["citation_valid"]][:5]
        conflict = [c for c in conflict if c["citation_valid"]][:5]
        cited_evidence |= {c["evidence_id"] for c in support + conflict}
        status = ("conflicting_evidence" if conflict and not support else "mixed" if conflict else
                  "lexically_supported" if support else "unsupported")
        claims_out.append({"claim": claim, "status": status, "support": support, "conflict": conflict,
                           "note": {"unsupported": "No passage in the case states this. It is an assumption until evidence is added.",
                                    "lexically_supported": "Passages using the same terms exist; an investigator must confirm they actually establish the claim.",
                                    "mixed": "Some passages match and others carry different values.",
                                    "conflicting_evidence": "The closest passages carry different values from the claim."}[status]})
    # evidence-supported alternatives: values in the record that differ from those the theory relies on
    alternatives = []
    for c in claims_out:
        for cf in c["conflict"]:
            for d in cf["differing"]:
                alternatives.append({"text": f"{cf['evidence_number']} records {d['slot']}"
                                             + (f" of '{d['subject']}'" if d.get("subject") else "")
                                             + f" as \"{d['b']}\" where the theory says \"{d['a']}\".",
                                     "evidence_id": cf["evidence_id"], "passage_id": cf["passage_id"], "quote": cf["quote"]})
    related = db.execute(select(Contradiction).where(Contradiction.case_id == case_id)).scalars().all()
    touching = [c for c in related if c.evidence_a_id in cited_evidence or c.evidence_b_id in cited_evidence]
    for c in touching[:10]:
        alternatives.append({"text": f"Sources this theory draws on disagree with each other: \"{c.quote_a[:140]}\" vs \"{c.quote_b[:140]}\".",
                             "evidence_id": c.evidence_a_id, "passage_id": c.passage_a_id, "quote": c.quote_a, "contradiction_id": c.id})
    result = {"method": METHOD, "analyzed_at": datetime.now(UTC).isoformat(), "claims": claims_out,
              "assumptions": [c["claim"] for c in claims_out if c["status"] == "unsupported"],
              "alternatives": alternatives, "summary": {s: sum(1 for c in claims_out if c["status"] == s) for s in
                                                        ("lexically_supported", "mixed", "conflicting_evidence", "unsupported")},
              "limitations": ["Support is established by shared vocabulary (term coverage >= 0.6), not by understanding. "
                              "A passage can share the claim's words without establishing it, and a true paraphrase can be missed.",
                              "No overall score is given for the theory."]}
    result["skeptic"] = skeptic_review(db, h, result, evs)
    if h.analysis:
        h.analysis_history = [*h.analysis_history, {"analyzed_at": h.analysis.get("analyzed_at"), "summary": h.analysis.get("summary"),
                                                    "skeptic_points": len((h.analysis.get("skeptic") or {}).get("challenges", []))}][-20:]
    h.analysis = result
    db.flush()
    return result


def skeptic_review(db: Session, h: Hypothesis, analysis: dict, evs: dict[str, Evidence]) -> dict:
    """Agent 8: actively look for reasons the hypothesis could be wrong or under-supported."""
    ch: list[dict] = []

    def add(kind: str, text: str, refs: list[str] | None = None) -> None:
        ch.append({"kind": kind, "text": text, "evidence_ids": sorted(set(refs or []))})

    claims = analysis["claims"]
    support_ev = [c["evidence_id"] for cl in claims for c in cl["support"]]
    conflict_ev = [c["evidence_id"] for cl in claims for c in cl["conflict"]]
    if conflict_ev:
        add("contradictory_evidence", f"{len(conflict_ev)} passage(s) carry values that differ from the theory. They must be explained, not set aside.", conflict_ev)
    unsupported = [c["claim"] for c in claims if c["status"] == "unsupported"]
    if unsupported:
        add("unsupported_assumption", "Nothing in the case states: " + " | ".join(f'"{u}"' for u in unsupported[:6]))
    if support_ev and len(set(support_ev)) == 1 and len(claims) > 1:
        add("single_source", f"All matching passages come from one item ({evs[support_ev[0]].evidence_number}). Independent corroboration is absent.", support_ev)
    if support_ev and not conflict_ev and len(claims) >= 2:
        add("confirmation_bias_check", "Only agreeing passages were found. Retrieval is driven by the theory's own wording, which favours agreement; "
            "search explicitly for records that would exist if the theory were false.")
    causal = _CAUSAL.findall(h.statement)
    if causal:
        add("causation_not_established", f"The theory uses causal or certainty language ({', '.join(sorted(set(w.lower() for w in causal)))}). "
            "Matching passages can show that things were reported together or in sequence; they do not by themselves show that one caused the other.")
    if _PERSON_JUDGEMENT.search(h.statement):
        add("out_of_scope_judgement", "The theory makes a judgement about a person's guilt or character. This system analyses evidence only and "
            "does not assess guilt, truthfulness or propensity; that part of the theory was not evaluated.")
    low_q = []
    used = set(support_ev)
    for ob in db.execute(select(Observation).where(Observation.case_id == h.case_id, Observation.kind.in_(("quality", "inconclusive", "processing_limitation", "audio_quality")))).scalars():
        if ob.evidence_id in used and (ob.kind != "quality" or ob.data.get("issues")) and (ob.kind != "audio_quality" or ob.data.get("issues")):
            low_q.append(ob.evidence_id)
    uncorrected = set(db.execute(select(AudioSegment.evidence_id).where(AudioSegment.case_id == h.case_id, AudioSegment.corrected_text.is_(None))).scalars())
    ocr_support = [c["evidence_id"] for cl in claims for c in cl["support"] if c["source_kind"] == "image_ocr"]
    if low_q:
        add("low_quality_evidence", "Support relies on items with recorded quality or processing limitations: "
            + ", ".join(sorted({evs[e].evidence_number for e in low_q})) + ".", low_q)
    if used & uncorrected:
        add("unverified_machine_transcript", "Support relies on machine transcripts that no investigator has corrected: "
            + ", ".join(sorted({evs[e].evidence_number for e in used & uncorrected})) + ".", list(used & uncorrected))
    if ocr_support:
        add("ocr_dependence", "Support relies on text read by OCR, which can misread characters: "
            + ", ".join(sorted({evs[e].evidence_number for e in ocr_support})) + ".", ocr_support)
    unprocessed = [e for e in evs.values() if e.status in ("failed", "uploaded", "processing", "analyzing", "validating")]
    if unprocessed:
        add("incomplete_processing", f"{len(unprocessed)} item(s) in the case are not processed and were not considered: "
            + ", ".join(e.evidence_number for e in unprocessed[:10]) + ".", [e.id for e in unprocessed])
    tl = db.execute(select(Timeline).where(Timeline.case_id == h.case_id).order_by(Timeline.created_at.desc())).scalars().first()
    if tl is not None:
        hit = [c for c in tl.conflicts if set(c["evidence_ids"]) & (used | set(conflict_ev))]
        if hit:
            add("timeline_conflict", f"{len(hit)} timestamp discrepancy(ies) involve items this theory draws on; times taken from them may be unreliable.",
                [e for c in hit for e in c["evidence_ids"]])
    row_support = db.execute(select(DocumentPassage.id).where(DocumentPassage.id.in_([c["passage_id"] for cl in claims for c in cl["support"]] or [""]))).scalars().all()
    if not ch and not row_support:
        add("no_basis", "No passage in the case matches the theory at all; it is currently unexamined speculation.")
    return {"method": "skeptic-rules-v1", "challenges": ch,
            "note": "The absence of a challenge here does not validate the theory."}
