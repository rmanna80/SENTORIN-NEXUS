"""Structured records: ledgers, call logs, message exports, registers.

A table is profiled from its column names and values (which column is a date, an amount, a party, an account ...),
then a small set of explainable checks runs over the rows. Every result names the rows it rests on, so it can be
cited and re-checked. Nothing here judges a person: the checks describe patterns in records, all of which have
ordinary explanations that the caller lists beside the result.

No database access. Inputs are plain lists.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

METHOD = "record-checks-v1"
ROLE_PATTERNS: list[tuple[str, str]] = [           # first match wins; order matters
    # Classification columns come first: on real ledgers "DEPARTMENT NAME", "FUND NAME" and "ACCOUNT CODE" are
    # budget categories, not the party paid and not a bank account. Reading them as such produced 21 false
    # "shared account" results on the first 20,000 rows of a real city ledger.
    ("category", r"department|\bdept\b|division|agency|\bfund\b|categor|program|\bclass\b|\btype\b|\bgroup\b|status|\bmonth\b|\byear\b|quarter|period|activity"
                 r"|account[ _](?:name|code|type|title|desc\w*|class|group)|cost[ _]cent|object[ _]code|\bgl\b|ledger[ _]code"),
    ("approver", r"approv|authori[sz]"),
    ("creator", r"created[_ ]?by|entered[_ ]?by|added[_ ]?by|set[_ ]?up[_ ]?by"),
    ("duration", r"duration|length|secs|seconds"),
    ("datetime", r"date|time|timestamp|\bwhen\b|created[_ ]?on|\bstart\b"),
    ("amount", r"amount|total|value|\bsum\b|paid|debit|credit|price|gross|\bnet\b|expenditure|expense|payment|\bcost\b|\bfee\b|charge|balance|withdrawal|deposit"),
    ("measure", r"quantity|\bqty\b|\bcount\b|\bunits?\b|weight|volume|\bhours\b|distance|mileage|odometer|reading|\bkg\b|litres|liters|gallons|stock|on[ _]hand"),
    ("account", r"account|iban|acct|sort[_ ]?code"),
    ("phone", r"phone|\btel|mobile|msisdn|\bcell|extension|\bext\b"),
    ("party_from", r"caller|sender|\bfrom\b|payer|originator"),
    ("party_to", r"callee|recipient|\bto\b|receiver|destination|called"),
    ("party", r"payee|vendor|supplier|beneficiary|customer|client|company|visitor|\bhost\b|employee|staff|\bname\b|contact"),
    ("identifier", r"invoice|payment[_ ]?id|reference|\bref\b|\bid\b|_id$|_no$|\bno\b|number|serial"),
    ("text", r"text|message|body|memo|description|note|comment|subject"),
]
_PARTY_RANK = (r"payee|vendor|supplier|beneficiary|payable", r"customer|client|contractor|company|recipient", r"employee|staff|visitor|host")
_NUM = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
_DT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%d/%m/%Y %H:%M", "%d/%m/%Y",
               # seen in real government exports and statements
               "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p", "%m/%d/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%SZ", "%m/%d/%y",
               "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d.%m.%Y", "%Y/%m/%d", "%Y%m%d")
ROUND_THRESHOLDS = (500, 1000, 2000, 2500, 3000, 5000, 10000, 15000, 20000, 25000, 50000, 100000)


def parse_dt(v: str) -> datetime | None:
    v = (v or "").strip()
    for f in _DT_FORMATS:
        try:
            return datetime.strptime(v, f)
        except ValueError:
            continue
    return None


def parse_amount(v: str) -> float | None:
    v = (v or "").strip().replace("$", "").replace("£", "").replace("€", "").replace(" ", "")
    if not v or not _NUM.match(v):
        return None
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


@dataclass
class Table:
    ref: str                      # caller's handle, e.g. evidence id
    name: str                     # file name, for descriptions
    columns: list[str]
    rows: list[list[str]]
    roles: dict[str, str] = field(default_factory=dict)   # column -> role
    kind: str = "generic"         # payments | calls | messages | register | generic
    party_index: int | None = None   # which of several name columns is the party a row is about (the payee, on a ledger)
    origin: list[tuple[str, int]] = field(default_factory=list)   # per row: where it is written (page reference, row number)

    def col(self, role: str) -> int | None:
        if role == "party" and self.party_index is not None:
            return self.party_index
        for i, c in enumerate(self.columns):
            if self.roles.get(c) == role:
                return i
        return None

    def cols(self, *roles: str) -> list[int]:
        return [i for i, c in enumerate(self.columns) if self.roles.get(c) in roles]


def profile(ref: str, name: str, columns: list[str], rows: list[list[str]]) -> Table:
    t = Table(ref, name, columns, rows)
    sample = rows[:200]
    for i, c in enumerate(columns):
        low = c.strip().lower()
        vals = [r[i] for r in sample if i < len(r) and r[i] != ""]
        role = None
        for cand, pat in ROLE_PATTERNS:          # the first heading match whose values also fit ("payment_id" is not an amount)
            if not re.search(pat, low):
                continue
            if cand == "datetime" and vals and sum(parse_dt(v) is not None for v in vals) < 0.6 * len(vals):
                continue
            if cand in ("amount", "measure", "duration") and vals and sum(parse_amount(v) is not None for v in vals) < 0.8 * len(vals):
                continue
            role = cand
            break
        # A reference number or an account identifies something only if its values mostly differ from row to row.
        # "FISCAL MONTH NUMBER" (12 values) and a budget code used by every department are labels, not identifiers.
        if role == "identifier" and len(vals) >= 20 and len(set(vals)) < 0.2 * len(vals):
            role = "category"
        if role:
            t.roles[c] = role
    # Several columns can name someone ("VENDOR NAME", "CONTRACT NAME", "contact"). The party a row is about is the
    # one whose heading says who is paid or dealt with; a bare "name" comes last.
    ranked = [(next((k for k, pat in enumerate(_PARTY_RANK) if re.search(pat, c.strip().lower())), len(_PARTY_RANK)), i)
              for i, c in enumerate(columns) if t.roles.get(c) == "party"]
    t.party_index = min(ranked)[1] if ranked else None
    has = lambda *r: any(t.col(x) is not None for x in r)  # noqa: E731
    if has("amount") and has("party", "party_to"):
        t.kind = "payments"
    elif has("party_from") and has("party_to") and has("duration"):
        t.kind = "calls"
    elif has("party_from") and has("party_to") and has("text"):
        t.kind = "messages"
    elif has("party") and has("datetime"):
        t.kind = "register"
    return t


def row_title(t: Table, row: list[str]) -> str:
    """A readable one-line description of a row, for timelines and citations."""
    g = lambda role: (row[i] if (i := t.col(role)) is not None and i < len(row) else "")  # noqa: E731
    if t.kind == "payments":
        ident = g("identifier")
        return f"Payment {ident + ': ' if ident else ''}{g('party') or g('party_to')}, {g('amount')}" + (f" (approved by {g('approver')})" if g("approver") else "")
    if t.kind == "calls":
        return f"Call {g('party_from')} to {g('party_to')}" + (f", {g('duration')} s" if g("duration") else "")
    if t.kind == "messages":
        return f"Message {g('party_from')} to {g('party_to')}: {g('text')[:160]}"
    return "; ".join(f"{c}: {v}" for c, v in zip(t.columns, row, strict=False) if v != "")[:300]


@dataclass
class Check:
    category: str
    key: str
    description: str
    reason: str
    rows: list[tuple[str, int]]          # (table ref, 1-based row number)
    benign: list[str]
    verify: str
    severity: str = "medium"


def _party(t: Table, row: list[str]) -> str:
    i = t.col("party") if t.col("party") is not None else t.col("party_to")
    return row[i].strip() if i is not None and i < len(row) else ""


def duplicate_identifiers(t: Table) -> list[Check]:
    """The same identifier more than once for the same party (the same number under different parties is normal)."""
    out = []
    ai = t.col("amount")
    for i in t.cols("identifier"):
        groups: dict[tuple[str, str], list[int]] = defaultdict(list)
        distinct = set()
        for n, r in enumerate(t.rows, start=1):
            v = r[i].strip() if i < len(r) else ""
            if v:
                distinct.add(v)
                groups[(v, _party(t, r))].append(n)
        dups = {k: ns for k, ns in groups.items() if len(ns) > 1 and k[1]}
        if not dups or len(dups) > 0.05 * max(1, len(distinct)):
            continue   # where repeats are common the column is not a one-per-record identifier
        for (v, party), ns in sorted(dups.items()):
            amts = {t.rows[n - 1][ai] for n in ns} if ai is not None else set()
            same = f" with the same amount ({next(iter(amts))})" if len(amts) == 1 else (" with different amounts" if amts else "")
            out.append(Check("duplicate_record_identifier", f"{t.ref}|{t.columns[i]}|{v}|{party}",
                             f"'{v}' appears on {len(ns)} rows for '{party}' in {t.name}{same} (rows {', '.join(map(str, ns))}).",
                             "one identifier is recorded more than once for the same party", [(t.ref, n) for n in ns],
                             ["a correction or reversal entered as a second row", "a part payment", "a re-issued document with the same number"],
                             "Compare the rows side by side and check the source document for that identifier.", "high" if len(amts) == 1 else "medium"))
    return out


def amounts_below_threshold(t: Table, stated: list[float] | None = None) -> list[Check]:
    """Amounts for one party bunched just under a limit. Limits tried: round numbers, plus any limit stated in the case documents."""
    if t.kind != "payments":
        return []
    ai, di = t.col("amount"), t.col("datetime")
    rows = [(n, _party(t, r), parse_amount(r[ai]), parse_dt(r[di]) if di is not None else None) for n, r in enumerate(t.rows, start=1) if ai < len(r)]
    rows = [x for x in rows if x[1] and x[2] is not None]
    by_party: dict[str, list] = defaultdict(list)
    for x in rows:
        by_party[x[1]].append(x)
    out = []
    for thr in sorted(set(ROUND_THRESHOLDS) | {float(s) for s in (stated or [])}):
        lo = thr * 0.95
        base = sum(1 for x in rows if lo <= x[2] < thr) / max(1, len(rows))
        for party, items in by_party.items():
            near = [x for x in items if lo <= x[2] < thr]
            if len(near) < 4 or len(near) < 0.6 * len(items) or base > 0.1:
                continue
            is_stated = thr in {float(s) for s in (stated or [])}
            distinct = len({x[2] for x in near})
            # A rent or a lease is the same figure every month and often sits under some round number. On a real city
            # ledger every result of this check was such a standing charge. Against a round number alone, the amounts
            # must therefore vary; against a limit the case documents actually state, a repeated figure is still reported.
            if not is_stated and (distinct < 4 or distinct < 0.5 * len(near)):
                continue
            ds = sorted(x[3] for x in near if x[3])
            span = f" within {(ds[-1] - ds[0]).days + 1} days" if len(ds) >= 2 else ""
            out.append(Check("amounts_just_below_limit", f"{t.ref}|{party}|{thr:g}",
                             f"{len(near)} of {len(items)} amounts for '{party}' in {t.name} are between {lo:,.0f} and {thr:,.0f}{span}; "
                             f"across the whole table {base:.1%} of amounts fall in that band. The {len(near)} amounts take {distinct} different value{'s' if distinct != 1 else ''}."
                             + (f" A limit of {thr:,.0f} is stated in the case documents." if is_stated else ""),
                             "amounts for one party are concentrated just under a round or stated limit", [(t.ref, x[0]) for x in near],
                             ["a fixed contract price that happens to sit just under the limit", "a standing monthly charge whose amount varies slightly (metered or indexed)", "a supplier's standard rate"],
                             "Read the invoices for these rows and establish what each amount was for and who set it.", "high" if is_stated else "medium"))
    return out


def shared_values(tables: list[Table]) -> list[Check]:
    """The same account (or phone) recorded for more than one party, within or across tables."""
    out = []
    for role, label in (("account", "account"), ("phone", "telephone number")):
        seen: dict[str, dict[str, list[tuple[str, int]]]] = defaultdict(lambda: defaultdict(list))
        for t in tables:
            for i in t.cols(role):
                for n, r in enumerate(t.rows, start=1):
                    v, p = (r[i].strip() if i < len(r) else ""), _party(t, r)
                    if v and p:
                        seen[v][p].append((t.ref, n))
        shared = sum(1 for parties in seen.values() if len(parties) > 1)
        if len(seen) >= 20 and shared > 0.05 * len(seen):
            continue     # many values serve several parties: this column is a shared code (a budget account, a switchboard), not a personal one
        for v, parties in sorted(seen.items()):
            if len(parties) < 2:
                continue
            rows = [rows_[0] for rows_ in parties.values()]
            out.append(Check(f"shared_{role}", f"{role}|{v}",
                             f"The {label} '{v}' is recorded for {len(parties)} different parties: {', '.join(sorted(parties))}.",
                             f"one {label} is attached to more than one named party", rows,
                             ["the parties are the same business under two names", "a data-entry error", "a shared office or household"],
                             f"Confirm who holds this {label} from an independent record."))
    return out


def creator_is_approver(tables: list[Table]) -> list[Check]:
    """A party record created by X, and amounts for that party approved by the same X."""
    created: dict[str, tuple[str, str, int]] = {}
    for t in tables:
        ci = t.col("creator")
        if ci is None:
            continue
        for n, r in enumerate(t.rows, start=1):
            p = _party(t, r)
            if p and ci < len(r) and r[ci].strip():
                created[p] = (r[ci].strip(), t.ref, n)
    out = []
    for t in tables:
        ap = t.col("approver")
        if ap is None:
            continue
        hits: dict[str, list[int]] = defaultdict(list)
        total: Counter = Counter()
        for n, r in enumerate(t.rows, start=1):
            p = _party(t, r)
            if p in created:
                total[p] += 1
                if ap < len(r) and r[ap].strip() == created[p][0]:
                    hits[p].append(n)
        for p, ns in hits.items():
            if len(ns) < 3 or len(ns) < 0.9 * total[p]:
                continue   # occasional overlap is routine in a small team; report only when one name approved (nearly) everything
            who, cref, crow = created[p]
            out.append(Check("creator_also_approver", f"{t.ref}|{p}|{who}",
                             f"'{who}' created the record for '{p}' and is also recorded as approver on {len(ns)} of {total[p]} rows for that party in {t.name}.",
                             "the same name appears as creator of a party record and as approver of amounts for it",
                             [(cref, crow)] + [(t.ref, n) for n in ns[:25]],
                             ["a small team where one person holds both duties", "approval delegated for a period"],
                             "Check the approval policy that applied and whether a second approval exists outside this table."))
    return out


def calls_before_entries(calls: Table, pay: Table, window_min: int = 60) -> list[Check]:
    """A pair of numbers whose calls fall, far more often than chance, shortly before entries for one party."""
    fi, ti, di = calls.col("party_from"), calls.col("party_to"), calls.col("datetime")
    pd_, ai = pay.col("datetime"), pay.col("amount")
    if None in (fi, ti, di, pd_, ai):
        return []
    pair_calls: dict[tuple[str, str], list[tuple[int, datetime]]] = defaultdict(list)
    for n, r in enumerate(calls.rows, start=1):
        d = parse_dt(r[di])
        if d and r[fi] and r[ti]:
            pair_calls[tuple(sorted((r[fi].strip(), r[ti].strip())))].append((n, d))
    by_party: dict[str, list[tuple[int, datetime]]] = defaultdict(list)
    for n, r in enumerate(pay.rows, start=1):
        d, p = parse_dt(r[pd_]), _party(pay, r)
        if d and p:
            by_party[p].append((n, d))
    all_times = [d for items in by_party.values() for _, d in items]
    if not all_times:
        return []
    span_min = max(1.0, (max(all_times) - min(all_times)).total_seconds() / 60)
    w = timedelta(minutes=window_min)
    out = []
    for pair, cs in pair_calls.items():
        if len(cs) < 5:
            continue
        for party, entries in by_party.items():
            if len(entries) < 4:
                continue
            matched = [(cn, cd, en) for cn, cd in cs for en, ed in entries if timedelta(0) <= ed - cd <= w]
            calls_hit = {cn for cn, _, _ in matched}
            expected = len(cs) * min(1.0, len(entries) * window_min / span_min)   # calls that would land in such windows by chance
            if len(calls_hit) >= 4 and len(calls_hit) >= 0.7 * len(cs) and len(calls_hit) >= 5 * max(expected, 0.2):
                rows = [(calls.ref, cn) for cn in sorted(calls_hit)][:25] + [(pay.ref, en) for en in sorted({en for _, _, en in matched})][:25]
                out.append(Check("calls_before_entries", f"{calls.ref}|{pay.ref}|{pair[0]}|{pair[1]}|{party}",
                                 f"{len(calls_hit)} of {len(cs)} calls between {pair[0]} and {pair[1]} ({calls.name}) began within {window_min} minutes before an entry for "
                                 f"'{party}' in {pay.name}. {'Fewer than one' if expected < 1 else f'About {expected:.0f}'} would be expected if the calls were unrelated to those entries.",
                                 "calls between two numbers repeatedly precede entries for one party", rows,
                                 ["routine contact about deliveries or invoices", "both happen at the same time of day for unrelated reasons",
                                  "the numbers belong to people other than those assumed"],
                                 "Establish from an independent record who used each number, then ask what the calls concerned."))
    return out


def run_checks(tables: list[Table], stated_limits: list[float] | None = None) -> list[Check]:
    out: list[Check] = []
    for t in tables:
        out += duplicate_identifiers(t)
        out += amounts_below_threshold(t, stated_limits)
    out += shared_values(tables) + creator_is_approver(tables)
    for c in (t for t in tables if t.kind == "calls"):
        for p in (t for t in tables if t.kind == "payments"):
            out += calls_before_entries(c, p)
    return out


def summarise(t: Table) -> dict:
    """Plain facts about a table for the records screen: who appears, totals, busiest pairs."""
    out: dict = {"kind": t.kind, "rows": len(t.rows), "roles": t.roles}
    di = t.col("datetime")
    ds = sorted(d for r in t.rows if di is not None and di < len(r) and (d := parse_dt(r[di])))
    if ds:
        out["from"], out["to"] = ds[0].isoformat(sep=" "), ds[-1].isoformat(sep=" ")
    if t.kind == "payments":
        ai = t.col("amount")
        tot: dict[str, list[float]] = defaultdict(list)
        for r in t.rows:
            a, p = parse_amount(r[ai]) if ai < len(r) else None, _party(t, r)
            if a is not None and p:
                tot[p].append(a)
        out["by_party"] = [{"party": p, "entries": len(v), "total": round(sum(v), 2), "largest": max(v)}
                           for p, v in sorted(tot.items(), key=lambda kv: -sum(kv[1]))[:25]]
    if t.kind in ("calls", "messages"):
        fi, ti = t.col("party_from"), t.col("party_to")
        pairs = Counter(tuple(sorted((r[fi].strip(), r[ti].strip()))) for r in t.rows if fi < len(r) and ti < len(r) and r[fi] and r[ti])
        out["by_pair"] = [{"a": a, "b": b, "count": c} for (a, b), c in pairs.most_common(25)]
    return out
