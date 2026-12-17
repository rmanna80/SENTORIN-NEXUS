#!/usr/bin/env python3
"""Measurements on REAL public data (fetch it first: python scripts/fetch_public_data.py).

    python -m evaluations.run_public [--dir data/public] [--receipts 40]

What each part can and cannot show:

  pdf_tables   cell-by-cell comparison with the answers shipped by the tabula-java project. A real accuracy figure,
               for these 11 PDFs.
  email        agreement with Python's standard e-mail parser on a real mailbox. Shows the system handles real
               messages without losing headers; it is not an independent accuracy figure for internet-format mail,
               because the system now uses that same parser for it.
  ledger       how many patterns the record checks report on a real city payment ledger. There is no answer key:
               the count is a measure of review burden, and each result was read by hand (see docs/REAL_DATA.md).
  receipts     whether the known total and date of each real scanned receipt appear in the text the OCR read.

None of this is case evidence and none of it measures whether findings are right about a real investigation.
"""
from __future__ import annotations

import argparse
import collections
import csv
import email as stdmail
import email.utils
import glob
import json
import os
import re
import resource
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
norm = lambda s: " ".join(str(s).replace("\r", " ").split())  # noqa: E731


def pdf_tables(base: Path) -> dict:
    from engines.documents import parse

    d = base / "tabula-java/src/test/resources/technology/tabula"
    files, exp_all, hit_all = [], 0, 0
    for c in sorted(glob.glob(str(d / "csv/*.csv"))):
        pdf = d / (Path(c).stem + ".pdf")
        if not pdf.exists():
            continue
        exp = collections.Counter(norm(x) for r in csv.reader(open(c, encoding="utf-8", errors="replace")) for x in r if norm(x))
        try:
            pages = parse.parse_pdf(pdf).pages
        except Exception as e:  # noqa: BLE001
            files.append({"file": pdf.name, "error": repr(e)[:120], "expected_cells": sum(exp.values()), "matched": 0})
            exp_all += sum(exp.values())
            continue
        got = collections.Counter(norm(x) for pg in pages for t in pg.tables for r in ([t["columns"]] + t["rows"]) for x in r if norm(x))
        hit = sum(min(n, got[k]) for k, n in exp.items())
        text = norm(" ".join(pg.text for pg in pages))
        files.append({"file": pdf.name, "pages": len(pages), "tables_found": sum(len(pg.tables) for pg in pages),
                      "kind": sorted({t["source"] for pg in pages for t in pg.tables}), "expected_cells": sum(exp.values()), "matched": hit,
                      "share": round(hit / sum(exp.values()), 3), "expected_cells_present_in_page_text": round(sum(n for k, n in exp.items() if k in text) / sum(exp.values()), 3)})
        exp_all += sum(exp.values())
        hit_all += hit
    ruled = [f for f in files if f.get("kind") == ["pdf-ruled"] and f.get("share", 0) > 0.5]
    return {"files": files, "expected_cells": exp_all, "matched": hit_all, "share": round(hit_all / max(1, exp_all), 3),
            "ruled_tables_only": {"files": len(ruled), "share": round(sum(f["matched"] for f in ruled) / max(1, sum(f["expected_cells"] for f in ruled)), 3)},
            "not_read_as_tables": [f["file"] for f in files if f.get("share", 0) <= 0.5]}


