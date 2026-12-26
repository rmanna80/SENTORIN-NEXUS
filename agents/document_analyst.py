"""Agent 3 - Document Analyst: parsing, passage-level provenance, classification, extraction."""
from __future__ import annotations

from sqlalchemy.orm import Session

from agents.common import add_passage, observe
from engines.documents import email as em
from engines.documents import extract as dx
from engines.documents import parse as dp
from engines.documents import parse as dparse
from engines.metadata.extract import docx_metadata, pdf_metadata
from engines.metadata.filetype import T
from engines.records import interview_record as ir
from nexus_core.config import get_settings
from nexus_core.models import Case, Document, DocumentPage, Evidence, EvidenceMetadata
from nexus_core.storage import Vault


def process_document(db: Session, vault: Vault, ev: Evidence, job_id: str | None = None) -> dict:
    s = get_settings()
    ext = T[ev.detected_type].extensions[0]
    tmp = vault.materialize(ev.storage_key, suffix=ext)
    review: list[str] = []
    record = None
    try:
        record = ir.load(tmp) if ev.detected_type == "json" else None
        if record is not None:
            case = db.get(Case, ev.case_id)
            verdict = ir.check(record, case_id=ev.case_id, case_is_synthetic=bool(case and case.is_synthetic))
            if verdict.refuse:                           # cannot happen for a file that came through upload; a record is never half-read
                raise ValueError("; ".join(verdict.refuse))
            review += verdict.review
            parsed = dp.Parsed(ir.title(record), [dp.Page(1, ir.render(record), ir.METHOD)])
        else:
            parsed = dp.parse(tmp, ev.detected_type, s.ocr_lang, display_name=ev.original_filename)
        if ev.detected_type == "pdf":
            db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="pdf", data=pdf_metadata(tmp)))
        elif ev.detected_type == "docx":
            db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="docx", data=docx_metadata(tmp)))
    finally:
        tmp.unlink(missing_ok=True)

    full_text = "\n\n".join(p.text for p in parsed.pages)
    doc_type, scores = dx.classify_document(full_text, ev.original_filename)
    if record is not None:
        doc_type, scores = "interview_record", {}
        data = ir.stored(record)
        db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source=ir.METADATA_SOURCE, data=data))
        observe(db, ev, kind="interview_record", classification="extracted_metadata", method=ir.METHOD,
                text=f"ARGUS interview record for session {data['session']['id']}: {len(data['prompts'])} prompt(s), {len(data['notes'])} note(s), "
                     f"protocol '{data['session']['protocol'] or 'not named'}'. It holds no pulse, face or voice measurement, and nothing in it is scored.",
                data={"sealed": data["sealed"], "prompts": len(data["prompts"]), "notes": len(data["notes"]), "source": data["session"]["source"]})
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
        mail = em.parse(page.text) if page.number == 1 and ev.detected_type in ("txt", "md", "eml") else None
        if mail is not None:
            db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="email", data={
                "from": list(mail.sender), "to": [list(x) for x in mail.recipients], "cc": [list(x) for x in mail.cc],
                "subject": mail.subject, "date_raw": mail.date_raw, "date_iso": mail.date_iso}))
            observe(db, ev, kind="email_message", classification="extracted_metadata", method="email-header-parser-v1",
                    text=f"E-mail from {mail.sender[0] or mail.sender[1]} to {', '.join(n or a for n, a in mail.recipients) or 'unknown'}"
                         f"{': ' + mail.subject if mail.subject else ''} ({mail.date_raw or 'no date header'}).",
                    data={"quoted_blocks": len(mail.quoted_spans)})
        prose, _, embedded = page.text.partition(dparse.TABLE_MARK) if (page.tables and not structured) else (page.text, "", "")
        units = ([(None, None, ln, 0) for ln in page.text.split("\n") if ln.strip()] if structured
                 else [(s, e, t, None) for s, e, t in dp.split_passages(prose)])
        k = 0
        for ln in (dparse.TABLE_MARK.strip() + embedded).split("\n") if embedded else []:      # rows of tables found inside the page
            if ln.startswith("[table "):
                k += 1
            if ln.strip():
                units.append((None, None, ln, k))
        for start, end, text, table in units:
            add_passage(db, ev, text, source_kind="document", method=page.method, ordinal=ordinal, page_number=page.number,
                        char_start=start, char_end=end,
                        locator={"page": page.number, **({"row_record": True} if table is not None else {}), **({"table": table} if table else {}),
                                 **({"email_part": em.part_of(mail, start, end)} if mail is not None else {})})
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
