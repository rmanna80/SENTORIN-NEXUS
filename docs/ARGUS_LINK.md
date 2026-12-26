# Interviews run with ARGUS

ARGUS is the Sentorin session console: it runs a guided interview with a consenting person. NEXUS can receive a
record of such an interview. This page says exactly what crosses between the two, and what never does.

## What crosses

| Direction | What | How |
|---|---|---|
| NEXUS to ARGUS | A **case reference**: the case number, the case ID, the organisation name, the time it was issued. Nothing from the case. | Evidence Vault, "Interviews run with ARGUS", *Download case reference for ARGUS* (`GET /api/v1/cases/{id}/argus-reference`, needs `evidence.upload`). The interviewer loads the file in ARGUS before the session. |
| ARGUS to NEXUS | An **interview record**: when the session began and ended, the protocol, each prompt shown, the answers chosen on screen, pauses, the interviewer's timed notes, and the consent that was recorded. | ARGUS review, *Send to NEXUS case* (it signs in as the interviewer and uses the ordinary evidence upload), or the file is uploaded by hand. |

The record arrives as evidence like anything else: hashed, stored unmodified, custody-logged. NEXUS then

* shows it on the evidence page as an **Interview record** (session, consent, prompts, notes);
* reads it as a document, so prompts, answers and notes can be searched and cited;
* puts the session **once** on the timeline, as `interview_session`, with its start and end and a note that the
  time comes from the interviewing computer's clock.

## What never crosses, and why

ARGUS measures pulse, face geometry and voice activity during a session. **None of that is accepted here**: no
values, no changes from baseline, no response latencies, no blink counts, no sentences written from them.

A change in pulse, gaze or a pause cannot show whether a person is lying, guilty or hiding something. In a case file
such a number would be read as if it could. NEXUS makes no guilt determination and does no voice-stress or emotion
analysis (`tests/integration/test_media.py::test_no_voice_stress_or_emotion_analysis_exists`); this link is built so
that it cannot become a way around that.

It is enforced on both sides. ARGUS builds the record from a fixed list of fields and fails if a measurement field
appears. NEXUS checks again at upload:

| The upload is refused when | Message |
|---|---|
| the record carries any measurement field, at any depth | "ARGUS interview record refused: it carries measurement data ..." |
| the record names a different case | "this interview record was made for a different case (reference ...)" |
| it is a practice session with generated signals and the case is not synthetic | "this is a practice session ..." |
| the record's version is not one this NEXUS reads, or it is malformed | stated |

A refused file is not stored, numbered or queued; a security event `interview_record_refused` records the attempt.

| The upload is accepted and flagged for review when | |
|---|---|
| the content does not match the record's own digest | changed after ARGUS wrote it, or incomplete |
| the record names no case | confirm it belongs here |
| it does not show consent, or does not show that the participant agreed to it being filed with a case | ARGUS will not write such a record itself; a hand-made file can say anything |
| it was made from a report imported into ARGUS | not from the session as it ran |

## What this does not establish

* The digest shows the file is unchanged since ARGUS wrote it. It does not prove who wrote it or that the session
  happened as described: the record is the interviewer's account, like interview notes.
* The case reference is a routing label. It is not a credential and grants nothing.
* The session time is the interviewing computer's clock.
* An interview record is not a transcript. Spoken answers are listed as "spoken (not transcribed)". If a recording
  was lawfully made, upload it as audio or video evidence in its own right.
* Nothing in NEXUS scores, ranks or compares interview records. Whether and how an interview may be used is a
  question for the department's counsel, not for this software.

## Tested

`tests/integration/test_argus_interview_record.py` uses a record written by ARGUS 0.2.0
(`tests/fixtures/argus-interview-record.json`): acceptance, the evidence page data, the timeline entry, each refusal,
each review flag, and who may get a case reference. ARGUS's own repository holds an end-to-end run against a NEXUS
test stack (`validation/nexus_link_e2e.py`): a simulated interview, sent from the ARGUS page, read on the NEXUS pages.
Not tested with a real interview, a real department's NEXUS, or over a network other than this computer.
