"""Messages and call records as conversations: threads from message exports, and who-contacts-whom tables.

Computed on request from the tables already stored for the case (no extra tables). Every message keeps the evidence
item, sheet or page, and row it was read from. Nothing here interprets what was said or assesses anyone."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import records_analyst
from engines.records import conversations as cv
from nexus_core.models import Evidence

NOTE = ("Threads are the rows of message exports put in time order. Times are as written in the file and are not converted between time zones. "
        "'Marked deleted' repeats a column in the export; it does not mean the system recovered anything. A missing message may simply not be in the export.")


def _tables(db: Session, case_id: str):
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id, Evidence.status.in_(("completed", "requires_review")))).scalars()}
    return evs, records_analyst.load_tables(db, case_id, evs)


def _where(ref: str) -> tuple[str, int]:
    eid, _, rest = ref.partition("#")
    return eid, int(rest.split(".")[0] or 1)


def overview(db: Session, case_id: str) -> dict:
    evs, tables = _tables(db, case_id)
    threads, contacts = [], []
    for t in tables:
        eid, page = _where(t.ref)
        src = {"evidence_id": eid, "evidence_number": evs[eid].evidence_number, "filename": evs[eid].original_filename, "page": page}
        for th in cv.read(t):
            threads.append({**th.facts(), "table_ref": t.ref, **src})
        if t.kind in ("calls", "messages") and (ct := cv.contact_table(t)):
            contacts.append({**src, "table_ref": t.ref, "kind": t.kind, "rows": len(t.rows), "pairs": ct[:50], "pairs_total": len(ct)})
    threads.sort(key=lambda x: (-x["messages"], x["key"]))
    contacts.sort(key=lambda x: (x["evidence_number"], x["page"], x["table_ref"]))   # file order; tables load by random id
    return {"threads": threads, "contact_tables": contacts, "method": cv.METHOD, "note": NOTE,
            "order": "Threads and pairs are listed by number of messages or calls so they can be read against the files. The order says nothing about any person."}


def thread(db: Session, case_id: str, table_ref: str, key: str, q: str = "", offset: int = 0, limit: int = 200) -> dict | None:
    evs, tables = _tables(db, case_id)
    t = next((t for t in tables if t.ref == table_ref), None)
    th = next((th for th in cv.read(t) if th.key == key), None) if t else None
    if th is None:
        return None
    ql = q.strip().lower()
    msgs = [m for m in th.messages if not ql or ql in m.text.lower()]
    out = []
    for m in msgs[offset:offset + limit]:
        eid, page = _where(m.origin[0])
        out.append({"row": m.origin[1], "page": page, "evidence_id": eid, "evidence_number": evs[eid].evidence_number, "sender": m.sender, "recipient": m.recipient,
                    "text": m.text, "when": m.when.isoformat(sep=" ") if m.when else "", "when_written": m.when_written, "marked_deleted": m.deleted, "app": m.app})
    return {**th.facts(), "table_ref": table_ref, "matching": len(msgs), "offset": offset, "items": out, "note": NOTE}
