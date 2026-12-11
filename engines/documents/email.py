"""Plain-text e-mail: headers, body and quoted earlier messages are different things.

Treating a saved e-mail as one block of prose causes two errors seen in testing: 'Date:' header lines of two
messages look like the same sentence with different times (a false conflict), and a reply that quotes an earlier
message looks like a second, independent source for it. This module separates the three parts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from email.utils import getaddresses, parsedate_to_datetime

_HDR = re.compile(r"^(From|To|Cc|Bcc|Date|Sent|Subject|Reply-To):[ \t]*(.*)$", re.I)
_QUOTE = re.compile(r"^\s*>")
_ATTRIB = re.compile(r"^\s*(On .{5,80} wrote:|-{2,} ?Original Message ?-{2,}|From: .+)$", re.I)


@dataclass
class Email:
    sender: tuple[str, str]            # (display name, address)
    recipients: list[tuple[str, str]]
    cc: list[tuple[str, str]]
    subject: str
    date_raw: str
    date_iso: str | None               # with UTC offset when the header carries one
    header_start: int                  # character offsets of the header block in the original text
    header_end: int
    quoted_spans: list[tuple[int, int]]  # character spans that are quoted earlier messages


def parse(text: str) -> Email | None:
    """Returns None unless the text starts (within its first few lines) with a From/To/Date/Subject header block."""
    lines = text.split("\n")
    pos, offs = 0, []
    for ln in lines:
        offs.append(pos)
        pos += len(ln) + 1
    start = next((i for i, ln in enumerate(lines[:8]) if _HDR.match(ln.strip())), None)
    if start is None:
        return None
    h: dict[str, str] = {}
    i = start
    while i < len(lines) and (m := _HDR.match(lines[i].strip())):
        h[m[1].lower()] = m[2].strip()
        i += 1
    if "from" not in h or not ({"to", "date", "sent", "subject"} & set(h)) or len(h) < 3:
        return None
    raw = h.get("date") or h.get("sent") or ""
    iso = None
    try:
        iso = parsedate_to_datetime(raw).isoformat() if raw else None
    except (TypeError, ValueError, IndexError):
        iso = None
    spans, j, in_original = [], i, False
    while j < len(lines):
        if _QUOTE.match(lines[j]) or in_original:
            k = j
            while k < len(lines) and (in_original or _QUOTE.match(lines[k]) or not lines[k].strip()):
                k += 1
            end = offs[k] if k < len(lines) else len(text)
            if text[offs[j]:end].strip():
                spans.append((offs[j], end))
            j = k
        elif j > i and _ATTRIB.match(lines[j]) and not lines[j].lower().startswith("from:") or (j > i + 1 and lines[j].lower().startswith("from:")):
            in_original = True       # "On ... wrote:" / "--- Original Message ---": everything below is the earlier message
        else:
            j += 1
    one = lambda v: (getaddresses([v]) or [("", "")])[0]  # noqa: E731
    return Email(sender=one(h["from"]), recipients=getaddresses([h.get("to", "")]), cc=getaddresses([h.get("cc", "")]),
                 subject=h.get("subject", ""), date_raw=raw, date_iso=iso, header_start=offs[start],
                 header_end=offs[i] if i < len(lines) else len(text), quoted_spans=spans)


def part_of(e: Email, start: int | None, end: int | None) -> str:
    """Which part a passage at [start, end) belongs to: 'header', 'quoted' or 'body'."""
    if start is None or end is None:
        return "body"
    mid = (start + end) / 2
    if e.header_start <= mid < e.header_end:
        return "header"
    if any(a <= mid < b for a, b in e.quoted_spans):
        return "quoted"
    return "body"
