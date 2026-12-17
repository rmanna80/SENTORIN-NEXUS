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

from nexus_core.models import ActionItem, Case, CustodyEvent, Event, Evidence, Finding, Hypothesis, User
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


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:120] or "file"


def estimate(db: Session, case: Case) -> dict:
    evs = db.execute(select(Evidence).where(Evidence.case_id == case.id)).scalars().all()
    return {"files": len(evs), "bytes": sum(e.size_bytes for e in evs), "quarantined": sum(1 for e in evs if e.status == "quarantined")}


def build(db: Session, case: Case, user: User, include_originals: bool = True, out: Path | None = None) -> tuple[bytes | None, dict]:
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
    with zipfile.ZipFile(out if out is not None else buf, "w", zipfile.ZIP_DEFLATED) as z:
        for e in evs:
            path = f"evidence/{e.evidence_number}_{_safe(e.original_filename)}"
            entry = {"evidence_number": e.evidence_number, "original_filename": e.original_filename, "sha256": e.sha256, "size_bytes": e.size_bytes,
                     "type": e.detected_type, "status": e.status, "acquisition": e.acquisition, "uploaded_at": e.uploaded_at.isoformat(),
                     "uploaded_by": names.get(e.uploaded_by, ""), "duplicate_of": evnum.get(e.duplicate_of_id or ""), "path": None}
            if e.status == "quarantined":
                omitted.append(f"{e.evidence_number} (quarantined: listed, bytes not included)")
            elif include_originals:
                data = vault.get(e.storage_key)
                if hashlib.sha256(data).hexdigest() != e.sha256:
                    raise ValueError(f"{e.evidence_number}: stored file does not match its recorded SHA-256; package not produced")
                z.writestr(path, data)
                entry["path"] = path
                lines.append(f"{e.sha256}  {path}")
            manifest.append(entry)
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
            w.writerow([ev.start_utc.isoformat() if ev.start_utc else "", ev.end_utc.isoformat() if ev.end_utc else "", ev.kind, ev.classification, ev.title,
                        evnum.get(ev.evidence_id or "", ""), ev.original_value])
        unreviewed = sum(1 for f in findings if not f["reviewed_by_a_person"])
        docs = {"manifest.json": json.dumps({"format": FORMAT, "case_number": case.case_number, "title": case.title, "produced_at": at,
                                              "produced_by": user.full_name, "originals_included": include_originals, "files": manifest}, indent=1),
                "custody_log.json": json.dumps({"chain_verification": chains, "events": custody}, indent=1, default=str),
                "findings.json": json.dumps({"note": "All findings are included, whatever their review status.", "unreviewed": unreviewed, "findings": findings}, indent=1, default=str),
                "findings.csv": fcsv.getvalue(), "theories.json": json.dumps(theories, indent=1, default=str), "tasks.json": json.dumps(tasks, indent=1, default=str),
                "timeline.csv": tcsv.getvalue()}
        for name, text in docs.items():
            z.writestr(name, text)
            lines.append(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}")
        manifest_text = "\n".join(lines) + "\n"
        z.writestr("manifest.sha256", manifest_text)
        z.writestr("README.txt", README.format(
            number=case.case_number, title=case.title, at=at, by=user.full_name,
            draft=f"\n*** {unreviewed} of {len(findings)} findings have NOT been reviewed by a person. ***\n" if unreviewed else "",
            omitted=("Not included: " + "; ".join(omitted)) if omitted else ("Originals were not included in this package (manifest only)." if not include_originals else "")))
    summary = {"format": FORMAT, "files": sum(1 for m in manifest if m["path"]), "evidence_items": len(evs), "omitted": omitted, "findings": len(findings),
               "unreviewed_findings": unreviewed, "custody_events": len(custody), "custody_chains_valid": all(c["ok"] for c in chains.values()),
               "manifest_sha256": hashlib.sha256(manifest_text.encode()).hexdigest(), "produced_at": at, "originals_included": include_originals}
    return (None if out is not None else buf.getvalue()), summary
