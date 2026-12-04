"""Temporal expression extraction and normalization.

Original strings are always preserved. Normalization records what was assumed
(time zone, day/month order, inferred date context) so an investigator can audit it.
Relative expressions ("the next morning") are recorded but never resolved to a
timestamp automatically."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
     "december"], start=1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9
_MON = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"

RE_ISO_DT = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?\s?(Z|[+-]\d{2}:?\d{2})?\b")
RE_ISO_D = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
RE_NUM_D = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")
RE_MDY = re.compile(rf"\b({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", re.I)
RE_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})(?:,?\s+(\d{{4}}))?\b", re.I)
RE_T_AMPM = re.compile(r"\b(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s?([ap])\.?\s?m\b\.?", re.I)
RE_T_24 = re.compile(r"(?<![\d:/.-])([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?!\s?[ap]\.?\s?m)(?![\d:])", re.I)
RE_T_MIL = re.compile(r"\b([01]\d|2[0-3])([0-5]\d)\s?(?:hours|hrs|hr|h)\b", re.I)
RE_APPROX = re.compile(r"\b(approximately|approx\.?|about|around|roughly|circa|estimated|sometime|between)\s*$|~\s*$", re.I)
RE_RELATIVE = re.compile(
    r"\b(yesterday|today|tonight|tomorrow|the (?:next|following|previous|same) (?:day|morning|evening|night|afternoon|week)|"
    r"(?:that|this|earlier that|later that) (?:morning|evening|night|afternoon|day)|"
    r"(?:a few|several|one|two|three|four|five|six|seven|eight|nine|ten|\d+) (?:minutes?|hours?|days?|weeks?|months?) "
    r"(?:later|earlier|before|after|ago|prior)|last (?:night|week|month|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"shortly (?:after|before)(?:wards)?)\b", re.I)


@dataclass
class Mention:
    kind: str  # date|time|datetime|relative
    text: str
    start: int
    end: int
    date: date | None = None
    time: time | None = None
    tz_offset: timedelta | None = None
    approximate: bool = False
    ambiguous: str = ""
    partial: bool = False  # e.g. month+day with no year

    @property
    def normalized(self) -> str:
        if self.kind == "relative":
            return ""
        if self.kind == "datetime" and self.date and self.time:
            return f"{self.date.isoformat()}T{self.time.strftime('%H:%M:%S')}"
        if self.kind == "date" and self.date:
            return self.date.isoformat()
        if self.kind == "time" and self.time:
            return self.time.strftime("%H:%M:%S")
        return ""


def _mk_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _year(y: str) -> int:
    v = int(y)
    return v if len(y) == 4 else (2000 + v if v < 70 else 1900 + v)


def _approx(text: str, start: int) -> bool:
    return bool(RE_APPROX.search(text[max(0, start - 16):start]))


def extract_mentions(text: str, month_first: bool = True) -> list[Mention]:
    out: list[Mention] = []
    taken: list[tuple[int, int]] = []

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in taken)

    def add(m: Mention) -> None:
        taken.append((m.start, m.end))
        out.append(m)

    for m in RE_ISO_DT.finditer(text):
        d = _mk_date(int(m[1]), int(m[2]), int(m[3]))
        if d is None or int(m[4]) > 23 or int(m[5]) > 59:
            continue
        off = None
        if m[7]:
            if m[7] == "Z":
                off = timedelta(0)
            else:
                z = m[7].replace(":", "")
                off = timedelta(hours=int(z[1:3]), minutes=int(z[3:5])) * (1 if z[0] == "+" else -1)
        add(Mention("datetime", m[0], m.start(), m.end(), d, time(int(m[4]), int(m[5]), int(m[6] or 0)), off))
    for m in RE_ISO_D.finditer(text):
        d = _mk_date(int(m[1]), int(m[2]), int(m[3]))
        if d and free(m.start(), m.end()):
            add(Mention("date", m[0], m.start(), m.end(), d))
    for m in RE_NUM_D.finditer(text):
        if not free(m.start(), m.end()):
            continue
        a, b, y = int(m[1]), int(m[2]), _year(m[3])
        mo, da = (a, b) if month_first else (b, a)
        amb = ""
        if a <= 12 and b <= 12 and a != b:
            amb = f"day/month order ambiguous; interpreted as {'MM/DD' if month_first else 'DD/MM'}"
        elif mo > 12 and da <= 12:
            mo, da = da, mo
        d = _mk_date(y, mo, da)
        if d:
            add(Mention("date", m[0], m.start(), m.end(), d, ambiguous=amb))
    for rx, order in ((RE_MDY, "mdy"), (RE_DMY, "dmy")):
        for m in rx.finditer(text):
            if not free(m.start(), m.end()):
                continue
            mon = (m[1] if order == "mdy" else m[2]).rstrip(".").lower()
            day = int(m[2] if order == "mdy" else m[1])
            mo = MONTHS.get(mon) or MONTHS.get(mon[:3])
            if not mo or not 1 <= day <= 31:
                continue
            if m[3]:
                d = _mk_date(int(m[3]), mo, day)
                if d:
                    add(Mention("date", m[0], m.start(), m.end(), d))
            elif mon != "may" or order == "mdy":
                add(Mention("date", m[0], m.start(), m.end(), None, partial=True,
                            ambiguous=f"no year stated (month={mo}, day={day})"))
    for m in RE_T_AMPM.finditer(text):
        if not free(m.start(), m.end()):
            continue
        h, mi = int(m[1]), int(m[2] or 0)
        if not 1 <= h <= 12 or mi > 59:
            continue
        h = h % 12 + (12 if m[4].lower() == "p" else 0)
        add(Mention("time", m[0], m.start(), m.end(), time=time(h, mi, int(m[3] or 0)), approximate=_approx(text, m.start())))
    for m in RE_T_MIL.finditer(text):
        if free(m.start(), m.end()):
            add(Mention("time", m[0], m.start(), m.end(), time=time(int(m[1]), int(m[2])), approximate=_approx(text, m.start())))
    for m in RE_T_24.finditer(text):
        if free(m.start(), m.end()):
            add(Mention("time", m[0], m.start(), m.end(), time=time(int(m[1]), int(m[2]), int(m[3] or 0)),
                        approximate=_approx(text, m.start())))
    for m in RE_RELATIVE.finditer(text):
        if free(m.start(), m.end()):
            add(Mention("relative", m[0], m.start(), m.end()))
    out.sort(key=lambda x: x.start)
    return out


@dataclass
class Resolved:
    original: str
    start_utc: datetime | None
    precision: str
    tz_assumed: str
    notes: list[str] = field(default_factory=list)
    approximate: bool = False


def resolve(d: date | None, t: time | None, tz_name: str, offset: timedelta | None = None, original: str = "",
            approximate: bool = False) -> Resolved:
    notes: list[str] = []
    if d is None:
        return Resolved(original, None, "time-only" if t else "unknown", "",
                        ["time of day without a date: cannot be placed on the timeline"], approximate)
    if t is None:
        tz = ZoneInfo(tz_name)
        return Resolved(original, datetime.combine(d, time(0, 0), tz).astimezone(UTC), "day", tz_name,
                        [f"date only; day boundaries interpreted in {tz_name}"], approximate)
    if offset is not None:
        dt = datetime.combine(d, t, UTC) - offset
        return Resolved(original, dt, "second" if t.second else "minute", "explicit offset", notes, approximate)
    tz = ZoneInfo(tz_name)
    local = datetime.combine(d, t, tz)
    notes.append(f"no time zone stated; assumed {tz_name}")
    return Resolved(original, local.astimezone(UTC), "second" if t.second else "minute", tz_name, notes, approximate)


def parse_exif_datetime(value: str, offset: str | None = None) -> tuple[date, time, timedelta | None] | None:
    m = re.match(r"(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})", value or "")
    if not m:
        return None
    try:
        d, t = date(int(m[1]), int(m[2]), int(m[3])), time(int(m[4]), int(m[5]), int(m[6]))
    except ValueError:
        return None
    off = None
    mo = re.match(r"([+-])(\d{2}):?(\d{2})", offset or "")
    if mo:
        off = timedelta(hours=int(mo[2]), minutes=int(mo[3])) * (1 if mo[1] == "+" else -1)
    return d, t, off
