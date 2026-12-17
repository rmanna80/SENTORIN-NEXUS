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
    std = _rfc822(text, lines, offs)
    if std is not None:
        return std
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


_ANY_HDR = re.compile(r"^[A-Za-z][A-Za-z0-9-]{1,40}:(?:\s|$)")


def _quoted_spans(lines: list[str], offs: list[int], first: int, text: str) -> list[tuple[int, int]]:
    """Character spans of quoted earlier messages: '>' lines, and everything below 'On ... wrote:' or an
    'Original Message' / 'Forwarded by' divider."""
    spans, j = [], first
    while j < len(lines):
        ln = lines[j]
        if re.match(r"^\s*(?:-{2,} ?(?:Original Message|Forwarded (?:by|message)).*|On .{5,80} wrote:)\s*-*$", ln, re.I):
            if text[offs[j]:].strip():
                spans.append((offs[j], len(text)))
            break
        if _QUOTE.match(ln):
            k = j
            while k < len(lines) and (_QUOTE.match(lines[k]) or not lines[k].strip()):
                k += 1
            end = offs[k] if k < len(lines) else len(text)
            if text[offs[j]:end].strip():
                spans.append((offs[j], end))
            j = k
        else:
            j += 1
    return spans


def _rfc822(text: str, lines: list[str], offs: list[int]) -> Email | None:
    """A message saved in internet-mail format: a block of 'Name: value' header lines (which may continue on indented
    lines, in any order, with many headers this system does not use), then a blank line, then the body. Parsed with
    Python's standard e-mail library. Found by testing on a real mailbox, where reading only From/To/Date/Subject
    lines got the subject right in 62% of messages and the end of the headers right in none."""
    if not lines or not _ANY_HDR.match(lines[0]):
        return None
    end = next((i for i, ln in enumerate(lines) if not ln.strip()), len(lines))
    block = lines[:end]
    if end < 3 or not all(_ANY_HDR.match(ln) or ln[:1] in (" ", "\t") for ln in block):
        return None
    from email import message_from_string, policy

    msg = message_from_string("\n".join(block) + "\n\n", policy=policy.compat32)
    if not msg.get("From") or not (msg.get("To") or msg.get("Date") or msg.get("Subject")):
        return None
    one_line = lambda v: " ".join(str(v or "").split())  # noqa: E731
    raw = one_line(msg.get("Date"))
    try:
        iso = parsedate_to_datetime(raw).isoformat() if raw else None
    except (TypeError, ValueError, IndexError):
        iso = None
    sender = (getaddresses([one_line(msg.get("From"))]) or [("", "")])[0]
    xfrom = one_line(msg.get("X-From"))            # some archives keep the display name in a separate header
    if not sender[0] and xfrom and "@" not in xfrom and "<" not in xfrom:
        sender = (xfrom.strip('"'), sender[1])
    header_end = offs[end] if end < len(lines) else len(text)
    return Email(sender=sender, recipients=getaddresses([one_line(v) for v in msg.get_all("To", [])]),
                 cc=getaddresses([one_line(v) for v in msg.get_all("Cc", [])]), subject=one_line(msg.get("Subject")), date_raw=raw, date_iso=iso,
                 header_start=0, header_end=header_end, quoted_spans=_quoted_spans(lines, offs, end, text))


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
