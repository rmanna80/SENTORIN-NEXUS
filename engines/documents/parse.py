"""Document parsing to page-level text with provenance.

Parsers only read. Macros, scripts, embedded objects, external links and remote
resources are never executed or fetched. Extracted text is data; it is never
interpreted as instructions anywhere in the system."""
from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MAX_CHARS_PER_PAGE = 400_000
MAX_ROWS = 20_000


@dataclass
class Page:
    number: int
    text: str
    method: str
    tables: list = field(default_factory=list)  # list of {"columns": [...], "rows": [[...]]}


@dataclass
class Parsed:
    title: str
    pages: list[Page]
    notes: list[str] = field(default_factory=list)


def _title_from_text(text: str, fallback: str) -> str:
    for line in text.splitlines():
        line = line.strip(" #*\t")
        if 3 <= len(line) <= 160:
            return line
    return fallback


def parse_pdf(path: Path, ocr_lang: str = "eng") -> Parsed:
    import pymupdf
    from PIL import Image

    from engines.vision.ocr import ocr_page_text

    pages, notes = [], []
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            return Parsed(path.name, [], ["password-protected PDF: no text extracted"])
        meta_title = (doc.metadata or {}).get("title") or ""
        carry = None
        for i, page in enumerate(doc, start=1):
            # Text blocks preserve paragraph boundaries; plain "text" output glues headings to the next sentence.
            tables, boxes, carry = _pdf_tables(page, carry)
            # Text blocks preserve paragraph boundaries; plain "text" output glues headings to the next sentence.
            # Blocks inside a table are left out of the prose: their content is carried by the table rows below.
            blocks = [b[4].strip() for b in page.get_text("blocks", sort=True) if b[6] == 0 and b[4].strip()
                      and not any(x0 <= (b[0] + b[2]) / 2 <= x1 and y0 <= (b[1] + b[3]) / 2 <= y1 for x0, y0, x1, y1 in boxes)]
            text = "\n\n".join(blocks)
            method = "pdf-native-text"
            if len(text.strip()) < 20 and not tables:
                pix = page.get_pixmap(dpi=200)
                img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                text = ocr_page_text(img, ocr_lang)
                method = "ocr-tesseract@200dpi"
                if not text.strip():
                    notes.append(f"page {i}: no text layer and OCR found no legible text")
            text = text[:MAX_CHARS_PER_PAGE] + "".join(table_text(k, t) for k, t in enumerate(tables, start=1))
            pages.append(Page(i, text, method, tables))
    first = pages[0].text if pages else ""
    return Parsed(meta_title or _title_from_text(first, path.name), pages, notes)


TABLE_MARK = "\n\n[table "


def table_text(k: int, t: dict) -> str:
    """A table inside a page, written the same way a spreadsheet page is: one line per row."""
    lines = [f"[table {k}] columns: " + " | ".join(t["columns"])]
    lines += [f"row {i}: " + "; ".join(f"{c}={v}" for c, v in zip(t["columns"], r, strict=False) if v != "") for i, r in enumerate(t["rows"], start=1)]
    return "\n\n" + "\n".join(lines)


_CELL_NUM = re.compile(r"^[\s$£€()\-+]*[\d][\d,.\s:/\-]*[%)]?$")


def _clean(rows: list[list]) -> list[list[str]]:
    return [[" ".join(str(c or "").split()) for c in r] for r in rows]


def _lines(page) -> list[list[tuple]]:
    """Words grouped into lines (top to bottom), each line left to right."""
    words = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines: list[list] = []
    for w in words:
        mid = (w[1] + w[3]) / 2
        if lines and abs(mid - lines[-1][0]) <= 2.5:
            lines[-1][1].append(w)
        else:
            lines.append([mid, [w]])
    return [sorted(ws, key=lambda w: w[0]) for _, ws in lines]


def _cells(ws: list[tuple]) -> list[str]:
    """Words on one line joined wherever the gap is about a space wide: a rough count of cells, used only to tell
    table lines from prose."""
    out: list[list] = []
    for w in ws:
        if out and w[0] - out[-1][0] <= max(4.0, 0.55 * (w[3] - w[1])):
            out[-1] = [w[2], out[-1][1] + " " + w[4]]
        else:
            out.append([w[2], w[4]])
    return [c[1] for c in out]


