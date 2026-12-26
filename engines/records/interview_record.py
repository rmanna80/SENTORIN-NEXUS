"""ARGUS interview records.

ARGUS is the Sentorin session console: it runs a guided interview with a consenting person. What it may hand to a
case is a record of the interview itself: when it happened, which protocol was used, what was asked and answered,
the consent that was recorded, and the interviewer's notes.

What it may not hand over is anything it measured (pulse, face, voice) or anything derived from that. Such numbers
cannot show whether a person is truthful, and in a case file they would be read as if they could. So this module
does two things at the door:

* a record that carries any measurement field is refused, whoever made it;
* a record made for another case, or a practice run with generated signals, is refused outside the case it names
  (or, for a practice run, outside a synthetic case).

Nothing in NEXUS scores, ranks or interprets an interview record. It is read as a document, and the session
appears once on the timeline.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

SCHEMA, VERSION = "argus.interview-record", 1
CASE_REF_SCHEMA = "nexus.case-reference"
METADATA_SOURCE = "argus_interview_record"
METHOD = "argus-interview-record-v1"
MAX_BYTES = 2_000_000
MAX_PROMPTS, MAX_NOTES = 500, 2000

# The same names ARGUS guarantees are absent (argus/nexus_link.py). Present at any depth -> the upload is refused.
MEASUREMENT_KEYS = frozenset({
    "measurements", "samples", "baselines", "baseline", "signal_summary", "features", "feature_set_version", "speech", "blinks",
    "narrative", "item_series", "latency_s", "voice_onset_latency_s", "speech_time_s", "pause_count", "value", "change", "coverage",
    "quality", "pulse_rate", "eye_opening", "mouth_opening", "audio_level", "speech_fraction", "hand_motion", "blink_rate",
    "head_yaw", "head_pitch", "devices", "comparison_baseline", "correct", "correct_answer", "markers", "model", "reasons",
})
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass
class Check:
    refuse: list[str] = field(default_factory=list)   # the upload is not accepted
    review: list[str] = field(default_factory=list)   # accepted, and a person is asked to look


def load(path: Path) -> dict | None:
    """The record in this file, or None when the file is something else."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) and obj.get("schema") == SCHEMA else None


def canonical(record: dict) -> bytes:
    body = {k: v for k, v in record.items() if k != "integrity"}
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sealed_ok(record: dict) -> bool:
    integ = record.get("integrity") if isinstance(record.get("integrity"), dict) else {}
    return integ.get("algorithm") == "sha256" and hmac.compare_digest(str(integ.get("digest", "")), hashlib.sha256(canonical(record)).hexdigest())


