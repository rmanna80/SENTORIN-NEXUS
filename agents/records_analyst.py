"""Records Analyst: structured tables (ledgers, call logs, message exports) and their cross-checks with documents.

Loads every table in a case, profiles it (engines/records/tables.py), runs the record checks, and compares
documents that name a record identifier (an invoice number) with the row that carries it. Each result is returned
with citations to the exact rows and passages so the findings gate can verify them.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from engines.records import tables as rt
from nexus_core.models import DocumentPage, DocumentPassage, Evidence

_ROW = re.compile(r"^row (\d+): ")
_LIMIT = re.compile(r"(?:\$\s?)?(\d[\d,]{2,})(?:\.\d+)?\s*(?:dollars|usd|pounds|euros)?\s*(?:or more|or above|and above|or over)\b"
                    r"|(?:limit|threshold)\s+(?:is|of)\s+(?:\$\s?)?(\d[\d,]{2,})", re.I)
_IDENT = re.compile(r"\b[A-Z]{2,6}-\d{3,}\b")
_MONEY = re.compile(r"(?:\$|USD\s?)\s?(\d[\d,]*(?:\.\d{1,2})?)")
_TOTAL = re.compile(r"\b(?:total|amount due|balance due|total due)\b", re.I)
_DOC_DATE = re.compile(r"\b(?:invoice\s+)?date(?:d)?[:\s]+(\d{4}-\d{2}-\d{2})", re.I)


def _ref(evidence_id: str, page: int, table: int) -> str:
    return f"{evidence_id}#{page}" + (f".{table}" if table > 1 else "")


def load_tables(db: Session, case_id: str, evs: dict[str, Evidence]) -> list[rt.Table]:
    """Every table in the case. A table that continues on the next page of the same file (same columns, or the same
    number of columns with no header of its own) is joined to the one before it. Each returned table carries
    `origin`: for every row, the (page reference, row number) where that row is actually written."""
    out: list[rt.Table] = []
    raw: list[tuple[str, int, str, list[str], list[list[str]], list[tuple[str, int]]]] = []
    for pg in db.execute(select(DocumentPage).where(DocumentPage.case_id == case_id).order_by(DocumentPage.evidence_id, DocumentPage.page_number)).scalars():
        ev = evs.get(pg.evidence_id)
        if ev is None:
            continue
        for k, t in enumerate(pg.tables or [], start=1):
            cols, rows = t.get("columns") or [], t.get("rows") or []
            if not cols or not rows:
                continue
            ref = _ref(ev.id, pg.page_number, k)
            prev = raw[-1] if raw else None
            first_on_page, last_was_prev_page = k == 1, bool(prev and prev[0] == ev.id and prev[1] == pg.page_number - 1)
            if prev and first_on_page and last_was_prev_page and cols == prev[3]:
                prev[4].extend(rows)
                prev[5].extend((ref, n) for n in range(1, len(rows) + 1))
                raw[-1] = (ev.id, pg.page_number, prev[2], prev[3], prev[4], prev[5])
            else:
                raw.append((ev.id, pg.page_number, ref, cols, list(rows), [(ref, n) for n in range(1, len(rows) + 1)]))
    for eid, _, _ref0, cols, rows, origin in raw:
        if len(rows) >= 2:
            first = origin[0][0]
            t = rt.profile(first, f"{evs[eid].evidence_number} {evs[eid].original_filename}", cols, rows)
            t.origin = origin
            out.append(t)
    return out


def row_key(p: DocumentPassage) -> tuple[str, int] | None:
    if (p.locator or {}).get("row_record") and (m := _ROW.match(p.text)):
        return (_ref(p.evidence_id, p.page_number, int((p.locator or {}).get("table") or 1)), int(m[1]))
    return None


def _row_passages(passages) -> dict[tuple[str, int], DocumentPassage]:
    return {k: p for p in passages if (k := row_key(p)) is not None}


def stated_limits(passages) -> list[float]:
    vals = set()
    for p in passages:
        if (p.locator or {}).get("row_record"):
            continue
        for m in _LIMIT.finditer(p.text):
            v = float((m[1] or m[2]).replace(",", ""))
            if 100 <= v <= 10_000_000:
                vals.add(v)
    return sorted(vals)


def record_checks(db: Session, case_id: str, evs: dict[str, Evidence], passages: list[DocumentPassage]) -> list[dict]:
    """Results shaped for the anomaly table: category, key, description, reason, severity, benign, verify, evidence_ids, locators."""
    tables = load_tables(db, case_id, evs)
    if not tables:
        return []
    rowp = _row_passages(passages)

    where = {(t.ref, n): o for t in tables for n, o in enumerate(t.origin, start=1)}

    def cite(rows: list[tuple[str, int]]) -> tuple[list[str], list[dict]]:
        ids, locs = [], []
        for ref, n in rows[:16]:
            ref, n = where.get((ref, n), (ref, n))
            p = rowp.get((ref, n))
            eid = ref.split("#")[0]
            ids.append(eid)
            locs.append({"evidence_id": eid, "passage_id": p.id, "quote": p.text[:500]} if p is not None else {"evidence_id": eid, "record": f"row {n}"})
        return ids, locs

    out = []
    for c in rt.run_checks(tables, stated_limits(passages)):
        ids, locs = cite(c.rows)
        out.append(dict(category=c.category, key=c.key, description=c.description, reason=c.reason, severity=c.severity, benign=c.benign,
                        verify=c.verify, evidence_ids=ids, locators=locs, method=rt.METHOD,
                        uncertainty="Computed from the table as uploaded. Column meanings were inferred from the column names; "
                                    "check that they were read correctly before relying on this."))
    out += _documents_vs_records(tables, rowp, evs, passages)
    return out


def _documents_vs_records(tables, rowp, evs, passages) -> list[dict]:
    """A document that names one record identifier (an invoice) is compared with the row carrying that identifier."""
    index: dict[str, list[tuple[rt.Table, int]]] = defaultdict(list)
    for t in tables:
        if t.kind != "payments":
            continue
        for i in t.cols("identifier"):
            for n, r in enumerate(t.rows, start=1):
                if i < len(r) and _IDENT.fullmatch(r[i].strip()):
                    index[r[i].strip()].append((t, n))
    if not index:
        return []
    by_doc: dict[str, list[DocumentPassage]] = defaultdict(list)
    for p in passages:
        if not (p.locator or {}).get("row_record") and (p.locator or {}).get("email_part") not in ("header", "quoted") and p.source_kind == "document":
            by_doc[p.evidence_id].append(p)
    out = []
    for eid, ps in by_doc.items():
        ev = evs.get(eid)
        ids = {m[0] for p in ps for m in _IDENT.finditer(p.text)} & set(index)
        if ev is None or len(ids) != 1:
            continue        # only a document about exactly one record is compared; a memo listing many is not an invoice
        ident = next(iter(ids))
        total_p = next((p for p in ps if _TOTAL.search(p.text) and _MONEY.search(p.text)), None)
        date_p = next((p for p in ps if _DOC_DATE.search(p.text)), None)
        for t, n in index[ident]:
            row, rp = t.rows[n - 1], rowp.get(t.origin[n - 1])
            if rp is None:
                continue
            rid = t.ref.split("#")[0]
            row_cite = {"evidence_id": rid, "passage_id": rp.id, "quote": rp.text[:500]}
            amt = rt.parse_amount(row[t.col("amount")])
            if total_p is not None and amt is not None:
                doc_amt = float(_MONEY.search(total_p.text[_TOTAL.search(total_p.text).start():])[1].replace(",", "")) if _MONEY.search(total_p.text[_TOTAL.search(total_p.text).start():]) else None
                if doc_amt is not None and abs(doc_amt - amt) > 0.005:
                    out.append(dict(category="document_record_mismatch", key=f"amount|{ident}|{eid}|{t.ref}|{n}", severity="high",
                                    description=f"{ev.evidence_number} states a total of {doc_amt:,.2f} for {ident}; the entry for {ident} in {t.name} (row {n}) records {amt:,.2f}.",
                                    reason="a document and the record for the same identifier give different amounts",
                                    benign=["tax, fees or a discount applied between invoice and payment", "a part payment", "a typing error in either record"],
                                    verify="Obtain the remittance or bank record for this payment and compare all three.", evidence_ids=[eid, rid], method=rt.METHOD,
                                    locators=[{"evidence_id": eid, "passage_id": total_p.id, "quote": total_p.text[:500]}, row_cite],
                                    uncertainty="The document's total was read from the first amount after the word 'total'. The system does not say which figure is right."))
            di = t.col("datetime")
            if date_p is not None and di is not None and (rd := rt.parse_dt(row[di])):
                dd = datetime.strptime(_DOC_DATE.search(date_p.text)[1], "%Y-%m-%d")
                if dd.date() > rd.date():
                    out.append(dict(category="document_record_mismatch", key=f"date|{ident}|{eid}|{t.ref}|{n}", severity="medium",
                                    description=f"{ev.evidence_number} is dated {dd:%Y-%m-%d}, after the entry for {ident} in {t.name} (row {n}) dated {rd:%Y-%m-%d}.",
                                    reason="a document is dated later than the record of the transaction it relates to",
                                    benign=["payment in advance", "the document was re-issued or corrected later", "a typing error in either date"],
                                    verify="Check when the document was actually received and whether an earlier version exists.", evidence_ids=[eid, rid], method=rt.METHOD,
                                    locators=[{"evidence_id": eid, "passage_id": date_p.id, "quote": date_p.text[:500]}, row_cite],
                                    uncertainty="Dates are compared as written, without time zones."))
    return out


def summaries(db: Session, case_id: str) -> list[dict]:
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
    out = []
    for t in load_tables(db, case_id, evs):
        eid = t.ref.split("#")[0]
        out.append({"evidence_id": eid, "evidence_number": evs[eid].evidence_number, "filename": evs[eid].original_filename,
                    "columns": t.columns, **rt.summarise(t)})
    return out