def _layout_table(page, carry: dict | None) -> tuple[dict | None, tuple | None, dict | None]:
    """A table set out in columns without ruling lines (typical of statements).

    The header is the first line of three or more short, non-numeric labels followed by a line containing a number or
    a date. Column boundaries are the vertical strips of white space that no row's text crosses. A strip of text with
    no heading above it belongs to the heading on its left (a date and its time). A page with no header continues the
    previous page's table when its lines fit those columns. Returns (table, bounding box, layout for the next page)."""
    lines = [ln for ln in _lines(page) if ln]
    is_num = lambda c: bool(_CELL_NUM.match(c))  # noqa: E731
    cells = [_cells(ln) for ln in lines]
    start = next((k for k in range(min(25, len(lines) - 1)) if len(cells[k]) >= 3 and all(len(c) <= 30 and not is_num(c) for c in cells[k])
                  and len(cells[k + 1]) >= 3 and any(is_num(c) for c in cells[k + 1])), None)
    if start is None and not (carry and lines and len(cells[0]) >= 3 and any(is_num(c) for c in cells[0])):
        return None, None, None
    body_from = 0 if start is None else start + 1
    body = []
    for ln, cs in zip(lines[body_from:], cells[body_from:], strict=True):
        if len(cs) < 2:
            break                                   # prose after the table
        body.append(ln)
    if not body:
        return None, None, None
    if start is None:
        segs, names = carry["segs"], carry["names"]
    else:
        spans = sorted((w[0], w[2]) for ln in body for w in ln)
        strips: list[list[float]] = []
        for x0, x1 in spans:
            if strips and x0 <= strips[-1][1] + 1.5:
                strips[-1][1] = max(strips[-1][1], x1)
            else:
                strips.append([x0, x1])
        owner = lambda w, ss: min(range(len(ss)), key=lambda j: 0 if ss[j][0] - 1 <= (w[0] + w[2]) / 2 <= ss[j][1] + 1 else min(abs(w[0] - ss[j][0]), abs(w[2] - ss[j][1])) + 1)  # noqa: E731
        heads: dict[int, list[str]] = {}
        for w in lines[start]:
            heads.setdefault(owner(w, strips), []).append(w[4])
        segs, names = [], []
        for j, st in enumerate(strips):
            if j in heads or not segs:
                segs.append(list(st))
                names.append(" ".join(heads.get(j, [])))
            else:
                segs[-1][1] = st[1]                # no heading above this strip: it belongs to the column on its left
    place = lambda w: min(range(len(segs)), key=lambda j: 0 if segs[j][0] - 1 <= (w[0] + w[2]) / 2 <= segs[j][1] + 1 else min(abs(w[0] - segs[j][0]), abs(w[2] - segs[j][1])) + 1)  # noqa: E731
    rows = []
    for ln in body:
        r = [""] * len(segs)
        for w in ln:
            j = place(w)
            r[j] = (r[j] + " " + w[4]).strip()
        rows.append(r)
    numeric = [sum(is_num(r[j]) for r in rows if r[j]) / max(1, sum(1 for r in rows if r[j])) for j in range(len(segs))]
    if len(segs) < 3 or not all(names) or len(rows) < (1 if start is None else 4) or max(numeric, default=0) < 0.8:
        return None, None, None
    top = (min(w[1] for w in lines[start]) if start is not None else min(w[1] for w in body[0])) - 1
    return ({"columns": names, "rows": rows[:MAX_ROWS], "source": "pdf-text-layout"},
            (0, top, page.rect.width, max(w[3] for w in body[-1]) + 1), {"segs": segs, "names": names})


def _pdf_tables(page, carry: dict | None = None) -> tuple[list[dict], list[tuple[float, float, float, float]], dict | None]:
    """Tables on a PDF page: ruled tables as drawn, otherwise one table recognised from column layout."""
    out, boxes = [], []
    try:
        for t in (list(page.find_tables().tables[:8]) if page.get_drawings() else []):
            rows = [r for r in _clean(t.extract()) if any(r)]
            if len(rows) < 2:
                continue
            # A title that spans the table ("... DISCLOSURE REPORT", "Calendar Year - 2012") is not the header: the header
            # is the first of the opening rows in which at least half the columns are filled. Seen on a real disclosure report.
            width = max(len(r) for r in rows)
            h = next((k for k, r in enumerate(rows[:5]) if sum(1 for c in r if c) >= max(2, width / 2)), 0)
            if len(rows) - h < 2:
                h = 0
            rows = rows[h:]
            out.append({"columns": [h or f"column {j + 1}" for j, h in enumerate(rows[0])], "rows": rows[1:1 + MAX_ROWS], "source": "pdf-ruled"})
            boxes.append(tuple(t.bbox))
        if not out:
            table, box, carry = _layout_table(page, carry)
            if table:
                return [table], [box], carry
            return [], [], None
    except Exception:  # noqa: BLE001 - table detection is best effort; the page text is still returned
        return [], [], None
    return out, boxes, None


