"""Disclosure package: one zip that lets someone outside the system check what the case holds.

Contents: every original file (byte-identical, re-hashed on the way out), a hash manifest in `sha256sum -c` format,
the full custody log with its chain verification, every finding whatever its review status (including rejected
ones and those that cut against a recorded theory), recorded theories, tasks and the timeline.

The package is complete by design: there is no option to leave out findings or evidence that do not help a theory.
Quarantined files are listed in the manifest with their hash but their bytes are not included.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from engines import redaction as rd
from nexus_core.models import ActionItem, Case, CustodyEvent, DocumentPassage, Event, Evidence, Finding, Hypothesis, ProtectedDetail, User
from nexus_core.storage import Vault
from security.audit import verify_custody_chain

FORMAT = "nexus-disclosure-1"
README = """SENTORIN NEXUS - DISCLOSURE PACKAGE
Case {number}: {title}
Produced {at} by {by}
{draft}
WHAT THIS IS
  evidence/                 every original file held for this case, byte-for-byte as received
  manifest.sha256           one line per file: SHA-256 and path
  manifest.json             the same, with evidence numbers, sizes, acquisition details and status
  custody_log.json          every recorded custody event, with the hash chain and its verification result
  findings.json / .csv      EVERY finding the system holds for this case, whatever a reviewer decided,
                            with its citations, other explanations, and review notes
  theories.json             every recorded theory with the evidence found for and against each claim
  tasks.json                leads and tasks and their outcomes
  timeline.csv              dated entries with their source

HOW TO CHECK IT
  In this folder run:   sha256sum -c manifest.sha256        (macOS: shasum -a 256 -c manifest.sha256)
  Every line should say OK. The hashes were recorded when each file was first received.

WHAT TO KEEP IN MIND
  Findings are produced by software and are leads to check, not conclusions. "new" or "under_review"
  means no person has reviewed that finding. Nothing here assesses any person.
  {omitted}
"""


REDACTED_README = """
THIS IS A REDACTED COPY
  {n_terms} protected detail(s) were entered for this case by the case team. Every place one of them was found in
  text has been replaced with [REDACTED - category], or removed from the page in a PDF.
  evidence/ holds redacted COPIES, not originals. manifest.json gives, for each item, the SHA-256 of the original
  held by the agency and the SHA-256 of the copy released here. redaction_log.json says what was done to each item.

  {n_withheld} item(s) are WITHHELD from this copy and listed in redaction_log.json with the reason. Photographs,
  recordings, scanned pages and other files that software cannot check by reading are withheld{unchecked} until a
  person has reviewed and redacted them by hand. Withheld items are still listed in the manifest with their hash.

  Limits: redaction finds the exact details entered. It does not recognise a nickname, a description of a person,
  or a detail nobody entered. A person must read this copy before it is released.
  The custody log's hash chain cannot be recomputed from a redacted copy; its verification result is included.
