"""Agent 6 - Anomaly Analyst: contradictions, missing records, statistical and structural anomalies.

Severity always describes the *data-quality issue*. Nothing here scores, ranks or
characterises a person, and an anomaly is never treated as an indication of wrongdoing.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import records_analyst
from engines.anomalies import stats
from engines.reasoning import contradictions as cx
from engines.reasoning import dependencies
from engines.records import tables as rt
from nexus_core.models import (
    Anomaly,
    Contradiction,
    Document,
    DocumentPage,
    DocumentPassage,
    Evidence,
    EvidenceMetadata,
    ExtractedEntity,
    Observation,
)
from security.audit import verify_custody_chain

ACTIVE = ("completed", "requires_review")
MAX_SENTENCES = 60_000  # contradiction comparison budget per case; the number skipped is reported, never hidden


def _fp(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


# ----------------------------------------------------------------------------- contradictions

def detect_contradictions(db: Session, case_id: str) -> dict:
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id, Evidence.status.in_(ACTIVE))).scalars()}
    rows = db.execute(select(DocumentPassage).where(
        DocumentPassage.case_id == case_id, DocumentPassage.source_kind.in_(("document", "transcript")))).scalars().all()
    # Table rows are compared by the record checks; e-mail headers and quoted earlier messages are not statements
    # by the author of the message, so comparing them produces false conflicts.
    rows = [p for p in rows if p.evidence_id in evs and not (p.locator or {}).get("row_record")
            and (p.locator or {}).get("email_part") not in ("header", "quoted")]
    sents = cx.sentences_from_passages([(p.id, p.evidence_id, p.text) for p in rows])
    skipped = max(0, len(sents) - MAX_SENTENCES)
    sents = sents[:MAX_SENTENCES]
    conflicts = cx.find_conflicts(sents)
    existing = {c.fingerprint: c for c in db.execute(select(Contradiction).where(Contradiction.case_id == case_id)).scalars()}
    org_id = next(iter(evs.values())).org_id if evs else None
    current = set()
    for c in conflicts:
        fp = c.fingerprint
        current.add(fp)
        if fp in existing:
            continue
        parts = "; ".join(f"{d['slot']}" + (f" of '{d['subject']}'" if d.get("subject") else "") + f": \"{d['a']}\" vs \"{d['b']}\"" for d in c.differing)
        same = c.a.evidence_id == c.b.evidence_id
        db.add(Contradiction(org_id=org_id, case_id=case_id, kind=c.kind, passage_a_id=c.a.passage_id, passage_b_id=c.b.passage_id,
                             evidence_a_id=c.a.evidence_id, evidence_b_id=c.b.evidence_id, quote_a=c.a.text, quote_b=c.b.text,
                             differing=c.differing, method=cx.METHOD, fingerprint=fp,
                             explanation=(f"Two statements {'within the same item' if same else 'in different items'} describe a similar matter "
                                          f"but differ on {parts}. "
                                          "Which statement, if either, is accurate has not been determined.")))
    # Rows that the current evidence no longer reproduces are removed from this derived table; the
    # corresponding *finding* is kept and marked superseded (agents.findings.supersede_missing).
    for fp, row in existing.items():
        if fp not in current:
            db.delete(row)
    db.flush()
    return {"sentences_compared": len(sents), "sentences_not_compared_over_limit": skipped, "conflicts": len(conflicts),
            "new": len(current - set(existing)), "no_longer_reproduced": len(set(existing) - current),
            "fingerprints": sorted(current), "method": cx.METHOD}


# ----------------------------------------------------------------------------- anomalies

def _add(found: dict, *, case, category: str, description: str, reason: str, evidence_ids: list[str], method: str,
         severity: str = "low", benign: list[str] | None = None, uncertainty: str = "", verify: str = "",
         locators: list[dict] | None = None, key: str = "") -> None:
    fp = _fp(category, key or description)
    found[fp] = dict(org_id=case[0], case_id=case[1], category=category, description=description, reason=reason,
                     evidence_ids=sorted(set(evidence_ids)), locators=locators or [], benign_explanations=benign or [],
                     data_quality_severity=severity, uncertainty=uncertainty, verification_procedure=verify, method=method,
                     fingerprint=fp)


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def source_groups(db: Session, case_id: str, all_evs=None, passages=None) -> list[dict]:
    """Groups of evidence items that are not independent sources (shared sentences, stated derivation, exact copies)."""
    if all_evs is None:
        all_evs = db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars().all()
    if passages is None:
        passages = {p.id: p for p in db.execute(select(DocumentPassage).where(DocumentPassage.case_id == case_id)).scalars()}
    by_id = {e.id: e for e in all_evs if e.status != "quarantined"}
    # Written records only. Text read from photographs, video frames and transcripts repeats labels, signage and
    # captions for reasons that have nothing to do with who relied on whom.
    written = {e.id for e in by_id.values() if e.kind in ("document", "data")}
    # A reply that quotes an earlier message is visibly a quotation, not a hidden copy; headers are form, not content.
    res = dependencies.analyse([(p.id, p.evidence_id, p.text) for p in passages.values() if p.evidence_id in written
                                and (p.locator or {}).get("email_part") not in ("header", "quoted") and not (p.locator or {}).get("row_record")],
                               {i: (by_id[i].evidence_number, by_id[i].original_filename) for i in written})
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    info: dict[str, dict] = {}
    for ln in res.links:
        parent[find(ln.a)] = find(ln.b)
    doc_ids = written
    for e in by_id.values():   # byte-identical documents (photograph copies are reported as duplicates, not as sources)
        if e.duplicate_of_id and e.duplicate_of_id in by_id and (e.duplicate_of_id in doc_ids or e.id in doc_ids):
            parent[find(e.id)] = find(e.duplicate_of_id)
    groups: dict[str, list[str]] = {}
    for x in list(parent):
        groups.setdefault(find(x), []).append(x)
    out = []
    for root, members in groups.items():
        if len(members) < 2:
            continue
        d = info.setdefault(root, {"locators": [], "shared": 0, "derived": [], "copies": 0})
        for ln in res.links:
            if find(ln.a) != root:
                continue
            if ln.kind == "shared_text":
                d["shared"] += len(ln.shared)
                for sh in ln.shared[:2]:
                    d["locators"] += [{"evidence_id": ln.a, "passage_id": sh["passage_a"], "quote": sh["sentence"]},
                                      {"evidence_id": ln.b, "passage_id": sh["passage_b"], "quote": sh["sentence_b"]}]
            else:
                d["derived"].append((ln.a, ln.b))
                d["locators"].append({"evidence_id": ln.a, "passage_id": ln.passage_id, "quote": ln.quote})
        for m in members:
            e = by_id[m]
            if e.duplicate_of_id and e.duplicate_of_id in members:
                d["copies"] += 1
                d["locators"] += [{"evidence_id": m, "metadata": "sha256"}, {"evidence_id": e.duplicate_of_id, "metadata": "sha256"}]
        basis = "; ".join(x for x in (f"{d['shared']} identical sentence(s)" if d["shared"] else "",
                                      f"{len(d['derived'])} stated reference(s) to another item in the group" if d["derived"] else "",
                                      f"{d['copies']} byte-identical cop{'y' if d['copies'] == 1 else 'ies'}" if d["copies"] else "") if x)
        cited = {b for _a, b in d["derived"]}
        origin_note = (f"{by_id[next(iter(cited))].evidence_number} is named by another item as its source" if len(cited) == 1 else "")
        out.append({"evidence_ids": sorted(members), "basis": basis, "locators": d["locators"][:12], "origin_note": origin_note,
                    "stated_origin": next(iter(cited)) if len(cited) == 1 else None})
    return sorted(out, key=lambda g: (-len(g["evidence_ids"]), g["evidence_ids"]))


MAX_SINGLE_OUTLIERS = 3     # more than this in one column is reported once, as a property of the column


def detect_anomalies(db: Session, case_id: str) -> dict:
    all_evs = db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars().all()
    if not all_evs:
        return {"anomalies": 0, "fingerprints": []}
    case = (all_evs[0].org_id, case_id)
    evs = {e.id: e for e in all_evs if e.status in ACTIVE}
    evs_all = {e.id: e for e in all_evs}
    found: dict[str, dict] = {}
    filenames = {e.original_filename.lower(): e for e in all_evs if e.status != "quarantined"}
    stems_ = {_norm_name(e.original_filename.rsplit(".", 1)[0]): e for e in all_evs if e.status != "quarantined"}
    docs = {d.evidence_id: d for d in db.execute(select(Document).where(Document.case_id == case_id)).scalars()}
    ents = db.execute(select(ExtractedEntity).where(ExtractedEntity.case_id == case_id)).scalars().all()
    passages = {p.id: p for p in db.execute(select(DocumentPassage).where(DocumentPassage.case_id == case_id)).scalars()}

    def loc(e: ExtractedEntity) -> dict:
        p = passages.get(e.passage_id)
        return {"evidence_id": e.evidence_id, "passage_id": e.passage_id, "page": p.page_number if p else None,
                "quote": (p.text[:300] if p else e.value)}

    # --- referenced files that are not in the vault ------------------------------
    for e in ents:
        if e.evidence_id not in evs or (passages.get(e.passage_id) and passages[e.passage_id].source_kind == "description"):
            continue
        if e.type == "file_ref":
            if e.evidence_id in docs and docs[e.evidence_id].doc_type == "evidence_inventory":
                continue  # inventory rows are reconciled below (one finding per row, not two)
            name = e.normalized
            if name in filenames or _norm_name(name.rsplit(".", 1)[0]) in stems_:
                continue
            if name == evs[e.evidence_id].original_filename.lower():
                continue
            _add(found, case=case, category="missing_referenced_file", key=name, severity="medium",
                 description=f"A document refers to the file '{e.value}', which has not been uploaded to this case.",
                 reason="file name mentioned in evidence text does not match any evidence file name in the case",
                 evidence_ids=[e.evidence_id], locators=[loc(e)], method="reference-resolution-v1",
                 benign=["the file exists under a different name", "the file was never provided to the investigating unit",
                         "the reference is to an external or superseded document"],
                 uncertainty="matching is by file name only; a renamed copy would not be recognised",
                 verify="Locate the referenced file with the document's author or records unit and upload it, or record why it is unavailable.")
        elif e.type == "attachment_ref":
            label = e.normalized  # e.g. "attachment B"
            key = _norm_name(label)
            own = evs[e.evidence_id]
            if key in _norm_name(own.original_filename) or (e.evidence_id in docs and label.lower() in (docs[e.evidence_id].title or "").lower()):
                continue  # the document *is* that attachment (it names itself), it is not citing a missing one
            hit = any(key in _norm_name(x.original_filename) or label.lower() in (x.description or "").lower() for x in all_evs if x.id != e.evidence_id)
            hit = hit or any(label.lower() in (d.title or "").lower() for eid, d in docs.items() if eid != e.evidence_id)
            if not hit:
                _add(found, case=case, category="missing_attachment", key=f"{e.evidence_id}:{label}", severity="medium",
                     description=f"'{e.value}' is referenced in {evs[e.evidence_id].evidence_number} but no uploaded item is identified as that attachment.",
                     reason="attachment label not found in any evidence file name, description or document title",
                     evidence_ids=[e.evidence_id], locators=[loc(e)], method="reference-resolution-v1",
                     benign=["the attachment was uploaded without its label in the file name or description",
                             "the attachment is part of the same file (e.g. appended pages)"],
                     uncertainty="resolution relies on labels in file names, descriptions and titles",
                     verify="Check whether the attachment is among the uploaded items; if so, add its label to the item description.")

    # --- evidence inventory vs vault -----------------------------------------------
    inv_docs = [d for d in docs.values() if d.doc_type == "evidence_inventory" and d.evidence_id in evs]
    pages = db.execute(select(DocumentPage).where(DocumentPage.case_id == case_id)).scalars().all()
    tables_by_ev: dict[str, list[dict]] = defaultdict(list)
    for pg in pages:
        for t in pg.tables or []:
            tables_by_ev[pg.evidence_id].append({**t, "page": pg.page_number})
    listed_files: set[str] = set()
    for d in inv_docs:
        for t in tables_by_ev.get(d.evidence_id, []):
            cols = [c.lower().strip() for c in t["columns"]]
            fcol = next((i for i, c in enumerate(cols) if "file" in c), None)
            icol = next((i for i, c in enumerate(cols) if c in ("item", "item_id", "item id", "item no", "item number", "id", "item #", "exhibit")), None)
            seen: dict[str, list] = {}
            nums: list[int] = []
            for ri, row in enumerate(t["rows"], start=1):
                if fcol is not None and fcol < len(row) and row[fcol].strip():
                    fname = row[fcol].strip()
                    listed_files.add(fname.lower())
                    if fname.lower() not in filenames:
                        _add(found, case=case, category="inventory_item_not_uploaded", key=f"{d.evidence_id}:{fname.lower()}",
                             severity="medium", method="inventory-reconciliation-v1",
                             description=f"The evidence inventory lists '{fname}' (row {ri}) but no file with that name is in the vault.",
                             reason="inventory file name has no matching uploaded evidence", evidence_ids=[d.evidence_id],
                             locators=[{"evidence_id": d.evidence_id, "page": t["page"], "row": ri, "quote": "; ".join(row)}],
                             benign=["item not yet uploaded", "item uploaded under a different file name", "physical item with no digital file"],
                             uncertainty="matching is by exact file name", verify="Reconcile the inventory row with the physical/digital evidence register.")
                if icol is not None and icol < len(row) and row[icol].strip():
                    ident = row[icol].strip()
                    rest = [c for i, c in enumerate(row) if i != icol]
                    if ident in seen and seen[ident][0] != rest:
                        _add(found, case=case, category="duplicate_record_conflict", key=f"{d.evidence_id}:{ident}", severity="medium",
                             method="inventory-reconciliation-v1",
                             description=f"Inventory item '{ident}' appears more than once with different values (rows {seen[ident][1]} and {ri}).",
                             reason="same identifier, differing field values", evidence_ids=[d.evidence_id],
                             locators=[{"evidence_id": d.evidence_id, "page": t["page"], "row": seen[ident][1], "quote": "; ".join([ident] + seen[ident][0])},
                                       {"evidence_id": d.evidence_id, "page": t["page"], "row": ri, "quote": "; ".join(row)}],
                             benign=["a correction entered as a new row", "two physical items sharing an identifier by clerical error"],
                             uncertainty="", verify="Ask the evidence custodian which row is current and whether the other was superseded.")
                    seen.setdefault(ident, [rest, ri])
                    m = re.search(r"(\d+)$", ident)
                    if m:
                        nums.append(int(m[1]))
            if len(nums) >= 4:
                missing = sorted(set(range(min(nums), max(nums) + 1)) - set(nums))
                if 0 < len(missing) <= 10:
                    _add(found, case=case, category="inventory_sequence_gap", key=f"{d.evidence_id}:{missing}", severity="low",
                         method="inventory-reconciliation-v1",
                         description=f"Inventory item numbers skip {', '.join(map(str, missing))}.",
                         reason="item numbering is otherwise sequential", evidence_ids=[d.evidence_id],
                         locators=[{"evidence_id": d.evidence_id, "page": t["page"]}],
                         benign=["numbers voided or reserved", "items logged in a different inventory"], uncertainty="",
                         verify="Ask the evidence custodian whether the missing numbers were voided or belong to another log.")
    if inv_docs and listed_files:
        unlisted = [e for e in evs.values() if e.kind in ("image", "video", "audio") and e.original_filename.lower() not in listed_files and not e.duplicate_of_id]
        if unlisted:
            names = ", ".join(f"{e.evidence_number} ({e.original_filename})" for e in sorted(unlisted, key=lambda e: e.evidence_number)[:12])
            more = f" and {len(unlisted) - 12} more" if len(unlisted) > 12 else ""
            _add(found, case=case, category="uploaded_item_not_in_inventory", key="|".join(sorted(d.evidence_id for d in inv_docs)), severity="low",
                 method="inventory-reconciliation-v1",
                 description=f"{len(unlisted)} uploaded media file(s) are not listed in the evidence inventory: {names}{more}.",
                 reason="uploaded media file names absent from the inventory file-name column",
                 evidence_ids=[d.evidence_id for d in inv_docs] + [e.id for e in unlisted],
                 locators=[{"evidence_id": d.evidence_id, "page": 1} for d in inv_docs],
                 benign=["the inventory predates these items", "the inventory lists the items under other names", "working copies that are not exhibits"],
                 uncertainty="matching is by exact file name", verify="Confirm with the evidence custodian whether the inventory should include these items.")

    # --- tabular statistics --------------------------------------------------------
    row_passage = records_analyst._row_passages(passages.values())
    for eid, tables in tables_by_ev.items():
        if eid not in evs:
            continue
        for t in tables:
            numeric = stats.numeric_columns(t["columns"], t["rows"])
            # Reference numbers, years, postcodes and budget codes are numbers too, but "unusually large" means nothing for them.
            roles = rt.profile("", "", t["columns"], t["rows"]).roles
            # Only columns understood as a quantity are tested. A numeric column of unknown meaning (a registration number,
            # a code) produced nearly 200 meaningless "unusual values" on a real ledger.
            numeric = {c: v for c, v in numeric.items() if roles.get(c) in ("amount", "duration", "measure")}
            for col, vals in numeric.items():
                outs = stats.robust_outliers(vals)
                def cite(o, eid=eid, t=t, col=col):
                    rp = row_passage.get((f"{eid}#{t['page']}", o["row"] + 1))
                    return ({"evidence_id": eid, "passage_id": rp.id, "quote": rp.text[:500]} if rp
                            else {"evidence_id": eid, "page": t["page"], "row": o["row"] + 1, "column": col, "quote": "; ".join(t["rows"][o["row"]])})

                if len(outs) > MAX_SINGLE_OUTLIERS:
                    # Real ledgers have long tails: on a real city payment file this check produced over 900 separate
                    # findings. Many unusual values in one column are a property of the column, reported once.
                    top = sorted(outs, key=lambda o: -abs(o["value"] - o["median"]))[:5]
                    _add(found, case=case, category="numeric_outlier", key=f"{eid}:{t['page']}:{col}:many", severity="low",
                         method="modified-z(MAD)>3.5 AND Tukey-IQR(1.5)",
                         description=f"{evs[eid].evidence_number}: {len(outs)} of {len(vals)} values in column '{col}' lie far from the typical value (median {top[0]['median']:g}). "
                                     "The furthest are " + ", ".join("{:g} (row {})".format(o["value"], o["row"] + 1) for o in top) + ".",
                         reason=f"{len(outs)} values outside both tests; with this many, the column has a long tail rather than a few odd entries",
                         evidence_ids=[eid], locators=[cite(o) for o in top],
                         benign=["amounts in ledgers normally range very widely", "a few large contracts among many small purchases", "different kinds of record in one column"],
                         uncertainty=f"based on {len(vals)} values; only the five furthest are cited", verify="Look at the largest entries first; sort the table by this column.")
                    continue
                for o in outs:
                    _add(found, case=case, category="numeric_outlier", key=f"{eid}:{t['page']}:{col}:{o['row']}",
                         severity="medium" if o["far_out"] else "low", method="modified-z(MAD)>3.5 AND Tukey-IQR(1.5)",
                         description=f"{evs[eid].evidence_number}: value {o['value']:g} in column '{col}' (row {o['row'] + 1}) is unusual relative to the column (median {o['median']:g}).",
                         reason=f"modified z-score {o['modified_z']} and outside IQR fence {o['iqr_fence']}", evidence_ids=[eid], locators=[cite(o)],
                         benign=["a legitimate but unusual value", "data-entry or unit error", "a different kind of record mixed into the column"],
                         uncertainty=f"based on {len(vals)} values; small samples make outlier tests unreliable",
                         verify="Check the value against the source record; confirm units and whether the row belongs in this table.")
            if len(numeric) >= 3:
                common = set.intersection(*(set(r for r, _ in v) for v in numeric.values()))
                idx = sorted(common)
                if len(idx) >= 30:
                    mat = np.array([[dict(numeric[c])[r] for c in numeric] for r in idx])
                    for pos, score in stats.isolation_forest_rows(mat)[:5]:
                        r = idx[pos]
                        _add(found, case=case, category="multivariate_outlier", key=f"{eid}:{t['page']}:if:{r}", severity="low",
                             method="isolation-forest(n=200,contamination=0.02,seed=0)",
                             description=f"{evs[eid].evidence_number}: row {r + 1} has an unusual combination of values across {len(numeric)} numeric columns.",
                             reason=f"isolation-forest relative anomaly score {score}", evidence_ids=[eid],
                             locators=[{"evidence_id": eid, "page": t["page"], "row": r + 1, "quote": "; ".join(t['rows'][r])}],
                             benign=["legitimate but rare combination", "data-entry error"],
                             uncertainty="model-based ranking; the score is relative, not a probability",
                             verify="Review the row against its source record.")
            # duplicate rows keyed by an id-like first column with conflicting values
            cols = [c.lower() for c in t["columns"]]
            idc = next((i for i, c in enumerate(cols) if re.search(r"\b(id|ref|reference|record|transaction|invoice)\b", c.replace("_", " "))), None)
            if idc is not None and evs[eid].id not in {d.evidence_id for d in inv_docs}:
                seen2: dict[str, tuple[list, int]] = {}
                for ri, row in enumerate(t["rows"], start=1):
                    if idc >= len(row) or not row[idc].strip():
                        continue
                    k, rest = row[idc].strip(), [c for i, c in enumerate(row) if i != idc]
                    if k in seen2 and seen2[k][0] != rest:
                        _add(found, case=case, category="duplicate_record_conflict", key=f"{eid}:{t['page']}:{k}", severity="medium",
                             method="duplicate-key-comparison", evidence_ids=[eid],
                             description=f"{evs[eid].evidence_number}: record '{k}' appears in rows {seen2[k][1]} and {ri} with different values.",
                             reason="same identifier, differing field values",
                             locators=[{"evidence_id": eid, "page": t["page"], "row": seen2[k][1], "quote": "; ".join([k] + seen2[k][0])},
                                       {"evidence_id": eid, "page": t["page"], "row": ri, "quote": "; ".join(row)}],
                             benign=["an amended record", "export duplicated a row during an update"], uncertainty="",
                             verify="Obtain the system-of-record entry for this identifier.")
                    seen2.setdefault(k, (rest, ri))

    # --- metadata / integrity / provenance ---------------------------------------
    for ob in db.execute(select(Observation).where(Observation.case_id == case_id, Observation.kind.in_(("integrity", "instruction_like_text", "duplicate")))).scalars():
        e = evs.get(ob.evidence_id)
        if e is None:
            continue
        if ob.kind == "integrity":
            for c in ob.data.get("checks", []):
                if c["flagged"]:
                    _add(found, case=case, category="image_integrity_flag", key=f"{e.id}:{c['check']}", severity="low",
                         method=ob.method, evidence_ids=[e.id],
                         description=f"{e.evidence_number}: preliminary integrity check '{c['check']}' was flagged ({c['detail']}).",
                         reason="automated preliminary check", locators=[{"evidence_id": e.id}],
                         benign=["routine export, resize or rotation in standard software", "messaging or cloud service re-encoding",
                                 "camera firmware behaviour"],
                         uncertainty="automated checks cannot establish whether an image has or has not been manipulated",
                         verify="Refer the original file to a qualified forensic image examiner if authenticity is material.")
        elif ob.kind == "instruction_like_text":
            _add(found, case=case, category="instruction_like_text_in_evidence", key=f"{e.id}:{ob.locator.get('passage_id')}",
                 severity="medium", method=ob.method, evidence_ids=[e.id], locators=[{"evidence_id": e.id, **ob.locator}],
                 description=f"{e.evidence_number} contains text that reads like instructions aimed at an AI system.",
                 reason="pattern match on instruction-like phrases", benign=["quoted or incidental wording", "a document about AI systems"],
                 uncertainty="pattern-based", verify="Read the passage in context. The system treats it as data only.")
        elif ob.kind == "duplicate":
            _add(found, case=case, category="duplicate_evidence", key=e.id, severity="low", method="sha256",
                 evidence_ids=[e.id, ob.data.get("duplicate_of")], description=f"{e.evidence_number}: {ob.text}",
                 reason="identical SHA-256", benign=["the same file was provided by two sources", "accidental double upload"],
                 uncertainty="", verify="Confirm whether both copies need to be retained and note each copy's source.")
    # One finding per file is unusable when a whole batch was uploaded without details (73 findings for 73 files on the
    # real-data test case): past a handful, say it once.
    no_acq = sorted((e for e in evs.values() if not e.acquisition), key=lambda e: e.evidence_number)
    if len(no_acq) > MAX_SINGLE_OUTLIERS:
        _add(found, case=case, category="incomplete_provenance", key="many", severity="low", method="provenance-rules-v1",
             evidence_ids=[e.id for e in no_acq[:16]],
             description=f"{len(no_acq)} of {len(evs)} items have no acquisition details (who collected it, when, from where): "
                         f"{no_acq[0].evidence_number} to {no_acq[-1].evidence_number}" + ("." if len(no_acq) == len(evs) else ", not all consecutive."),
             reason="acquisition record empty", benign=["details exist in a paper log", "a batch was uploaded without filling in the acquisition fields"], uncertainty="",
             verify="Record acquisition details from the collecting officer's notes or property log. The Evidence Vault lists which items lack them.")
    for e in evs.values():
        if e.status_detail and "does not match detected content type" in e.status_detail:
            _add(found, case=case, category="file_type_mismatch", key=e.id, severity="low", method="magic-bytes",
                 evidence_ids=[e.id], description=f"{e.evidence_number}: the file extension of '{e.original_filename}' does not match its content ({e.detected_type}).",
                 reason="content-based type differs from extension", benign=["file renamed by a user or an export tool"],
                 uncertainty="", verify="Confirm how the file was exported and named.")
        if not e.acquisition and len(no_acq) <= MAX_SINGLE_OUTLIERS:
            _add(found, case=case, category="incomplete_provenance", key=e.id, severity="low", method="provenance-rules-v1",
                 evidence_ids=[e.id], description=f"{e.evidence_number}: no acquisition details (who collected it, when, from where) were recorded at upload.",
                 reason="acquisition record empty", benign=["details exist in a paper log"], uncertainty="",
                 verify="Record acquisition details from the collecting officer's notes or property log.")
        chain = verify_custody_chain(db, e.id)
        if not chain["ok"]:
            _add(found, case=case, category="custody_chain_broken", key=e.id, severity="high", method="hash-chain-verification",
                 evidence_ids=[e.id], description=f"{e.evidence_number}: the chain-of-custody log fails verification at event {chain['broken_at_event']}.",
                 reason="hash chain mismatch", benign=["database restore from an inconsistent backup"],
                 uncertainty="", verify="Escalate to the system administrator; compare against the last exported custody report.")
    for e in all_evs:
        if e.status == "failed":
            _add(found, case=case, category="unprocessed_evidence", key=e.id, severity="medium", method="processing-status",
                 evidence_ids=[e.id], description=f"{e.evidence_number} ({e.original_filename}) failed processing and is not covered by any analysis.",
                 reason=e.status_detail[:200], benign=["unsupported variant of the file format", "corrupt transfer"], uncertainty="",
                 verify="Re-export the file from its source or reprocess after resolving the reported error.")
    # EXIF modification time differing from original time
    for md in db.execute(select(EvidenceMetadata).where(EvidenceMetadata.case_id == case_id, EvidenceMetadata.source == "exif")).scalars():
        e = evs.get(md.evidence_id)
        if e is None:
            continue
        exif = md.data.get("exif", {})
        if exif.get("DateTimeOriginal") and exif.get("DateTime") and exif["DateTimeOriginal"] != exif["DateTime"]:
            _add(found, case=case, category="timestamp_discrepancy", key=f"{e.id}:exif-dt", severity="low", method="exif-comparison",
                 evidence_ids=[e.id], description=f"{e.evidence_number}: EXIF DateTimeOriginal ({exif['DateTimeOriginal']}) differs from EXIF DateTime ({exif['DateTime']}).",
                 reason="original-capture and last-modified EXIF fields differ", locators=[{"evidence_id": e.id, "metadata": "exif"}],
                 benign=["file saved, rotated or exported after capture", "time-zone conversion by software"],
                 uncertainty="both values come from device or software clocks", verify="Establish how the file was exported from the device.")

    # --- structured records: ledgers, call logs, message exports ------------------
    for rc in records_analyst.record_checks(db, case_id, evs, list(passages.values())):
        _add(found, case=case, category=rc["category"], key=rc["key"], severity=rc["severity"], method=rc["method"],
             evidence_ids=rc["evidence_ids"], locators=rc["locators"], description=rc["description"], reason=rc["reason"],
             benign=rc["benign"], uncertainty=rc["uncertainty"], verify=rc["verify"])

    # --- source dependency: repetition is not corroboration ----------------------
    for g in source_groups(db, case_id, all_evs, passages):
        members = [evs_all[i] for i in g["evidence_ids"]]
        nums = ", ".join(e.evidence_number for e in members)
        _add(found, case=case, category="shared_source_dependency", key="|".join(sorted(g["evidence_ids"])), severity="medium",
             method=dependencies.METHOD, evidence_ids=g["evidence_ids"], locators=g["locators"],
             description=(f"{len(members)} items are linked by shared wording or stated reliance ({nums}): {g['basis']}. "
                          "Linked items are not independent of each other: agreement between them is repetition, not corroboration."),
             reason="documents share identical sentences, are byte-identical, or state that they rely on another item",
             benign=["one author wrote both documents", "a legitimate quotation or summary of the earlier record",
                     "standard form wording", "an intentional working copy"],
             uncertainty=("Textual dependence only. Items are grouped when a chain of links connects them, so two items in "
                          "the group may share nothing directly - open the cited sentences to see which pairs do. "
                          "Which document came first is not established"
                          + (f"; {g['origin_note']}" if g["origin_note"] else "") + ". Items outside this group may still share a source "
                          "in ways text comparison cannot see (paraphrase, witnesses who conferred)."),
             verify="Establish who wrote each document, when, and from what. Look for a record made independently of all of them.")

    existing = {a.fingerprint: a for a in db.execute(select(Anomaly).where(Anomaly.case_id == case_id)).scalars()}
    for fp, data in found.items():
        data["evidence_ids"] = [x for x in data["evidence_ids"] if x]
        if fp not in existing:
            db.add(Anomaly(**data))
    for fp, row in existing.items():
        if fp not in found:
            db.delete(row)  # derived row; its finding is kept and marked superseded
    db.flush()
    return {"anomalies": len(found), "new": len(set(found) - set(existing)), "no_longer_reproduced": len(set(existing) - set(found)),
            "fingerprints": sorted(found),
            "by_category": {c: sum(1 for d in found.values() if d["category"] == c) for c in sorted({d["category"] for d in found.values()})}}
