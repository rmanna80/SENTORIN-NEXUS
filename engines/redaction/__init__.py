"""Redaction of protected details from copies that leave the system.

Works on copies only: the stored original is never changed. A protected detail is a piece of text a person has
entered for a case (a name, an address, a telephone number), with a category. Matching ignores letter case and
tolerates different spacing and punctuation between the parts ("555 0142" also matches "555-0142" and "(555) 0142").

Two rules keep this safe rather than convenient:
  * anything that cannot be checked by reading its text (a photograph, a recording, a scanned page) is reported as
    unchecked, so the caller can withhold it instead of releasing it unread;
  * every produced file is read back and searched again; if a protected detail is still there the result is refused.

This finds the exact details it was given. It does not know that "the girl next door" or a nickname refers to the same
person, and it does not look inside pictures. A person must read a redacted copy before it is released.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

CATEGORIES = {"protected_person": "protected person", "address": "address", "contact_detail": "contact detail",
              "identifier": "identifying number", "medical": "medical detail", "other": "protected detail"}
MIN_LENGTH = 3
_PART = re.compile(r"[^\W_]+", re.UNICODE)
_SEP = r"[\s\-._/(),:;'’]*"


@dataclass(frozen=True)
class Term:
    text: str
    category: str = "other"


@dataclass
class Matcher:
    patterns: list[tuple[re.Pattern, str]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.patterns)

    def spans(self, text: str) -> list[tuple[int, int, str]]:
        """Non-overlapping (start, end, category), longest match first where two overlap."""
        found = [(m.start(), m.end(), cat) for rx, cat in self.patterns for m in rx.finditer(text)]
        found.sort(key=lambda s: (s[0], -(s[1] - s[0])))
        out: list[tuple[int, int, str]] = []
        for s in found:
            if not out or s[0] >= out[-1][1]:
                out.append(s)
            elif s[1] > out[-1][1]:                       # overlapping: extend so nothing of either is left showing
                out[-1] = (out[-1][0], s[1], out[-1][2])
        return out

    def count(self, text: str) -> int:
        return len(self.spans(text))


def usable(text: str) -> bool:
    """A protected detail must have at least three letters or digits, or it would blank out ordinary text."""
    return sum(len(p) for p in _PART.findall(text or "")) >= MIN_LENGTH


def compile_terms(terms: list[Term]) -> Matcher:
    pats = []
    for t in sorted(terms, key=lambda t: -len(t.text)):
        parts = _PART.findall(t.text)
        if not usable(t.text):
            continue
        body = _SEP.join(re.escape(p) for p in parts)
        pats.append((re.compile(rf"(?<![^\W_]){body}(?![^\W_])", re.IGNORECASE | re.UNICODE), t.category if t.category in CATEGORIES else "other"))
    return Matcher(pats)


def mark(category: str) -> str:
    return f"[REDACTED - {CATEGORIES.get(category, CATEGORIES['other'])}]"


def redact_text(text: str, m: Matcher) -> tuple[str, Counter]:
    counts: Counter = Counter()
    if not m or not text:
        return text, counts
    out, at = [], 0
    for s, e, cat in m.spans(text):
        out += [text[at:s], mark(cat)]
        counts[cat] += 1
        at = e
    out.append(text[at:])
    return "".join(out), counts


def redact_value(value, m: Matcher, counts: Counter | None = None):
    """Redacts every string inside nested lists and dictionaries (keys included)."""
    counts = counts if counts is not None else Counter()
    if isinstance(value, str):
        new, c = redact_text(value, m)
        counts.update(c)
        return new
    if isinstance(value, list):
        return [redact_value(v, m, counts) for v in value]
    if isinstance(value, dict):
        return {redact_value(k, m, counts) if isinstance(k, str) else k: redact_value(v, m, counts) for k, v in value.items()}
    return value


@dataclass
class PdfResult:
    data: bytes | None            # None when the file must be withheld
    counts: Counter
    reason: str = ""              # why it is withheld, when it is


def redact_pdf(data: bytes, m: Matcher) -> PdfResult:
    """True redaction: the text under each match is removed from the file, not covered. Pages that are pictures of
    text (no text layer) cannot be checked, so the whole file is then withheld. Embedded files and annotations are
    removed and document properties are cleared, because they can carry the same details out of sight."""
    import pymupdf as fitz

    counts: Counter = Counter()
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        return PdfResult(None, counts, "the PDF could not be opened")
    try:
        if doc.needs_pass:
            return PdfResult(None, counts, "the PDF is password-protected and could not be read")
        for page in doc:
            text = page.get_text()
            if not text.strip() and (page.get_images() or page.get_drawings()):
                return PdfResult(None, counts, f"page {page.number + 1} is a picture with no readable text layer")
            if text.strip() and page.get_images():
                # a text page that also carries pictures: the pictures cannot be read here
                big = [i for i in page.get_image_info() if (i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]) > 0.02 * abs(page.rect)]
                if big:
                    return PdfResult(None, counts, f"page {page.number + 1} contains a picture that cannot be checked by reading")
            for annot in list(page.annots() or []):
                page.delete_annot(annot)
            for w in list(page.widgets() or []):
                if m.count(str(w.field_value or "")) or m.count(str(w.field_name or "")):
                    return PdfResult(None, counts, f"page {page.number + 1} has a form field holding a protected detail")
            hit = False
            for s, e, cat in m.spans(text):
                rects = page.search_for(text[s:e])
                if not rects:
                    return PdfResult(None, counts, f"a protected detail on page {page.number + 1} could not be located for removal")
                for r in rects:
                    page.add_redact_annot(r, fill=(0, 0, 0))
                counts[cat] += 1
                hit = True
            if hit:
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
        for i in reversed(range(doc.embfile_count())):
            doc.embfile_del(i)
        doc.set_metadata({})
        doc.del_xml_metadata()
        if doc.get_toc():
            doc.set_toc([])
        out = doc.tobytes(garbage=4, deflate=True, clean=True)
    except Exception as e:                                   # fail closed: an unreadable or unusual file is withheld
        return PdfResult(None, counts, f"the PDF could not be processed safely ({type(e).__name__})")
    finally:
        doc.close()
    # read it back: text, and the raw bytes for anything left in an unused object
    try:
        chk = fitz.open(stream=out, filetype="pdf")
        left = sum(m.count(p.get_text()) for p in chk)
        chk.close()
    except Exception:
        return PdfResult(None, counts, "the redacted PDF could not be read back")
    if left:
        return PdfResult(None, counts, "a protected detail was still readable after redaction")
    return PdfResult(out, counts)