"""
TEXT_TYPES = ("txt", "csv", "json")


def protected_details(db: Session, case: Case) -> list[ProtectedDetail]:
    return list(db.execute(select(ProtectedDetail).where(ProtectedDetail.case_id == case.id, ProtectedDetail.removed_at.is_(None))
                           .order_by(ProtectedDetail.created_at)).scalars())


def matcher_for(db: Session, case: Case) -> rd.Matcher:
    return rd.compile_terms([rd.Term(p.text, p.category) for p in protected_details(db, case)])


def _decode(data: bytes) -> str | None:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        if enc == "utf-16" and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _plan(e: Evidence) -> str:
    """What a redacted package does with this item: 'text' (redact in place), 'pdf', 'text_only' (release the text
    read from it instead of the file) or 'unchecked' (cannot be checked by reading)."""
    if e.detected_type in TEXT_TYPES:
        return "text"
    if e.detected_type == "pdf":
        return "pdf"
    return "text_only" if e.kind in ("document", "data") else "unchecked"


def _stored_text(db: Session, e: Evidence) -> list[DocumentPassage]:
    return list(db.execute(select(DocumentPassage).where(DocumentPassage.evidence_id == e.id)
                           .order_by(DocumentPassage.page_number, DocumentPassage.ordinal)).scalars())


def _redacted_copy(db: Session, e: Evidence, data: bytes, m: rd.Matcher, include_unchecked: bool) -> dict:
    """Returns {'data': bytes|None, 'suffix': str, 'action': str, 'places': {category: n}, 'reason': str}."""
    plan = _plan(e)
    if plan == "text":
        text = _decode(data)
        if text is None:
            return {"data": None, "suffix": "", "action": "withheld", "places": {}, "reason": "the file could not be read as text"}
        new, counts = rd.redact_text(text, m)
        return {"data": new.encode() if counts else data, "suffix": "", "action": "redacted" if counts else "unchanged", "places": dict(counts), "reason": ""}
    if plan == "pdf":
        r = rd.redact_pdf(data, m)
        if r.data is None:
            return {"data": None, "suffix": "", "action": "withheld", "places": dict(r.counts), "reason": r.reason}
        return {"data": r.data, "suffix": "", "action": "redacted" if r.counts else "rewritten", "places": dict(r.counts),
                "reason": "" if r.counts else "no protected detail found; saved again without document properties, comments or attachments"}
    if plan == "text_only":
        ps = _stored_text(db, e)
        if not ps:
            return {"data": None, "suffix": "", "action": "withheld", "places": {}, "reason": "no text could be read from this file, so it cannot be checked"}
        body, counts = rd.redact_text("\n\n".join(p.text for p in ps), m)
        head = f"TEXT READ FROM {e.evidence_number} BY SOFTWARE. This is not the original file; layout, formatting and anything that is not text are absent.\n\n"
        return {"data": (head + body).encode(), "suffix": ".extracted.txt", "action": "text_only", "places": dict(counts),
                "reason": f"a {e.detected_type or e.kind} file cannot be redacted in place; the text read from it is released instead"}
    if include_unchecked:
        return {"data": data, "suffix": "", "action": "included_unchecked", "places": {},
                "reason": f"a {e.kind} file cannot be checked by reading; INCLUDED UNREDACTED at the request of the person who produced this copy"}
    return {"data": None, "suffix": "", "action": "withheld", "places": {}, "reason": f"a {e.kind} file cannot be checked by reading; it needs review and redaction by hand"}


def preview(db: Session, case: Case) -> dict:
    """What a redacted package would do, from text already stored (no files are opened)."""
    m = matcher_for(db, case)
    evs = db.execute(select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.evidence_number)).scalars().all()
    hits: dict[str, int] = {}
    for p in db.execute(select(DocumentPassage).where(DocumentPassage.case_id == case.id)).scalars():
        n = m.count(p.text)
        if n:
            hits[p.evidence_id] = hits.get(p.evidence_id, 0) + n
    items = []
    for e in evs:
        plan = "quarantined" if e.status == "quarantined" else _plan(e)
        items.append({"evidence_id": e.id, "evidence_number": e.evidence_number, "filename": e.original_filename, "kind": e.kind, "plan": plan,
                      "places_in_stored_text": hits.get(e.id, 0), "filename_matches": bool(m.count(e.original_filename))})
    fs = db.execute(select(Finding).where(Finding.case_id == case.id)).scalars().all()
    return {"protected_details": len(m.patterns), "items": items,
            "totals": {"items": len(evs), "with_matches": sum(1 for i in items if i["places_in_stored_text"]),
                       "withheld_unless_included": sum(1 for i in items if i["plan"] == "unchecked"),
                       "released_as_text_only": sum(1 for i in items if i["plan"] == "text_only"),
                       "findings_with_matches": sum(1 for f in fs if m.count(f.title + " " + f.description))},
            "note": "Counts come from the text software has read. A photograph, recording or scanned page may show or say a protected detail "
                    "that was not read; those items are withheld from a redacted copy unless you choose to include them unchecked."}


def _left(name: str, text: str, m: rd.Matcher) -> int:
    """Protected details still readable in a record about to be written (the [REDACTED - ...] marks themselves do not count)."""
    if name.endswith(".json"):
        text = json.dumps(json.loads(text), ensure_ascii=False)
    return m.count(re.sub(r"\[REDACTED - [a-z ]+\]", " ", text))


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:120] or "file"


def estimate(db: Session, case: Case) -> dict:
    evs = db.execute(select(Evidence).where(Evidence.case_id == case.id)).scalars().all()
    return {"files": len(evs), "bytes": sum(e.size_bytes for e in evs), "quarantined": sum(1 for e in evs if e.status == "quarantined")}


def build(db: Session, case: Case, user: User, include_originals: bool = True, out: Path | None = None,
          redact: bool = False, include_unchecked: bool = False) -> tuple[bytes | None, dict]:
    """Writes the package to `out` (a file on disk, so its size is limited by disk space and not by memory) and returns
    (None, summary); without `out` it is built in memory and returned as bytes. One original is held in memory at a
    time either way. Raises ValueError if a stored file no longer matches its recorded hash."""
    vault = Vault()
    evs = db.execute(select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.evidence_number)).scalars().all()
    evnum = {e.id: e.evidence_number for e in evs}
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.org_id == case.org_id)).scalars()}
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    buf = io.BytesIO()
    manifest, lines, omitted = [], [], []
    m = matcher_for(db, case) if redact else rd.Matcher()
    if redact and not m:
        raise ValueError("no protected details have been entered for this case, so there is nothing to redact")
    rlog: list[dict] = []
    red = (lambda v: rd.redact_value(v, m)) if redact else (lambda v: v)
    with zipfile.ZipFile(out if out is not None else buf, "w", zipfile.ZIP_DEFLATED) as z:
        for e in evs:
            path = f"evidence/{e.evidence_number}_{_safe(e.original_filename)}"
            entry = {"evidence_number": e.evidence_number, "original_filename": e.original_filename, "sha256": e.sha256, "size_bytes": e.size_bytes,
                     "type": e.detected_type, "status": e.status, "acquisition": e.acquisition, "uploaded_at": e.uploaded_at.isoformat(),
                     "uploaded_by": names.get(e.uploaded_by, ""), "duplicate_of": evnum.get(e.duplicate_of_id or ""), "path": None}
            if e.status == "quarantined":
                omitted.append(f"{e.evidence_number} (quarantined: listed, bytes not included)")
            elif include_originals and not redact:
                # Streamed into the package one chunk at a time, so a case's size is not limited by memory.
                h = hashlib.sha256()
                with z.open(path, "w", force_zip64=True) as w:
                    for block in vault.open(e.storage_key):
                        h.update(block)
                        w.write(block)
                if h.hexdigest() != e.sha256:
                    raise ValueError(f"{e.evidence_number}: stored file does not match its recorded SHA-256; package not produced")
                entry["path"] = path
                lines.append(f"{e.sha256}  {path}")
            elif include_originals:  # redacted copy: the file is read whole, as redaction needs it
                data = vault.get(e.storage_key)
                if hashlib.sha256(data).hexdigest() != e.sha256:
                    raise ValueError(f"{e.evidence_number}: stored file does not match its recorded SHA-256; package not produced")
                c = _redacted_copy(db, e, data, m, include_unchecked)
                seen = sum(m.count(p.text) for p in _stored_text(db, e)) if c["action"] in ("withheld", "included_unchecked") else 0
                rlog.append({"evidence_number": e.evidence_number, "action": c["action"], "places_redacted": c["places"], "reason": c["reason"],
                             "protected_details_in_text_read_from_it": seen})
                entry.update({"original_sha256": e.sha256, "released_sha256": None, "redaction": c["action"]})
                if c["data"] is not None:
                    path = f"evidence/{e.evidence_number}_{_safe(rd.redact_text(e.original_filename, m)[0])}{c['suffix']}"
                    z.writestr(path, c["data"])
                    entry["path"], entry["released_sha256"] = path, hashlib.sha256(c["data"]).hexdigest()
                    lines.append(f"{entry['released_sha256']}  {path}")
                else:
                    omitted.append(f"{e.evidence_number} (withheld from this redacted copy: {c['reason']})")
                manifest.append(red(entry))
                continue
            manifest.append(red(entry))
        chains = {e.evidence_number: verify_custody_chain(db, e.id) for e in evs}
        custody = [{"seq": c.seq, "evidence_number": evnum.get(c.evidence_id, c.evidence_id), "action": c.action, "actor": names.get(c.actor, c.actor), "at": c.at,
                    "evidence_sha256": c.evidence_sha256, "context": c.context, "prev_hash": c.prev_hash, "hash": c.hash}
                   for c in db.execute(select(CustodyEvent).where(CustodyEvent.case_id == case.id).order_by(CustodyEvent.seq)).scalars()]
        fs = db.execute(select(Finding).where(Finding.case_id == case.id).order_by(Finding.number)).scalars().all()
        findings = [{"number": f.number, "title": f.title, "description": f.description, "category": f.category, "classification": f.classification,
                     "review_status": f.review_status, "reviewed_by_a_person": f.review_status not in ("new", "under_review"), "reviewer_notes": f.reviewer_notes,
                     "other_explanations": f.alternative_explanations, "uncertainty": f.uncertainty, "how_to_verify": f.verification_procedure,
                     "method": f.extraction_method, "revision_history": f.revision_history, "created_at": f.created_at.isoformat(),
                     "citations": [{"evidence_number": evnum.get(c.evidence_id), "stance": c.stance, "locator": c.locator, "quote": c.quote} for c in f.citations]} for f in fs]
        theories = [{"statement": h.statement, "status": h.status, "origin": h.origin, "analysis": h.analysis} for h in
                    db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id).order_by(Hypothesis.created_at)).scalars()]
        tasks = [{"number": a.number, "kind": a.kind, "title": a.title, "detail": a.detail, "status": a.status, "outcome": a.outcome, "due_date": a.due_date,
                  "assigned_to": names.get(a.assigned_to_id or "", ""), "history": a.history} for a in
                 db.execute(select(ActionItem).where(ActionItem.case_id == case.id).order_by(ActionItem.number)).scalars()]
        custody, findings, theories, tasks = red(custody), red(findings), red(theories), red(tasks)
        fcsv = io.StringIO()
        w = csv.writer(fcsv)
        w.writerow(["number", "category", "review_status", "reviewed_by_a_person", "title", "evidence", "reviewer_notes"])
        for f in findings:
            w.writerow([f["number"], f["category"], f["review_status"], f["reviewed_by_a_person"], f["title"],
                        " ".join(sorted({c["evidence_number"] or "" for c in f["citations"]})), f["reviewer_notes"]])
        tcsv = io.StringIO()
        w = csv.writer(tcsv)
        w.writerow(["start_utc", "end_utc", "kind", "classification", "title", "evidence", "as_written"])
        for ev in db.execute(select(Event).where(Event.case_id == case.id).order_by(Event.start_utc)).scalars():
            w.writerow(red([ev.start_utc.isoformat() if ev.start_utc else "", ev.end_utc.isoformat() if ev.end_utc else "", ev.kind, ev.classification, ev.title,
                            evnum.get(ev.evidence_id or "", ""), ev.original_value]))
        unreviewed = sum(1 for f in findings if not f["reviewed_by_a_person"])
        fmt = FORMAT + ("-redacted" if redact else "")
        docs = {"manifest.json": json.dumps({"format": fmt, "redacted": redact, "case_number": red(case.case_number), "title": red(case.title), "produced_at": at,
                                              "produced_by": user.full_name, "originals_included": include_originals, "files": manifest}, indent=1),
                "custody_log.json": json.dumps({"chain_verification": chains, "events": custody}, indent=1, default=str),
                "findings.json": json.dumps({"note": "All findings are included, whatever their review status.", "unreviewed": unreviewed, "findings": findings}, indent=1, default=str),
                "findings.csv": fcsv.getvalue(), "theories.json": json.dumps(theories, indent=1, default=str), "tasks.json": json.dumps(tasks, indent=1, default=str),
                "timeline.csv": tcsv.getvalue()}
        withheld = [r for r in rlog if r["action"] == "withheld"]
        if redact:
            places: dict[str, int] = {}
            for r in rlog:
                for k, v in r["places_redacted"].items():
                    places[k] = places.get(k, 0) + v
            docs["redaction_log.json"] = json.dumps({
                "note": "What was done to each item to produce this redacted copy. The protected details themselves are not listed here.",
                "protected_details_entered": len(m.patterns), "places_redacted_in_evidence_by_category": places,
                "withheld": len(withheld), "included_unchecked": sum(1 for r in rlog if r["action"] == "included_unchecked"), "items": rlog}, indent=1)
            # read everything back: nothing leaves if a protected detail is still readable in the records
            for name, text in docs.items():
                if _left(name, text, m):
                    raise ValueError(f"a protected detail was still readable in {name} after redaction; package not produced")
        for name, text in docs.items():
            z.writestr(name, text)
            lines.append(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}")
        manifest_text = "\n".join(lines) + "\n"
        z.writestr("manifest.sha256", manifest_text)
        readme = README.format(
            number=case.case_number, title=case.title, at=at, by=user.full_name,
            draft=f"\n*** {unreviewed} of {len(findings)} findings have NOT been reviewed by a person. ***\n" if unreviewed else "",
            omitted=("Not included: " + "; ".join(omitted)) if omitted else ("Originals were not included in this package (manifest only)." if not include_originals else ""))
        if redact:
            readme = rd.redact_text(readme, m)[0] + REDACTED_README.format(n_terms=len(m.patterns), n_withheld=len(withheld),
                                                                           unchecked=" (the person producing this copy chose to INCLUDE them unchecked)" if include_unchecked else "")
        z.writestr("README.txt", readme)
    summary = {"format": fmt, "redacted": redact, "withheld": len(withheld), "included_unchecked": sum(1 for r in rlog if r["action"] == "included_unchecked"),
               "places_redacted": sum(sum(r["places_redacted"].values()) for r in rlog), "files": sum(1 for m in manifest if m["path"]), "evidence_items": len(evs), "omitted": omitted, "findings": len(findings),
               "unreviewed_findings": unreviewed, "custody_events": len(custody), "custody_chains_valid": all(c["ok"] for c in chains.values()),
               "manifest_sha256": hashlib.sha256(manifest_text.encode()).hexdigest(), "produced_at": at, "originals_included": include_originals}
    return (None if out is not None else buf.getvalue()), summary