def email(base: Path) -> dict:
    from engines.documents import email as em

    c: collections.Counter = collections.Counter()
    t0 = time.time()
    for f in sorted(p for p in glob.glob(str(base / "enron-mail/**/*"), recursive=True) if os.path.isfile(p)):
        text = open(f, encoding="latin-1").read()
        ref = stdmail.message_from_string(text)
        c["messages"] += 1
        try:
            e = em.parse(text)
        except Exception:  # noqa: BLE001
            c["crashed"] += 1
            continue
        if e is None:
            c["not_recognised_as_email"] += 1
            continue
        c["sender_agrees"] += e.sender[1].lower() == stdmail.utils.parseaddr(ref.get("From", ""))[1].lower()
        c["subject_agrees"] += norm(ref.get("Subject") or "") == norm(e.subject)
        c["recipients_agree"] += sorted(a.lower() for _, a in e.recipients) == sorted(a.lower() for _, a in stdmail.utils.getaddresses(ref.get_all("To", [])))
        c["header_boundary_correct"] += abs(e.header_end - (text.find("\n\n") + 1)) <= 2
        c["with_quoted_or_forwarded_text"] += bool(e.quoted_spans)
    return {**c, "seconds": round(time.time() - t0, 1),
            "before_0_7_0": {"subject_agrees": 1470, "recipients_agree": 1312, "header_boundary_correct": 0, "of": 2364}}


def ledger(base: Path) -> dict:
    from engines.records import tables as rt

    f = base / "checkbook-la-watchdog/csv/eCheckbook Data.csv"
    rows = list(csv.reader(open(f, encoding="utf-8", errors="replace")))
    t0 = time.time()
    t = rt.profile("la#1", f.name, rows[0], rows[1:])
    checks = rt.run_checks([t], [])
    return {"file": f.name, "rows": len(rows) - 1, "kind": t.kind, "party_column": t.columns[t.party_index] if t.party_index is not None else None,
            "columns_read": {c: r for c, r in t.roles.items() if r != "category"}, "columns_read_as_categories": sum(1 for r in t.roles.values() if r == "category"),
            "patterns_reported": [{"category": c.category, "statement": c.description} for c in checks], "seconds": round(time.time() - t0, 1),
            "before_0_7_0_first_20000_rows": {"shared_account": 21, "note": "budget codes were read as bank accounts and the department as the payee; "
                                              "with only the payee corrected, 11 standing monthly charges were reported as amounts just below a limit"}}


def receipts(base: Path, limit: int) -> dict:
    from PIL import Image

    from engines.vision import ocr

    alnum = lambda s: re.sub(r"[^A-Z0-9]", "", str(s).upper())  # noqa: E731
    c: collections.Counter = collections.Counter()
    t0, biggest = time.time(), 0
    for f in sorted(glob.glob(str(base / "ICDAR-2019-SROIE/data/img/*.jpg")))[:limit]:
        key = json.load(open(f.replace("/img/", "/key/").replace(".jpg", ".json")))
        im = Image.open(f).convert("RGB")
        biggest = max(biggest, im.width * im.height)
        text = alnum(" ".join(ln.text for ln in ocr.ocr_image(im)[0]))
        c["receipts"] += 1
        for k in ("total", "date", "company"):
            c[f"{k}_read"] += bool(key.get(k)) and alnum(key[k]) in text
    n = max(1, c["receipts"])
    return {**c, "seconds_per_receipt": round((time.time() - t0) / n, 1), "largest_image_megapixels": round(biggest / 1e6, 1),
            "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            "before_0_7_0": "a 35-megapixel scan took 55 s and 5.5 GB of memory; the run of 40 was stopped by the operating system for lack of memory"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", type=Path, default=ROOT / "data/public")
    ap.add_argument("--receipts", type=int, default=40)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    out: dict = {"run_at": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"), "data": "real public data fetched by scripts/fetch_public_data.py; not case evidence"}
    for name, fn in (("pdf_tables", lambda: pdf_tables(a.dir)), ("email", lambda: email(a.dir)), ("ledger", lambda: ledger(a.dir)), ("receipts", lambda: receipts(a.dir, a.receipts))):
        if a.only and name not in a.only.split(","):
            continue
        print("running", name, flush=True)
        out[name] = fn()
    dest = ROOT / "evaluations/results/public_latest.json"
    if a.only and dest.exists():
        out = {**json.loads(dest.read_text()), **out}
    dest.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: (v if k not in ("pdf_tables",) else {x: v[x] for x in ("expected_cells", "matched", "share", "ruled_tables_only", "not_read_as_tables")}) for k, v in out.items()}, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
