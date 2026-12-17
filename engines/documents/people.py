"""Names, telephone numbers, e-mail addresses and account numbers found in text, by pattern.

There is no trained name recogniser here, on purpose: every hit can be explained by the rule that produced it.
The cost is stated wherever results are shown: a name is recognised only when the text gives a reason to read it
as a person (a title, a role label such as 'Victim:', a speech verb, an e-mail header, a 'created by' column), so some
people will be missed and an occasional non-person will be included.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_CAP = r"[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?"
_NAME = rf"{_CAP}(?:\s[A-Z]\.)?\s{_CAP}(?:\s{_CAP})?"
_TITLE = r"(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Officer|Detective|Det|Sgt|Sergeant|Lt|Lieutenant|Capt|Captain|Inspector|Constable|Agent|Judge|Attorney|Auditor|Investigator)\.?"
_VERB = (r"(?:said|says|stated|states|told|reported|wrote|replied|answered|confirmed|denied|recalled|explained|admitted|claimed|testified|"
         r"approved|signed|created|called|asked|emailed|texted|arrived|left|saw|heard|noted|added|agreed|refused|declined)")
_COL = r"(?:approv\w*|created_?by|entered_?by|contact|host|visitor|sender|recipient|employee|officer|witness|interviewe[er]|author|owner|signed_?by|from|to)"
RE_TITLED = re.compile(rf"\b{_TITLE}\s({_NAME}|{_CAP})\b")
RE_SPEAKER = re.compile(rf"\b({_NAME})\s(?:\([^)]{{0,40}}\)\s)?{_VERB}\b")
# Labels that introduce a person in reports and forms. Police reports name people by their role in the incident
# ("Victim: ...", "Suspect ...", "named by the victim as ..."); added after the second-source corpus showed that half
# of its names were missed because these labels were not recognised.
_ROLE = (r"(?:[Ii]nterview (?:of|with)|[Ss]tatement (?:of|by)|[Ss]igned(?: by)?:?|[Pp]repared by:?|[Aa]pproved by:?|[Ww]itness:?|"
         r"[Ss]ubject:?\s[Ii]nterview of|[Vv]ictim:?|[Ss]uspect:?|[Cc]omplainant:?|[Rr]eporting [Pp]arty:?|[Cc]aller:?|[Dd]river:?|"
         r"[Pp]assenger:?|[Rr]egistered [Oo]wner:?|[Nn]amed (?:by (?:the )?[a-z]+ )?as|[Ii]dentified (?:by (?:the )?[a-z]+ )?as)")
RE_ROLE = re.compile(rf"\b{_ROLE}\s({_NAME})\b")
# A column may carry a qualifier before the person word: registered_owner, account_holder_contact, ...
RE_COLUMN = re.compile(rf"(?:^|[;\s])(?:[a-z]+_)*{_COL}\s?[=:]\s?({_NAME})\s*(?=;|$|<|,|\n)", re.I | re.M)
RE_ADDR_NAME = re.compile(rf"({_NAME})\s<[^<>\s]+@[^<>\s]+>")
RE_ANY_NAME = re.compile(rf"\b{_NAME}\b")
RE_EMAIL = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9._%+\-]*@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
RE_PHONE = re.compile(r"(?<![\w\-/.])(?:\+?\d{1,2}[ .\-]?)?(?:\(\d{3}\)[ .\-]?|\d{3}[ .\-])?\d{3}[.\-]\d{4}(?![\w\-/]|\.\d)")
RE_ACCOUNT = re.compile(r"\b(?:ACCT|Acct|Account|A/C|IBAN)(?:\s(?:No|Number))?\.?\s?[#:]?\s?((?=[A-Z0-9 \-]*\d)[A-Z0-9]{2,}(?:[ \-][A-Z0-9]{2,}){1,6})\b")

_NOT_PERSON = {w.lower() for w in (
    "Inc LLC Ltd Corp Corporation Company Co Department Dept Agency Bureau Laboratory Lab University Hospital Bank Authority Office Services "
    "Service Logistics Supply Supplies Industrial Industries Packaging Electrical Repair Cleaning Safety Fuel Goods Group Holdings Partners "
    "Street Avenue Road Boulevard Lane Drive Way Court Place Highway Terrace Parkway Quay Dock Gate Yard Warehouse Building Room Unit Floor "
    "January February March April May June July August September October November December Monday Tuesday Wednesday Thursday Friday Saturday Sunday "
    "The This That These Those There Then When Where After Before During Please Thanks Thank Regards Dear Hello Hi Subject Date From To Re Fw "
    "Internal External Audit Finance Purchasing Accounts Payable Receivable Policy Attachment Appendix Exhibit Evidence Invoice Payment Total "
    "North South East West Police Report Incident Case Section Page Note Notes Log Memo Voicemail Interview Statement Summary Limited "
    "Mr Mrs Ms Miss Mx Dr Prof Officer Detective Det Sgt Sergeant Lt Lieutenant Capt Captain Inspector Constable Agent Judge Attorney Auditor Investigator "
    "Amount Due Balance Purchase Order Vendor Master Call Desk Phone Phones Photo Photograph Camera Video Audio File Copy Item Number").split()}


@dataclass(frozen=True)
class Hit:
    kind: str        # person | phone | email_address | account
    text: str
    key: str         # normalised form used to group mentions
    start: int
    end: int
    rule: str


def looks_like_person(name: str) -> bool:
    toks = re.split(r"[\s]+", name.strip())
    return 2 <= len(toks) <= 4 and not any(t.rstrip(".").lower() in _NOT_PERSON for t in toks)


def person_key(name: str) -> str:
    return " ".join(re.sub(r"\b[A-Z]\.\s?", "", name).lower().split())


def phone_key(text: str) -> str:
    d = re.sub(r"\D", "", text)
    return d[-10:] if len(d) >= 10 else d


def find(text: str) -> list[Hit]:
    """Hits that stand on their own evidence within this text."""
    out: list[Hit] = []
    taken: set[tuple[int, int]] = set()
    for rule, rx in (("title", RE_TITLED), ("address", RE_ADDR_NAME), ("role", RE_ROLE), ("column", RE_COLUMN), ("speaker", RE_SPEAKER)):
        for m in rx.finditer(text):
            name, span = m[1], m.span(1)
            if span in taken or (" " in name and not looks_like_person(name)) or (" " not in name and name.lower() in _NOT_PERSON):
                continue
            taken.add(span)
            out.append(Hit("person", name, person_key(name), span[0], span[1], rule))
    for m in RE_EMAIL.finditer(text):
        out.append(Hit("email_address", m[0], m[0].lower(), m.start(), m.end(), "pattern"))
    for m in RE_PHONE.finditer(text):
        if len(re.sub(r"\D", "", m[0])) in (7, 10, 11, 12):
            out.append(Hit("phone", m[0].strip(), phone_key(m[0]), m.start(), m.end(), "pattern"))
    for m in RE_ACCOUNT.finditer(text):
        out.append(Hit("account", m[1], re.sub(r"[\s\-]", "", m[1]).upper(), m.start(1), m.end(1), "label"))
    return sorted(out, key=lambda h: h.start)


def find_known(text: str, known: dict[str, str], surnames: dict[str, str]) -> list[Hit]:
    """Further mentions of names already accepted somewhere in the case: the full name anywhere, or a surname that
    belongs to exactly one accepted name. `known` maps person_key -> display; `surnames` maps surname -> person_key."""
    out: list[Hit] = []
    covered: list[tuple[int, int]] = []
    for m in RE_ANY_NAME.finditer(text):
        k = person_key(m[0])
        if k in known:
            out.append(Hit("person", m[0], k, m.start(), m.end(), "known-name"))
            covered.append(m.span())
        else:                      # "Dear Dana Whitlock" style: a known name inside a longer capitalised run
            for kk in known:
                i = m[0].lower().find(kk)
                if i >= 0:
                    out.append(Hit("person", m[0][i:i + len(kk)], kk, m.start() + i, m.start() + i + len(kk), "known-name"))
                    covered.append((m.start() + i, m.start() + i + len(kk)))
                    break
    if surnames:
        for m in re.finditer(r"\b(" + "|".join(re.escape(s.title()) for s in surnames) + r")\b", text):
            if not any(a <= m.start() < b for a, b in covered):
                out.append(Hit("person", m[0], surnames[m[0].lower()], m.start(), m.end(), "unique-surname"))
    return out
