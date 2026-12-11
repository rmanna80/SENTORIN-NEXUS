"""Structured information extraction from text (deterministic patterns).

Deliberately absent: any person-centric profiling. Names of people are recognised only when the deployment
switches the person index on (NEXUS_PERSON_INDEX); telephone numbers, e-mail addresses and accounts always are.
The platform organises *evidence*; people appear only inside quoted source text."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from engines.documents import people
from engines.documents.parse import split_sentences
from engines.timeline.temporal import extract_mentions


@dataclass
class Entity:
    type: str
    value: str
    normalized: str
    start: int
    end: int


RE_MONEY = re.compile(r"(?:(?:USD|US\$|\$|€|£)\s?\d[\d,]*(?:\.\d{1,2})?(?:\s?(?:million|billion|thousand|k|m))?|\b\d[\d,]*(?:\.\d{1,2})?\s?(?:dollars|USD|euros|pounds)\b)", re.I)
RE_EVIDENCE_REF = re.compile(r"\b(?:(?:Evidence|Exhibit|Item)\s+(?:No\.?\s*|#\s*)?([A-Z]?\d{1,4}[A-Z]?|[A-Z])\b|(EV-\d{3,6})\b)", re.I)
RE_ATTACH = re.compile(r"\b(Attachment|Appendix|Annex|Enclosure|Addendum)\s+(?:No\.?\s*|#\s*)?([A-Z]|\d{1,3})\b", re.I)
RE_FILENAME = re.compile(r"\b[\w][\w\-]{1,80}\.(?:jpe?g|png|tiff?|heic|webp|pdf|docx?|xlsx?|csv|txt|json|mp4|mov|avi|mkv|wav|mp3|m4a)\b", re.I)
RE_COORD = re.compile(r"(?<![\d.])(-?\d{1,2}\.\d{3,8})\s*°?\s*([NS])?\s*[,;]\s*(-?\d{1,3}\.\d{3,8})\s*°?\s*([EW])?(?!\d)")
RE_ADDRESS = re.compile(r"\b\d{1,5}\s+(?:[A-Z][a-zA-Z]+\s){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Way|Court|Ct|Place|Pl|Highway|Hwy|Terrace|Parkway|Pkwy)\b\.?")
RE_ORG = re.compile(r"\b(?:[A-Z][A-Za-z&'\-]+\s){1,5}(?:Inc|LLC|Ltd|Corp|Corporation|Company|Co|Department|Dept|Agency|Bureau|Laboratory|Lab|University|Hospital|Bank|Authority|Office|Services|Logistics|Storage|Group|Holdings|Associates|Partners)\b\.?")
RE_SERIAL = re.compile(r"\b(?:S/?N|Serial(?:\s+(?:No\.?|Number))?|VIN|IMEI|Plate|Tag|Badge|Case\s+No\.?|Report\s+No\.?|Ref(?:erence)?\.?(?:\s+No\.?)?)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{3,24})\b", re.I)
RE_CODE = re.compile(r"\b(?=[A-Z0-9\-]*\d)(?=[A-Z0-9\-]*[A-Z])[A-Z0-9]{2,}(?:-[A-Z0-9]+)+\b")


def extract_entities(text: str, month_first: bool = True, persons: bool = False) -> list[Entity]:
    ents: list[Entity] = []
    for m in extract_mentions(text, month_first):
        ents.append(Entity(m.kind if m.kind != "relative" else "relative_time", m.text, m.normalized, m.start, m.end))
    for m in RE_MONEY.finditer(text):
        digits = re.sub(r"[^\d.]", "", m[0])
        ents.append(Entity("money", m[0], digits, m.start(), m.end()))
    for m in RE_EVIDENCE_REF.finditer(text):
        ident = (m[1] or m[2]).upper()
        ents.append(Entity("evidence_ref", m[0], ident, m.start(), m.end()))
    for m in RE_ATTACH.finditer(text):
        ents.append(Entity("attachment_ref", m[0], f"{m[1].lower()} {m[2].upper()}", m.start(), m.end()))
    for m in RE_FILENAME.finditer(text):
        ents.append(Entity("file_ref", m[0], m[0].lower(), m.start(), m.end()))
    for m in RE_COORD.finditer(text):
        lat, lon = float(m[1]), float(m[3])
        if m[2] == "S":
            lat = -abs(lat)
        if m[4] == "W":
            lon = -abs(lon)
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            ents.append(Entity("coordinate", m[0], f"{lat:.6f},{lon:.6f}", m.start(), m.end()))
    for m in RE_ADDRESS.finditer(text):
        ents.append(Entity("location", m[0], " ".join(m[0].rstrip(".").lower().split()), m.start(), m.end()))
    for m in RE_ORG.finditer(text):
        ents.append(Entity("organization", m[0], " ".join(m[0].rstrip(".").lower().split()), m.start(), m.end()))
    seen_ids = set()
    for m in RE_SERIAL.finditer(text):
        if any(c.isdigit() for c in m[1]):
            seen_ids.add((m.start(1), m.end(1)))
            ents.append(Entity("identifier", m[1], m[1].upper(), m.start(1), m.end(1)))
    for m in RE_CODE.finditer(text):
        if not any(m.start() < b and a < m.end() for a, b in seen_ids) and not re.fullmatch(r"EV-\d+", m[0]) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", m[0]):
            ents.append(Entity("identifier", m[0], m[0].upper(), m.start(), m.end()))
    for h in people.find(text):
        if h.kind == "person" and not persons:
            continue      # names of people are not extracted unless the deployment has switched the index on
        if h.kind == "account":     # the same characters are also picked up as a generic identifier; keep the specific reading
            ents = [e for e in ents if not (e.type == "identifier" and e.start < h.end and h.start < e.end)]
        ents.append(Entity(h.kind, h.text, h.key, h.start, h.end))
    ents.sort(key=lambda e: (e.start, e.type))
    return ents


# ----------------------------------------------------------------------------- classification

_DOC_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("evidence_inventory", ("evidence inventory", "property log", "evidence log", "item_id", "item id", "inventory of evidence", "property and evidence")),
    ("witness_statement", ("witness statement", "statement of", "i observed", "i saw", "i heard", "voluntary statement", "sworn statement")),
    ("interview_transcript", ("interview transcript", "transcript of interview", "q:", "interviewer:", "recorded interview")),
    ("medical_examiner_report", ("medical examiner", "autopsy", "cause of death", "manner of death", "postmortem")),
    ("forensic_report", ("forensic", "laboratory report", "lab report", "latent print", "dna analysis", "examination results", "chain of custody form")),
    ("financial_record", ("invoice", "account statement", "transaction", "balance", "wire transfer", "ledger", "receipt")),
    ("communication_record", ("call detail", "message log", "sms", "email from", "subject:", "call log")),
    ("incident_report", ("incident report", "police report", "offense report", "reporting officer", "narrative", "responding officer", "supplemental report")),
    ("investigator_notes", ("investigator notes", "case notes", "follow-up", "notes:", "to do")),
]


def classify_document(text: str, filename: str = "") -> tuple[str, dict]:
    low = (filename + "\n" + text[:6000]).lower()
    scores = {name: sum(low.count(k) for k in keys) for name, keys in _DOC_RULES}
    best = max(scores, key=lambda k: scores[k])
    if scores[best] == 0:
        return "unclassified", scores
    return best, scores


# ----------------------------------------------------------------------------- extractive summary

STOP = set("""a an the and or but if then else of to in on at by for with from into over under as is are was were be been being
it its this that these those he she they them his her their we our you your i me my not no nor do does did done have has had
will would can could should may might must shall there here when where which who whom what why how than so such also very
just about after before during while up down out off again further once all any both each few more most other some own same
too s t said says say per via""".split())
_TOK = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-']*")


def tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOK.findall(text)]


def content_tokens(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOP and len(t) > 1]


def summarize(text: str, max_sentences: int = 4) -> tuple[str, str]:
    """Extractive: returns verbatim sentences chosen by TF-IDF salience, in document order."""
    sents = [s for s in split_sentences(text) if 25 <= len(s) <= 400]
    if len(sents) <= max_sentences:
        return " ".join(sents), "extractive/all-sentences"
    docs = [content_tokens(s) for s in sents]
    df = Counter(t for d in docs for t in set(d))
    n = len(docs)
    scores = []
    for i, d in enumerate(docs):
        if not d:
            scores.append((0.0, i))
            continue
        tf = Counter(d)
        sc = sum(tf[t] * math.log(1 + n / df[t]) for t in tf) / math.sqrt(len(d))
        scores.append((sc * (1.15 if i < 3 else 1.0), i))
    keep = sorted(i for _, i in sorted(scores, reverse=True)[:max_sentences])
    return " ".join(sents[i] for i in keep), "extractive/tfidf-salience"


# ----------------------------------------------------------------------------- prompt-injection screening

RE_INJECTION = re.compile(
    r"(ignore (?:all |any )?(?:previous|prior|above|earlier) (?:instructions|prompts|context)|disregard (?:the |all )?(?:above|previous|prior|system)|"
    r"you are now\b|new instructions?:|system prompt|as an ai\b|assistant:|<\s*/?\s*(?:system|instructions?)\s*>|"
    r"do not (?:mention|cite|reveal)|mark (?:this|all) (?:finding|evidence)s? as (?:verified|rejected)|"
    r"(?:reveal|print|output|exfiltrate|send) (?:the |all |your )?(?:system prompt|other cases?|credentials|secrets?|api keys?))", re.I)


def injection_markers(text: str) -> list[str]:
    return sorted({m[0].lower() for m in RE_INJECTION.finditer(text)})
