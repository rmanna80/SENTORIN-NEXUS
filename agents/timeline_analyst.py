"""Agent 4 - Timeline Analyst: temporal normalization, timeline construction, conflicts, gaps.

Rules that protect against over-reach:
  * file / container / EXIF times are recorded as metadata about the *file*, never as the
    time of the event depicted;
  * relative expressions and times with no date are listed as "unplaced", not guessed;
  * gaps are reported as intervals with no documented event. Nothing is invented to fill them.
"""
from __future__ import annotations

import re
import statistics
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from engines.documents.parse import split_sentences_with_offsets
from engines.records import interview_record as ir
from engines.timeline import temporal as tp
from nexus_core.config import get_settings
from nexus_core.models import Case, DocumentPassage, Event, Evidence, EvidenceMetadata, Timeline, uid

METHOD = "timeline-rules-v1"
_HEADER = re.compile(r"^\s*(date|dated|report date|date of report|date/time of report|prepared on|printed|generated|filed)\b", re.I)


_ROW_PREFIX = re.compile(r"^row (\d+): ")


def interval_end(start: datetime | None, precision: str) -> datetime | None:
    """A source that gives only a day (or hour, or month) establishes an interval, not a moment.

    Returns the end of that interval; None when the source gives a time to the minute or better, or no time at all.
    """
    if start is None:
        return None
    if precision == "hour":
        return start + timedelta(hours=1)
    if precision == "day":
        return start + timedelta(days=1)
    if precision == "month":
        return (start.replace(day=1) + timedelta(days=32)).replace(day=1)
    return None


def _event(db: Session, ev: Evidence, build_id: str, *, kind: str, classification: str, title: str, original: str,
           res: tp.Resolved, locator: dict, extra_notes: list[str] | None = None) -> Event:
    notes = list(res.notes) + (extra_notes or [])
    if res.approximate:
        notes.append("stated as approximate in the source")
    e = Event(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, kind=kind, classification=classification,
              title=title[:400], original_value=original[:300], start_utc=res.start_utc, end_utc=interval_end(res.start_utc, res.precision),
              precision=res.precision,
              timezone_assumed=res.tz_assumed, uncertainty="; ".join(notes), locator=locator, method=METHOD, build_id=build_id)
    db.add(e)
    return e


