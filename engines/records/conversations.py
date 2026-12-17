"""Message exports read as conversations.

Input is a table already read from a file (a CSV or spreadsheet of text messages or chat messages, such as the
exports phone-extraction tools produce). Output is the same rows grouped into threads and put in time order, each
message still tied to the row it came from.

Two layouts are understood:
  * a sender column and a recipient column ("From", "To", "Body");
  * one other-party column plus a direction column ("Party", "Direction: Incoming/Outgoing", "Message").
A thread or chat number column groups messages when present; otherwise messages are grouped by the pair of parties.

This reorders and counts what the file says. It does not interpret tone or meaning and assesses nobody. Times are
shown as written in the file; a "(UTC-5)" style suffix is kept as text and not converted.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from engines.records.tables import Table, parse_dt

METHOD = "conversations-v1"
DEVICE = "this device"
_H = lambda pat: re.compile(pat, re.IGNORECASE)  # noqa: E731
H_DIRECTION, H_THREAD = _H(r"direction|\bfolder\b|in/?out"), _H(r"chat\s*#|thread|conversation|chat[ _]?id|\bchat\b$")
H_DELETED, H_APP = _H(r"deleted|recovered"), _H(r"platform|source[ _]?app|\bapp\b|service|^source$|application")
H_TIME, H_DATE = _H(r"\btime\b"), _H(r"\bdate\b")
H_PARTY = _H(r"party|contact|number|phone|participant|correspondent|address|\bname\b")
H_SECONDARY_TIME = _H(r"start|last|deliver|read|receiv|creat|modif|expir")
_TIME_ONLY = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?$")
_TZ = re.compile(r"\s*\(?(?:UTC|GMT)\s*([+-]\d{1,2}(?::?\d{2})?)?\)?\s*$", re.IGNORECASE)
_IN, _OUT = _H(r"^(in|incoming|received|inbox|recv)"), _H(r"^(out|outgoing|sent|outbox)")
_TRUE = _H(r"^(yes|y|true|1|deleted|trash)")


@dataclass
class Message:
    row: int                       # 1-based row in the table
    origin: tuple[str, int]        # (page reference, row number) where the row is written
    sender: str
    recipient: str
    text: str
    when: datetime | None
    when_written: str
    deleted: bool = False
    app: str = ""
    thread: str = ""


@dataclass
class Thread:
    key: str
    table_ref: str
    table_name: str
    participants: list[str]
    messages: list[Message] = field(default_factory=list)

    def facts(self) -> dict:
        dated = [m.when for m in self.messages if m.when]
        by_sender = Counter(m.sender for m in self.messages)
        return {"key": self.key, "table": self.table_name, "participants": self.participants, "messages": len(self.messages),
                "first": min(dated).isoformat(sep=" ") if dated else "", "last": max(dated).isoformat(sep=" ") if dated else "",
                "by_sender": [{"sender": s, "messages": n} for s, n in sorted(by_sender.items(), key=lambda kv: (-kv[1], kv[0]))],
                "marked_deleted": sum(m.deleted for m in self.messages), "undated": len(self.messages) - len(dated),
                "apps": sorted({m.app for m in self.messages if m.app})}


def _find(t: Table, pat: re.Pattern, skip: set[int] = frozenset()) -> int | None:
    return next((i for i, c in enumerate(t.columns) if i not in skip and pat.search(c.strip())), None)


def _clean_dt(v: str) -> tuple[str, str]:
    v = (v or "").strip()
    m = _TZ.search(v)
    return (v[:m.start()].strip(), m[0].strip()) if m and m[0].strip() and m.start() > 0 else (v, "")


def _when_columns(t: Table) -> tuple[int | None, int | None]:
    """(date or date-time column, separate time-of-day column). When a file has several ("Start Time", "Timestamp",
    "Delivered"), the one about the message itself is preferred."""
    cands = [i for i, c in enumerate(t.columns) if t.roles.get(c) == "datetime"]
    if not cands:
        return None, None
    cands.sort(key=lambda i: (bool(H_SECONDARY_TIME.search(t.columns[i])), not re.search(r"timestamp|sent|\bdate\b|\btime\b", t.columns[i], re.I), i))
    di = cands[0]
    stem = re.sub(r"[:\s_-]*(date|time)\s*$", "", t.columns[di].strip(), flags=re.I).lower()
    ti = None
    for i, c in enumerate(t.columns):
        if i == di or not H_TIME.search(c) or t.roles.get(c) == "datetime":
            continue
        vals = [r[i] for r in t.rows[:50] if i < len(r) and r[i].strip()]
        if vals and sum(bool(_TIME_ONLY.match(_clean_dt(v)[0])) for v in vals) >= 0.8 * len(vals):
            if ti is None or re.sub(r"[:\s_-]*(date|time)\s*$", "", c.strip(), flags=re.I).lower() == stem:
                ti = i
    return di, ti


def _text_col(t: Table) -> int | None:
    """The message body: the first text column that is not a "Deleted - message" style flag."""
    return next((i for i, c in enumerate(t.columns) if t.roles.get(c) == "text" and not H_DELETED.search(c)), None)


def is_messages(t: Table) -> bool:
    if _text_col(t) is None:
        return False
    if t.col("party_from") is not None and t.col("party_to") is not None:
        return True
    return _find(t, H_DIRECTION) is not None and _find(t, H_PARTY, {_text_col(t)}) is not None


def read(t: Table) -> list[Thread]:
    """Threads in the table, messages in time order (undated ones last, in file order). Empty if it is not a message table."""
    if not is_messages(t):
        return []
    xi, fi, ti_ = _text_col(t), t.col("party_from"), t.col("party_to")
    diri = _find(t, H_DIRECTION)
    two_sided = fi is not None and ti_ is not None
    pi = None if two_sided else _find(t, H_PARTY, {xi, diri} - {None})
    thi, deli, appi = _find(t, H_THREAD), _find(t, H_DELETED), _find(t, H_APP, {xi} - {None})
    di, tmi = _when_columns(t)
    cell = lambda r, i: r[i].strip() if i is not None and i < len(r) and r[i] is not None else ""  # noqa: E731
    threads: dict[str, Thread] = {}
    people: dict[str, set[str]] = defaultdict(set)
    for n, r in enumerate(t.rows, start=1):
        text = cell(r, xi)
        if two_sided:
            sender, recipient = cell(r, fi) or "(not stated)", cell(r, ti_) or "(not stated)"
        else:
            other, d = cell(r, pi) or "(not stated)", cell(r, diri)
            if _IN.search(d):
                sender, recipient = other, DEVICE
            elif _OUT.search(d):
                sender, recipient = DEVICE, other
            else:
                sender, recipient = f"(direction not stated: {d or 'blank'})", other
        if not text and sender == "(not stated)" and recipient == "(not stated)":
            continue
        raw, tz = _clean_dt(cell(r, di))
        written = " ".join(x for x in (cell(r, di), cell(r, tmi)) if x)
        when = parse_dt(raw)
        if when and tmi is not None and (tm := _clean_dt(cell(r, tmi))[0]) and _TIME_ONLY.match(tm):
            for f in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p"):
                try:
                    tod = datetime.strptime(tm.upper().replace("AM", " AM").replace("PM", " PM").replace("  ", " "), f)
                    when = when.replace(hour=tod.hour, minute=tod.minute, second=tod.second)
                    break
                except ValueError:
                    continue
        tk = cell(r, thi)
        key = f"chat {tk}" if tk else " / ".join(sorted({sender, recipient}, key=str.lower))
        th = threads.get(key)
        if th is None:
            th = threads[key] = Thread(key, t.ref, t.name, [])
        people[key].update((sender, recipient))
        origin = t.origin[n - 1] if n - 1 < len(t.origin) else (t.ref, n)
        th.messages.append(Message(n, origin, sender, recipient, text, when, written + (f" {tz}" if tz and tz not in written else ""),
                                   bool(_TRUE.search(cell(r, deli))) if deli is not None else False, cell(r, appi), tk))
    for key, th in threads.items():
        th.participants = sorted(people[key], key=lambda s: (s == DEVICE, s.lower()))
        th.messages.sort(key=lambda m: (m.when is None, m.when or datetime.min, m.row))
    return sorted(threads.values(), key=lambda th: (-len(th.messages), th.key))


def contact_table(t: Table) -> list[dict]:
    """Who contacts whom in a call log or message table: per pair, how many, first and last, and how many in each
    direction. Counts only; the order is by count so the table can be read against the file."""
    fi, ti_, di = t.col("party_from"), t.col("party_to"), t.col("datetime")
    if fi is None or ti_ is None:
        return []
    dui = t.col("duration")
    agg: dict[tuple[str, str], dict] = {}
    for r in t.rows:
        if max(fi, ti_) >= len(r) or not r[fi].strip() or not r[ti_].strip():
            continue
        a, b = r[fi].strip(), r[ti_].strip()
        k = tuple(sorted((a, b)))
        g = agg.setdefault(k, {"a": k[0], "b": k[1], "count": 0, "a_to_b": 0, "b_to_a": 0, "first": None, "last": None, "seconds": 0.0, "by_hour": [0] * 24})
        g["count"] += 1
        g["a_to_b" if a == k[0] else "b_to_a"] += 1
        when = parse_dt(_clean_dt(r[di])[0]) if di is not None and di < len(r) else None
        if when:
            g["first"] = when if g["first"] is None or when < g["first"] else g["first"]
            g["last"] = when if g["last"] is None or when > g["last"] else g["last"]
            if when.hour or when.minute or when.second:
                g["by_hour"][when.hour] += 1
        if dui is not None and dui < len(r):
            try:
                g["seconds"] += float(r[dui].replace(",", ""))
            except ValueError:
                pass
    out = sorted(agg.values(), key=lambda g: (-g["count"], g["a"], g["b"]))
    for g in out:
        g["first"], g["last"] = (g["first"].isoformat(sep=" ") if g["first"] else ""), (g["last"].isoformat(sep=" ") if g["last"] else "")
        g["seconds"] = round(g["seconds"]) if dui is not None else None
    return out
