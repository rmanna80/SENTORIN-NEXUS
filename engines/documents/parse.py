"""Document parsing to page-level text with provenance.

Parsers only read. Macros, scripts, embedded objects, external links and remote
resources are never executed or fetched. Extracted text is data; it is never
interpreted as instructions anywhere in the system."""
from __future__ import annotations

import io
import json
import re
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
        for i, page in enumerate(doc, start=1):
            # Text blocks preserve paragraph boundaries; plain "text" output glues headings to the next sentence.
            blocks = [b[4].strip() for b in page.get_text("blocks", sort=True) if b[6] == 0 and b[4].strip()]
            text = "\n\n".join(blocks)
            method = "pdf-native-text"
            if len(text.strip()) < 20:
                pix = page.get_pixmap(dpi=200)
                img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                text = ocr_page_text(img, ocr_lang)
                method = "ocr-tesseract@200dpi"
                if not text.strip():
                    notes.append(f"page {i}: no text layer and OCR found no legible text")
            tables = []
            try:
                # table detection is expensive; ruled tables always come with vector drawings, so skip pages without any
                for t in (page.find_tables().tables[:8] if page.get_drawings() else []):
                    rows = t.extract()
                    if rows and len(rows) > 1:
                        tables.append({"columns": [str(c or "") for c in rows[0]],
                                       "rows": [[str(c or "") for c in r] for r in rows[1:200]]})
            except Exception:
                pass
            pages.append(Page(i, text[:MAX_CHARS_PER_PAGE], method, tables))
    first = pages[0].text if pages else ""
    return Parsed(meta_title or _title_from_text(first, path.name), pages, notes)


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


def parse_csv(path: Path, name: str = "") -> Parsed:
    import pandas as pd

    text, _ = _decode(path.read_bytes())
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, on_bad_lines="skip", engine="python", sep=None)
    return Parsed(name or path.name, [_frame_to_page(df, 1, "table", "csv")])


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