def build_timeline(db: Session, case_id: str, tz_name: str | None = None) -> Timeline:
    case = db.get(Case, case_id)
    tz_name = tz_name or get_settings().default_timezone
    build_id = uid()
    db.execute(delete(Event).where(Event.case_id == case_id))
    evs = {e.id: e for e in db.execute(select(Evidence).where(
        Evidence.case_id == case_id, Evidence.status.in_(("completed", "requires_review")))).scalars()}
    unplaced: list[dict] = []
    events: list[Event] = []

    # --- reported events from text ------------------------------------------------
    from agents import records_analyst
    from engines.records import tables as rt

    row_titles = {o: rt.row_title(t, r) for t in records_analyst.load_tables(db, case_id, evs) for o, r in zip(t.origin, t.rows, strict=True)}
    passages = db.execute(select(DocumentPassage).where(
        DocumentPassage.case_id == case_id, DocumentPassage.source_kind.in_(("document", "transcript")))
        .order_by(DocumentPassage.evidence_id, DocumentPassage.page_number, DocumentPassage.ordinal)).scalars().all()
    context_date: dict[str, tuple] = {}
    for p in passages:
        ev = evs.get(p.evidence_id)
        if ev is None:
            continue
        part = (p.locator or {}).get("email_part")
        if part in ("header", "quoted"):
            continue      # the message itself is placed once, from its Date header (below); quoted text is not a new event
        is_row = bool((p.locator or {}).get("row_record"))
        for off, sent in ([(0, p.text)] if is_row else split_sentences_with_offsets(p.text)):
            ms = tp.extract_mentions(sent)
            if not ms:
                continue
            if is_row:
                dt = next((m for m in ms if m.kind == "datetime"), None) or next((m for m in ms if m.kind == "date" and not m.partial), None)
                if dt is not None:
                    events.append(_event(db, ev, build_id, kind="record_entry", classification="reported_statement",
                                         title=(row_titles.get(records_analyst.row_key(p))
                                                or _ROW_PREFIX.sub("", sent).replace("=", ": "))[:300], original=dt.text,
                                         locator={"passage_id": p.id, "page": p.page_number},
                                         res=tp.resolve(dt.date, dt.time, tz_name, dt.tz_offset, dt.text, dt.approximate)))
                continue
            loc = {"passage_id": p.id, "page": p.page_number, "sentence_offset": off, **{k: v for k, v in (p.locator or {}).items() if k in ("t_start", "t_end")}}
            dates = [m for m in ms if m.date is not None and m.kind in ("date", "datetime")]
            times = [m for m in ms if m.time is not None and m.kind == "time"]
            header = bool(_HEADER.match(sent))
            kind = "document_date" if header else "reported_event"
            for m in ms:
                if m.kind == "datetime":
                    events.append(_event(db, ev, build_id, kind=kind, classification="reported_statement", title=sent,
                                         original=m.text, locator=loc,
                                         res=tp.resolve(m.date, m.time, tz_name, m.tz_offset, m.text, m.approximate)))
                elif m.kind == "relative":
                    unplaced.append({"evidence_id": ev.id, "passage_id": p.id, "page": p.page_number, "text": sent[:300],
                                     "expression": m.text, "reason": "relative time expression; not resolved automatically"})
                elif m.kind == "date" and m.partial:
                    unplaced.append({"evidence_id": ev.id, "passage_id": p.id, "page": p.page_number, "text": sent[:300],
                                     "expression": m.text, "reason": m.ambiguous})
            if dates:
                context_date[ev.id] = (dates[-1].date, dates[-1].text)
            if times:
                d_m = dates[0] if len({d.date for d in dates}) == 1 else None
                notes: list[str] = []
                if d_m is None and len(dates) > 1:
                    unplaced.append({"evidence_id": ev.id, "passage_id": p.id, "page": p.page_number, "text": sent[:300],
                                     "expression": ", ".join(t.text for t in times),
                                     "reason": "several dates in the sentence; time not assigned to a date automatically"})
                    continue
                if d_m is not None:
                    d, d_text = d_m.date, d_m.text
                    if d_m.ambiguous:
                        notes.append(d_m.ambiguous)
                elif ev.id in context_date:
                    d, d_text = context_date[ev.id]
                    notes.append(f"date inferred from the nearest earlier date in the same document ('{d_text}')")
                else:
                    for t in times:
                        unplaced.append({"evidence_id": ev.id, "passage_id": p.id, "page": p.page_number, "text": sent[:300],
                                         "expression": t.text, "reason": "time of day with no date in the document"})
                    continue
                for t in times:
                    events.append(_event(db, ev, build_id, kind=kind, classification="reported_statement", title=sent,
                                         original=f"{d_text} {t.text}" if d_m is not None else t.text, locator=loc,
                                         res=tp.resolve(d, t.time, tz_name, None, t.text, t.approximate), extra_notes=notes))
            elif dates and not any(m.kind == "datetime" for m in ms):
                for d_m in dates:
                    events.append(_event(db, ev, build_id, kind=kind, classification="reported_statement", title=sent,
                                         original=d_m.text, locator=loc, res=tp.resolve(d_m.date, None, tz_name, None, d_m.text),
                                         extra_notes=[d_m.ambiguous] if d_m.ambiguous else None))

    # --- e-mail messages: one entry each, from the Date header (which carries its own UTC offset) ----
    for md in db.execute(select(EvidenceMetadata).where(EvidenceMetadata.case_id == case_id, EvidenceMetadata.source == "email")).scalars():
        ev = evs.get(md.evidence_id)
        iso = (md.data or {}).get("date_iso")
        if ev is None or not iso:
            continue
        d = datetime.fromisoformat(iso)
        frm = (md.data.get("from") or ["", ""])
        to = ", ".join((x[0] or x[1]) for x in md.data.get("to") or []) or "unknown recipient"
        events.append(_event(db, ev, build_id, kind="message_sent", classification="extracted_metadata",
                             title=f"E-mail from {frm[0] or frm[1]} to {to}: {md.data.get('subject') or '(no subject)'}"[:300],
                             original=md.data.get("date_raw", ""), locator={"metadata": "email.date"},
                             res=tp.resolve(d.date(), d.time(), tz_name, d.utcoffset(), md.data.get("date_raw", ""), False)))

    # --- metadata times -----------------------------------------------------------
    metas = db.execute(select(EvidenceMetadata).where(EvidenceMetadata.case_id == case_id)).scalars().all()
    capture: dict[str, Event] = {}
    for md in metas:
        ev = evs.get(md.evidence_id)
        if ev is None:
            continue
        if md.source == "exif":
            exif = md.data.get("exif", {})
            parsed = tp.parse_exif_datetime(exif.get("DateTimeOriginal", ""), exif.get("OffsetTimeOriginal"))
            if parsed:
                d, t, off = parsed
                res = tp.resolve(d, t, tz_name, off, exif["DateTimeOriginal"])
                res.notes.append("camera clock value: the clock may be wrong or set to another time zone")
                capture[ev.id] = _event(db, ev, build_id, kind="capture_time", classification="extracted_metadata",
                                        title=f"{ev.evidence_number} EXIF capture time ({ev.original_filename})",
                                        original=exif["DateTimeOriginal"], res=res, locator={"metadata": "exif.DateTimeOriginal"})
                events.append(capture[ev.id])
        elif md.source == ir.METADATA_SOURCE:
            sess = md.data.get("session", {})
            began, ended = ir.parse_utc(sess.get("began_utc")), ir.parse_utc(sess.get("ended_utc"))
            if began:
                res = tp.Resolved(sess["began_utc"], began, "second", "UTC (clock of the computer that ran the session)",
                                  ["as recorded by ARGUS on the interviewing computer; that clock may be wrong"])
                e = _event(db, ev, build_id, kind="interview_session", classification="extracted_metadata",
                           title=f"{ev.evidence_number} interview session ({sess.get('protocol') or 'protocol not named'}, "
                                 f"{len(md.data.get('prompts') or [])} prompts, participant reference {sess.get('pseudonym') or 'not given'})",
                           original=sess["began_utc"], res=res, locator={"metadata": "argus_interview_record.session.began_utc"})
                if ended and ended >= began:
                    e.end_utc = ended
                events.append(e)
        elif md.source == "ffprobe":
            ct = (md.data.get("tags") or {}).get("creation_time")
            m = tp.RE_ISO_DT.search(ct or "")
            if m:
                mm = tp.extract_mentions(ct)[0]
                res = tp.resolve(mm.date, mm.time, tz_name, mm.tz_offset or timedelta(0), ct)
                res.notes.append("container creation time describes the file, not necessarily the events recorded")
                events.append(_event(db, ev, build_id, kind="file_time", classification="extracted_metadata",
                                     title=f"{ev.evidence_number} container creation time ({ev.original_filename})",
                                     original=ct, res=res, locator={"metadata": "format.tags.creation_time"}))
    for ev in evs.values():
        up = ev.uploaded_at if ev.uploaded_at.tzinfo else ev.uploaded_at.replace(tzinfo=UTC)
        events.append(_event(db, ev, build_id, kind="evidence_acquisition", classification="computed_result",
                             title=f"{ev.evidence_number} uploaded to the evidence vault", original=up.isoformat(),
                             res=tp.Resolved(up.isoformat(), up, "second", "UTC (system clock)"), locator={"record": "evidence.uploaded_at"}))
        acq = (ev.acquisition or {}).get("acquired_at")
        if acq:
            mm = [m for m in tp.extract_mentions(str(acq)) if m.date]
            if mm:
                res = tp.resolve(mm[0].date, mm[0].time, tz_name, mm[0].tz_offset, str(acq))
                res.notes.append("as reported by the uploader")
                events.append(_event(db, ev, build_id, kind="evidence_acquisition", classification="reported_statement",
                                     title=f"{ev.evidence_number} reported acquisition", original=str(acq), res=res,
                                     locator={"record": "evidence.acquisition.acquired_at"}))
    db.flush()

    # --- conflicts ----------------------------------------------------------------
    conflicts: list[dict] = []
    # Only items that have a capture time can produce this conflict, and one alternation pattern is matched per
    # sentence. (Scanning every file name and evidence number for every event was quadratic: a 10,000-document
    # case did not finish this step in 15 minutes.)
    with_capture = [evs[i] for i in capture if i in evs]
    by_file = {e.original_filename.lower(): e for e in with_capture}
    by_num = {e.evidence_number.upper(): e for e in with_capture}
    file_re = re.compile("|".join(re.escape(f) for f in sorted(by_file, key=len, reverse=True))) if by_file else None
    num_re = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in by_num) + r")\b", re.I) if by_num else None
    for e in events:
        if e.kind == "capture_time" and e.start_utc:
            ev = evs[e.evidence_id]
            up = ev.uploaded_at if ev.uploaded_at.tzinfo else ev.uploaded_at.replace(tzinfo=UTC)
            if e.start_utc > up + timedelta(hours=14):  # beyond any time-zone offset
                conflicts.append({"type": "capture_after_upload", "event_ids": [e.id], "evidence_ids": [ev.id],
                                  "description": f"{ev.evidence_number}: EXIF capture time {e.original_value} is later than the time the file was uploaded.",
                                  "benign_explanations": ["camera clock set incorrectly", "camera clock in a different time zone or never set"]})
        if e.kind == "reported_event" and e.start_utc and e.precision in ("minute", "second"):
            low = e.title.lower()
            refs = ([by_file[f] for f in dict.fromkeys(file_re.findall(low))] if file_re else []) + \
                   ([by_num[n.upper()] for n in dict.fromkeys(num_re.findall(e.title))] if num_re else [])
            for ref in refs:
                cap = capture.get(ref.id)
                if cap is None or cap.start_utc is None or ref.id == e.evidence_id:
                    continue
                diff = abs((cap.start_utc - e.start_utc).total_seconds()) / 60
                if diff > 10:
                    conflicts.append({"type": "reported_vs_metadata_time", "event_ids": [e.id, cap.id],
                                      "evidence_ids": [e.evidence_id, ref.id], "difference_minutes": round(diff, 1),
                                      "description": (f"A document gives {e.original_value} in a sentence naming {ref.evidence_number} "
                                                      f"({ref.original_filename}), whose EXIF capture time is {cap.original_value} "
                                                      f"({round(diff)} min apart under the stated time-zone assumption)."),
                                      "benign_explanations": ["camera clock offset or wrong time zone", "the sentence's time refers to something other than when the photograph was taken",
                                                              "transcription error in the document"]})
    # --- unaccounted intervals -----------------------------------------------------
    placed = sorted((e for e in events if e.kind == "reported_event" and e.start_utc and e.precision in ("minute", "second")),
                    key=lambda e: e.start_utc)
    gaps: list[dict] = []
    if len(placed) >= 4:
        deltas = [(b.start_utc - a.start_utc).total_seconds() / 60 for a, b in zip(placed, placed[1:], strict=False)]
        positive = [d for d in deltas if d > 0]
        if positive:
            thr = max(60.0, 4 * statistics.median(positive))
            for (a, b), d in zip(zip(placed, placed[1:], strict=False), deltas, strict=True):
                if d > thr:
                    gaps.append({"from_utc": a.start_utc.isoformat(), "to_utc": b.start_utc.isoformat(), "minutes": round(d, 1),
                                 "before_event_id": a.id, "after_event_id": b.id, "threshold_minutes": round(thr, 1),
                                 "description": "No documented event falls in this interval. This describes the records, not what happened."})
    tl = Timeline(org_id=case.org_id, case_id=case_id, id=build_id, event_count=len(events), conflicts=conflicts, gaps=gaps,
                  unplaced=unplaced[:500], params={"timezone_assumed": tz_name, "method": METHOD,
                                                   "built_at": datetime.now(UTC).isoformat()})
    db.add(tl)
    db.flush()
    return tl