def measurement_keys_in(obj, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = f"{path}.{k}" if path else str(k)
            if k in MEASUREMENT_KEYS:
                found.append(here)
            found += measurement_keys_in(v, here)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found += measurement_keys_in(v, f"{path}[{i}]")
    return found


def _well_formed(rec: dict) -> bool:
    s = rec.get("session")
    return (isinstance(s, dict) and isinstance(rec.get("prompts"), list) and isinstance(rec.get("notes"), list)
            and isinstance(rec.get("consent"), dict) and all(isinstance(p, dict) for p in rec["prompts"])
            and all(isinstance(n, dict) for n in rec["notes"]) and len(rec["prompts"]) <= MAX_PROMPTS and len(rec["notes"]) <= MAX_NOTES
            and (rec.get("case_reference") is None or isinstance(rec["case_reference"], dict)))


def check(rec: dict, *, case_id: str, case_is_synthetic: bool) -> Check:
    out = Check()
    if rec.get("schema_version") != VERSION:
        out.refuse.append(f"ARGUS interview record version {rec.get('schema_version')!r} is not supported (this NEXUS reads version {VERSION})")
        return out
    if not _well_formed(rec):
        out.refuse.append("the file says it is an ARGUS interview record but is not laid out as one")
        return out
    leaked = measurement_keys_in(rec)
    if leaked:
        out.refuse.append("ARGUS interview record refused: it carries measurement data (" + ", ".join(leaked[:5]) + "). "
                          "NEXUS accepts what was asked, answered and noted, never pulse, face or voice measurements")
    ref = rec.get("case_reference")
    if ref and str(ref.get("case_id", "")) != case_id:
        out.refuse.append(f"this interview record was made for a different case (reference {str(ref.get('case_number', ''))[:80] or 'unnamed'}); "
                          "it was not added here")
    if rec["session"].get("source") == "simulated" and not case_is_synthetic:
        out.refuse.append("this is a practice session with generated signals, not an interview; it can only be added to a synthetic case")
    if out.refuse:
        return out
    if not sealed_ok(rec):
        out.review.append("the interview record does not match its own digest: it was changed after ARGUS wrote it, or is incomplete")
    if not ref:
        out.review.append("the interview record names no case; confirm it belongs to this one")
    if rec["session"].get("source") == "imported":
        out.review.append("this record was made from a report file that was imported into ARGUS, not from the session as it ran")
    if rec["session"].get("source") != "simulated":
        if not rec["consent"].get("agreed"):
            out.review.append("the interview record does not show that consent was recorded")
        elif not rec["consent"].get("record_for_case_agreed"):
            out.review.append("the interview record does not show that the participant agreed to it being filed with a case")
    return out


def _clip(v, n: int) -> str:
    return " ".join(str(v if v is not None else "").split())[:n]


def _clock(seconds) -> str:
    """Time from the start of the session, written so it cannot be mistaken for a time of day."""
    try:
        s = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return "time not recorded"
    return f"{s // 60} min {s % 60:02d} s in"


def parse_utc(value) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return d.astimezone(UTC) if d.tzinfo else None        # a time without a zone is not placed on the timeline


def stored(rec: dict) -> dict:
    """What is kept as metadata and shown on the evidence page: the record's own fields, clipped, nothing added."""
    s, c, ref = rec["session"], rec["consent"], rec.get("case_reference") or {}
    proto = s.get("protocol") if isinstance(s.get("protocol"), dict) else {}
    return {
        "sealed": sealed_ok(rec), "produced_by": _clip((rec.get("produced_by") or {}).get("version"), 20),
        "statement": _clip(rec.get("statement"), 400),
        "session": {"id": _clip(s.get("id"), 40), "pseudonym": _clip(s.get("pseudonym"), 40), "source": _clip(s.get("source"), 20),
                    "protocol": _clip(proto.get("name"), 120), "protocol_version": proto.get("version") if isinstance(proto.get("version"), int) else None,
                    "began_utc": _clip(s.get("began_utc"), 40), "ended_utc": _clip(s.get("ended_utc"), 40), "created_utc": _clip(s.get("created_utc"), 40),
                    "length_s": s.get("length_s") if isinstance(s.get("length_s"), (int, float)) else None, "state": _clip(s.get("state"), 20)},
        "case_reference": {"case_id": _clip(ref.get("case_id"), 64), "case_number": _clip(ref.get("case_number"), 80)} if ref else None,
        "consent": {"agreed": bool(c.get("agreed")), "at_utc": _clip(c.get("at_utc"), 40), "inputs_agreed": [_clip(x, 20) for x in (c.get("inputs_agreed") or [])[:8]],
                    "raw_recording": bool(c.get("raw_recording")), "transcription": bool(c.get("transcription")),
                    "kept_after_session": bool(c.get("kept_after_session")), "record_for_case_agreed": bool(c.get("record_for_case_agreed"))},
        "prompts": [{"index": p.get("index"), "name": _clip(p.get("name"), 120), "type": _clip(p.get("type"), 40), "prompt": _clip(p.get("prompt"), 2000),
                     "start_s": p.get("start_s") if isinstance(p.get("start_s"), (int, float)) else None,
                     "duration_s": p.get("duration_s") if isinstance(p.get("duration_s"), (int, float)) else None,
                     "status": _clip(p.get("status"), 40), "answered_aloud": bool(p.get("answered_aloud")),
                     "paused_s": p.get("paused_s") if isinstance(p.get("paused_s"), (int, float)) else 0,
                     **({"answer": None if p.get("answer") is None else _clip(p.get("answer"), 500),
                         "options_shown": [_clip(o, 200) for o in (p.get("options_shown") or [])[:20]]} if "answer" in p else {})}
                    for p in rec["prompts"]],
        "notes": [{"t_s": n.get("t_s") if isinstance(n.get("t_s"), (int, float)) else None, "prompt_name": _clip(n.get("prompt_name"), 120),
                   "text": _clip(n.get("text"), 2000)} for n in rec["notes"]],
    }


def render(rec: dict) -> str:
    """The record as plain text, so it is read, searched and cited like any other document. Wall-clock times are
    left to the timeline entry, so the same moment is not listed twice."""
    d = stored(rec)
    s, c = d["session"], d["consent"]
    lines = [f"ARGUS interview record - session {s['id']}", "",
             f"Participant reference: {s['pseudonym'] or 'not given'}",
             f"Protocol: {s['protocol'] or 'not named'}" + (f" (version {s['protocol_version']})" if s["protocol_version"] else ""),
             "Kind of session: " + ("practice session with generated signals" if s["source"] == "simulated" else "interview with a participant"),
             f"Consent recorded: {'yes' if c['agreed'] else 'no'}" + (f"; inputs agreed to: {', '.join(c['inputs_agreed'])}" if c["inputs_agreed"] else "")
             + f"; raw recording: {'yes' if c['raw_recording'] else 'no'}"
             + f"; agreed to this record being filed with a case: {'yes' if c['record_for_case_agreed'] else 'not shown'}",
             "This record holds what was asked, answered and noted. It holds no pulse, face or voice measurement.", "",
             "Prompts, in the order they were shown (time from the start of the session):"]
    for p in d["prompts"]:
        row = f"({_clock(p['start_s'])}) {p['name']}: {p['prompt'] or '(no prompt text)'}"
        if "answer" in p:
            row += f" Answer given: {p['answer'] if p['answer'] is not None else 'none'}."
        if p["paused_s"]:
            row += f" Session paused for {p['paused_s']:.0f} s during this prompt."
        if p["status"] and p["status"] != "finished":
            row += f" ({p['status']})"
        lines.append(row)
    lines += ["", "Interviewer's notes:" if d["notes"] else "Interviewer's notes: none."]
    for n in d["notes"]:
        lines.append(f"({_clock(n['t_s'])}{', during ' + n['prompt_name'] if n['prompt_name'] else ''}) {n['text']}")
    return "\n".join(lines)


def title(rec: dict) -> str:
    return f"ARGUS interview record - session {_clip(rec['session'].get('id'), 40)}"


def case_reference(*, case_id: str, case_number: str, instance: str) -> dict:
    """What ARGUS needs to label a session for this case. It carries the case number and ID and no case content.
    It is a routing label, not a credential: it lets nothing be read or written."""
    if not _ID.match(case_id):
        raise ValueError("case id is not usable as a reference")
    return {"schema": CASE_REF_SCHEMA, "case_id": case_id, "case_number": case_number[:80], "instance": instance[:80],
            "issued_utc": datetime.now(UTC).isoformat(timespec="seconds")}
