"""Agent 9 - Verification Analyst.

Every finding and every assistant answer passes through here before it is stored or
shown. A citation is valid only if:
  1. the evidence item exists in the SAME case and is not quarantined,
  2. the cited passage (if any) belongs to that evidence item,
  3. the quoted text is present verbatim (whitespace-insensitive) in the cited source,
  4. locators are inside the source's bounds (page count, image dimensions, duration).
A factual claim with no valid citation is rejected as unsupported.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from engines.retrieval.search import stems
from nexus_core.models import Document, DocumentPage, DocumentPassage, Evidence, EvidenceMetadata

_WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    return _WS.sub(" ", s).strip().lower()


@dataclass
class CitationCheck:
    ok: bool
    problems: list[str] = field(default_factory=list)


def check_citation(db: Session, case_id: str, cit: dict) -> CitationCheck:
    problems: list[str] = []
    ev = db.get(Evidence, cit.get("evidence_id") or "")
    if ev is None or ev.case_id != case_id:
        return CitationCheck(False, ["evidence item does not exist in this case"])
    if ev.status == "quarantined":
        return CitationCheck(False, ["evidence item is quarantined"])
    quote = cit.get("quote") or ""
    loc = cit.get("locator") or {}
    passage = None
    if cit.get("passage_id"):
        passage = db.get(DocumentPassage, cit["passage_id"])
        if passage is None or passage.case_id != case_id or passage.evidence_id != ev.id:
            problems.append("cited passage does not belong to the cited evidence item")
            passage = None
    if quote:
        haystacks = []
        if passage is not None:
            haystacks.append(passage.text)
        elif loc.get("page") is not None:
            haystacks += list(db.execute(select(DocumentPage.text).where(DocumentPage.evidence_id == ev.id,
                                                                         DocumentPage.page_number == loc["page"])).scalars())
        elif not loc.get("metadata") and not loc.get("record"):
            haystacks += list(db.execute(select(DocumentPassage.text).where(DocumentPassage.evidence_id == ev.id)).scalars())
        if haystacks and not any(_norm(quote) in _norm(h) for h in haystacks):
            problems.append("quoted text is not present in the cited source")
        if not haystacks and not loc.get("metadata") and not loc.get("record") and not loc.get("bbox"):
            problems.append("quotation has no locatable source text")
    if loc.get("page") is not None:
        doc = db.execute(select(Document).where(Document.evidence_id == ev.id)).scalar_one_or_none()
        if doc is not None and not 1 <= int(loc["page"]) <= max(1, doc.page_count):
            problems.append(f"page {loc['page']} is outside the document ({doc.page_count} pages)")
    if loc.get("bbox") and ev.kind == "image":
        md = db.execute(select(EvidenceMetadata).where(EvidenceMetadata.evidence_id == ev.id, EvidenceMetadata.source == "exif")).scalars().first()
        b = loc["bbox"]
        if md and (b["x"] < 0 or b["y"] < 0 or b["x"] + b["w"] > md.data.get("width", 0) + 2 or b["y"] + b["h"] > md.data.get("height", 0) + 2):
            problems.append("image region lies outside the image bounds")
    if loc.get("t_start") is not None and ev.kind in ("audio", "video"):
        md = db.execute(select(EvidenceMetadata).where(EvidenceMetadata.evidence_id == ev.id, EvidenceMetadata.source == "ffprobe")).scalars().first()
        dur = (md.data.get("duration_s") if md else None)
        if dur and float(loc["t_start"]) > dur + 1:
            problems.append("timestamp is beyond the end of the recording")
    return CitationCheck(not problems, problems)


def verify_finding_payload(db: Session, case_id: str, citations: list[dict]) -> dict:
    """Returns a verification report. ``accepted`` is False when no supporting citation survives."""
    results = []
    for c in citations:
        chk = check_citation(db, case_id, c)
        results.append({"evidence_id": c.get("evidence_id"), "passage_id": c.get("passage_id"), "ok": chk.ok, "problems": chk.problems})
    valid_support = [r for r, c in zip(results, citations, strict=True) if r["ok"] and c.get("stance", "supports") != "context"]
    return {"accepted": bool(valid_support) and all(r["ok"] for r in results), "citations_checked": len(results),
            "citations_valid": sum(r["ok"] for r in results), "results": results, "method": "citation-verification-v1"}


def claim_supported(claim: str, quotes: list[str], threshold: float = 0.6) -> tuple[bool, float]:
    """Lexical support test for model-written sentences: the share of the claim's content
    stems that occur in the cited quotations. Conservative by construction - it can reject
    true paraphrases, and it cannot detect a claim that reuses the right words wrongly, which
    is why human review remains mandatory."""
    c = set(stems(claim))
    if not c:
        return True, 1.0
    q = set(stems(" ".join(quotes)))
    cov = len(c & q) / len(c)
    return cov >= threshold, round(cov, 3)