def parse_docx(path: Path) -> Parsed:
    import docx

    d = docx.Document(str(path))
    paras = [p.text for p in d.paragraphs]
    tables = []
    for t in d.tables[:20]:
        rows = [[c.text.strip() for c in r.cells] for r in t.rows]
        if rows:
            tables.append({"columns": rows[0], "rows": rows[1:500]})
            paras.append("\n".join(" | ".join(r) for r in rows))
    text = "\n\n".join(p for p in paras if p.strip())
    title = d.core_properties.title or _title_from_text(text, path.name)
    # DOCX has no fixed pagination; the whole body is reported as page 1 and passages carry ordinals.
    return Parsed(title, [Page(1, text[:MAX_CHARS_PER_PAGE * 4], "docx-xml", tables)],
                  ["DOCX has no fixed pagination: citations reference paragraph ordinals on logical page 1"])


def _decode(raw: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("cp1252", errors="replace"), "cp1252(replace)"


def parse_text(path: Path) -> Parsed:
    text, enc = _decode(path.read_bytes())
    return Parsed(_title_from_text(text, path.name), [Page(1, text[:MAX_CHARS_PER_PAGE * 4], f"plain-text/{enc}")])


def _frame_to_page(df, number: int, label: str, method: str) -> Page:
    df = df.head(MAX_ROWS)
    cols = [str(c) for c in df.columns]
    rows = [["" if v != v or v is None else str(v) for v in r] for r in df.itertuples(index=False, name=None)]
    lines = [f"[{label}] columns: " + " | ".join(cols)]
    lines += [f"row {i}: " + "; ".join(f"{c}={v}" for c, v in zip(cols, r, strict=True) if v != "") for i, r in enumerate(rows, start=1)]
    return Page(number, "\n".join(lines), method, [{"columns": cols, "rows": rows, "sheet": label}])


_CSV_DELIMS = (",", ";", "\t", "|")


def csv_table_start(text: str, probe: int = 60) -> tuple[int, str | None]:
    """Character offset where the table starts in a CSV export, and its delimiter (None: let the reader guess).

    Exports often open with a title, a banner or '#' comment lines. Sniffing the delimiter over those lines picks the
    space, and every real row is then split on spaces. The table is taken to start at the first line that has the
    most common field count (above 1) for the delimiter that gives the most lines that count; earlier lines are kept
    as text before the table."""
    lines = text.splitlines(keepends=True)[:probe]
    # '#' lines are not skipped outright: phone-extraction exports name their first column "#"
    body = [i for i, ln in enumerate(lines) if ln.strip()]
    best: tuple[int, int, str] | None = None
    for d in _CSV_DELIMS:
        widths = {i: len(next(csv.reader([lines[i]], delimiter=d), [])) for i in body}
        common = Counter(w for w in widths.values() if w > 1).most_common(1)
        if common and (best is None or (common[0][1], common[0][0]) > best[:2]):
            best = (common[0][1], common[0][0], d)
    if best is None:
        return 0, None
    count, width, d = best
    first = next(i for i in body if len(next(csv.reader([lines[i]], delimiter=d), [])) == width)
    return sum(len(ln) for ln in lines[:first]), d


def parse_csv(path: Path, name: str = "") -> Parsed:
    import pandas as pd

    text, _ = _decode(path.read_bytes())
    start, sep = csv_table_start(text)
    df = pd.read_csv(io.StringIO(text[start:]), dtype=str, keep_default_na=False, on_bad_lines="skip", engine="python", sep=sep)
    df = df.fillna("")
    comments: list[str] = []
    if len(df.columns) > 1:        # a whole-line '#' comment inside or after the table is not a row; its text is kept
        comment = df.iloc[:, 0].str.lstrip().str.startswith("#") & (df.iloc[:, 1:] == "").all(axis=1)
        comments = list(df.iloc[:, 0][comment])
        df = df[~comment]
    page = _frame_to_page(df, 1, "table", "csv")
    before = text[:start].strip()
    if before:                     # a title or banner above the table: kept, searchable, not mistaken for rows
        page.text = "[before the table] " + before + "\n" + page.text
    page.text += "".join(f"\n[comment line] {c}" for c in comments)
    return Parsed(name or path.name, [page])


def parse_xlsx(path: Path) -> Parsed:
    import pandas as pd

    sheets = pd.read_excel(path, sheet_name=None, dtype=str, engine="openpyxl")  # values only; formulas are not evaluated
    pages = [_frame_to_page(df.fillna(""), i, name, "xlsx-openpyxl") for i, (name, df) in enumerate(sheets.items(), start=1)]
    return Parsed(path.name, pages, ["each worksheet is reported as one logical page"])


def parse_json(path: Path) -> Parsed:
    text, _ = _decode(path.read_bytes())
    obj = json.loads(text)
    return Parsed(path.name, [Page(1, json.dumps(obj, indent=1, ensure_ascii=False)[:MAX_CHARS_PER_PAGE * 4], "json")])


PARSERS = {"pdf": parse_pdf, "docx": parse_docx, "txt": parse_text, "csv": parse_csv, "xlsx": parse_xlsx, "json": parse_json}


def parse(path: Path, detected_type: str, ocr_lang: str = "eng", display_name: str = "") -> Parsed:
    """``path`` may be a temporary plaintext copy; ``display_name`` is the evidence's original file name
    (temporary names must never leak into extracted text or titles)."""
    fn = PARSERS.get(detected_type)
    if fn is None:
        raise ValueError(f"no document parser for type {detected_type}")
    parsed = fn(path, ocr_lang) if detected_type == "pdf" else fn(path)
    if parsed.title == path.name and display_name:
        parsed.title = display_name
    return parsed


# ----------------------------------------------------------------------------- passages

_PARA = re.compile(r"\n\s*\n")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
_ABBR = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Det|Sgt|Lt|Capt|Ofc|Cpl|Insp|No|approx|vs|e\.g|i\.e)\.$", re.I)


