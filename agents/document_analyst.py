"""Agent 3 - Document Analyst: parsing, passage-level provenance, classification, extraction."""
from __future__ import annotations

from sqlalchemy.orm import Session

from agents.common import add_passage, observe
from engines.documents import extract as dx
from engines.documents import parse as dp
from engines.metadata.extract import docx_metadata, pdf_metadata
from engines.metadata.filetype import T
from nexus_core.config import get_settings
from nexus_core.models import Document, DocumentPage, Evidence, EvidenceMetadata
from nexus_core.storage import Vault


def process_document(db: Session, vault: Vault, ev: Evidence, job_id: str | None = None) -> dict:
    s = get_settings()
    ext = T[ev.detected_type].extensions[0]
    tmp = vault.materialize(ev.storage_key, suffix=ext)
    review: list[str] = []
    try:
        parsed = dp.parse(tmp, ev.detected_type, s.ocr_lang, display_name=ev.original_filename)
        if ev.detected_type == "pdf":
            db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="pdf", data=pdf_metadata(tmp)))
        elif ev.detected_type == "docx":
            db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="docx", data=docx_metadata(tmp)))
    finally:
        tmp.unlink(missing_ok=True)

    full_text = "\n\n".join(p.text for p in parsed.pages)
    doc_type, scores = dx.classify_document(full_text, ev.original_filename)
    summary, method = dx.summarize(full_text)
    doc = Document(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, title=parsed.title[:500], doc_type=doc_type,
                   page_count=len(parsed.pages), summary=summary, summary_method=method)
    db.add(doc)
    db.flush()
    n_passages, ordinal, ocr_pages = 0, 0, 0
    for page in parsed.pages:
        db.add(DocumentPage(org_id=ev.org_id, case_id=ev.case_id, document_id=doc.id, evidence_id=ev.id,
                            page_number=page.number, text=page.text, extraction_method=page.method, tables=page.tables))
        ocr_pages += page.method.startswith("ocr")
        structured = ev.detected_type in ("csv", "xlsx")
        units = ([(None, None, ln) for ln in page.text.split("\n") if ln.strip()] if structured
                 else dp.split_passages(page.text))
        for start, end, text in units:
            add_passage(db, ev, text, source_kind="document", method=page.method, ordinal=ordinal, page_number=page.number,
                        char_start=start, char_end=end,
                        locator={"page": page.number, **({"row_record": True} if structured else {})})
            ordinal += 1
            n_passages += 1
    observe(db, ev, kind="document_profile", method="rule-classifier-v1+pymupdf/python-docx",
            text=f"Document classified as '{doc_type}' ({len(parsed.pages)} page(s), {n_passages} passage(s), {ocr_pages} page(s) via OCR).",
            data={"doc_type": doc_type, "rule_hits": scores, "pages": len(parsed.pages), "passages": n_passages,
                  "ocr_pages": ocr_pages, "tables": sum(len(p.tables) for p in parsed.pages)})
    for note in parsed.notes:
        observe(db, ev, kind="processing_limitation", classification="unknown", method="parser", text=note)
    if not n_passages:
        review.append("no text could be extracted from this document")
    if ocr_pages:
        review.append(f"{ocr_pages} page(s) were read by OCR and may contain recognition errors")
    return {"review": review, "doc_type": doc_type, "pages": len(parsed.pages), "passages": n_passages}