def split_passages(text: str, max_len: int = 900) -> list[tuple[int, int, str]]:
    """(char_start, char_end, text) paragraphs; long paragraphs are split on sentence boundaries."""
    out, pos = [], 0
    for chunk in _PARA.split(text):
        start = text.find(chunk, pos) if chunk else pos
        pos = start + len(chunk)
        body = chunk.strip()
        if len(body) < 3:
            continue
        s0 = start + (len(chunk) - len(chunk.lstrip()))
        if len(body) <= max_len:
            out.append((s0, s0 + len(body), body))
            continue
        buf_start, buf = s0, ""
        for sent_start, sent in split_sentences_with_offsets(body):
            if buf and len(buf) + len(sent) + 1 > max_len:
                out.append((buf_start, buf_start + len(buf), buf))
                buf = ""
            if not buf:
                buf_start, buf = s0 + sent_start, sent
            else:
                buf = f"{buf} {sent}"
        if buf:
            out.append((buf_start, buf_start + len(buf), buf))
    return out


def split_sentences_with_offsets(text: str) -> list[tuple[int, str]]:
    parts, last = [], 0
    for m in _SENT.finditer(text):
        cand = text[last:m.start()]
        if _ABBR.search(cand):
            continue
        parts.append((last, cand))
        last = m.end()
    parts.append((last, text[last:]))
    out = []
    for off, s in parts:
        for line_off, line in _split_lines(s):
            if len(line.strip()) >= 3:
                lead = len(line) - len(line.lstrip())
                out.append((off + line_off + lead, " ".join(line.split())))
    return out


def _split_lines(s: str) -> list[tuple[int, str]]:
    """Structured records (row N: ...; list items) stay separate; wrapped prose lines are joined."""
    if "\n" not in s:
        return [(0, s)]
    lines = s.split("\n")
    structured = sum(1 for ln in lines if re.match(r"\s*(row \d+:|[-*•]\s|\d+[.)]\s|\[)", ln)) >= max(2, len(lines) // 2)
    if not structured:
        return [(0, s)]
    out, pos = [], 0
    for ln in lines:
        out.append((pos, ln))
        pos += len(ln) + 1
    return out


def split_sentences(text: str) -> list[str]:
    return [s for _, s in split_sentences_with_offsets(text)]
