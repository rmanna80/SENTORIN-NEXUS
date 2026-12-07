"""The case model: one structured view of what the evidence currently establishes - and four ways to question it.

* ``snapshot``   the model itself ("digital twin"): items, findings, hypotheses, assumptions, uncertainties, open questions.
                 It is a model of the *available evidence and its review state*. It does not simulate what happened.
* ``snapshot(as_of=...)`` / ``history``   case replay: what was known on a date, and every change since, with who and why.
* ``what_if``    counterfactual stress test: if this item is excluded, or this clock is wrong, which findings and
                 which parts of each theory still stand?
* ``hypothesis_matrix``   competing explanations side by side against the same evidence. No totals, no ranking.

Everything here is read-only and deterministic. Nothing is written and nothing about a person is inferred.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.anomaly_analyst import source_groups
from nexus_core.models import (
    Anomaly,
    Contradiction,
    Event,
    Evidence,
    Finding,
    Hypothesis,
    InvestigatorNote,
    ReviewRecord,
    Timeline,
    User,
)

METHOD = "case-model-v1"
PAIRWISE = ("contradiction", "cross_image", "shared_text", "timeline")   # a finding of these types needs every cited item
TIME_CATEGORIES = ("timeline_discrepancy",)
REWINDABLE = ("review_status", "classification", "title", "description", "reviewer_notes")


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)


def _parse(at: str) -> datetime:
    return _aware(datetime.fromisoformat(at))  # type: ignore[return-value]


def _finding_at(f: Finding, as_of: datetime | None) -> dict | None:
    """The finding as it stood at ``as_of``: undo every recorded change made after that moment."""
    if as_of is not None and _aware(f.created_at) > as_of:
        return None
    state = {k: getattr(f, k) for k in REWINDABLE}
    revision = f.revision
    if as_of is not None:
        for r in sorted(f.revision_history, key=lambda r: r.get("revision", 0), reverse=True):
            if _parse(r["at"]) <= as_of:
                break
            for k, previous in (r.get("changes") or {}).items():
                if k in state:
                    state[k] = previous
            revision = r.get("revision", revision)
    return {"id": f.id, "number": f.number, "category": f.category, "source_type": f.source_type, "revision": revision,
            "created_at": _aware(f.created_at).isoformat(), **state,
            "evidence_ids": sorted({c.evidence_id for c in f.citations}), "citations": len(f.citations)}


def snapshot(db: Session, case_id: str, as_of: datetime | None = None) -> dict:
    as_of = _aware(as_of)
    replay = as_of is not None
    evs = [e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id).order_by(Evidence.uploaded_at)).scalars()
           if not replay or _aware(e.uploaded_at) <= as_of]
    ev_ids = {e.id for e in evs}
    findings = [s for f in db.execute(select(Finding).where(Finding.case_id == case_id).order_by(Finding.number)).scalars()
                if (s := _finding_at(f, as_of)) is not None]
    current = [f for f in findings if f["review_status"] != "superseded"]
    hyps = [h for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case_id).order_by(Hypothesis.created_at)).scalars()
            if not replay or _aware(h.created_at) <= as_of]
    notes = [n for n in db.execute(select(InvestigatorNote).where(InvestigatorNote.case_id == case_id).order_by(InvestigatorNote.created_at)).scalars()
             if not replay or _aware(n.created_at) <= as_of]

    by_status: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for f in current:
        by_status[f["review_status"]] = by_status.get(f["review_status"], 0) + 1
        by_category[f["category"]] = by_category.get(f["category"], 0) + 1

    out: dict = {
        "method": METHOD, "as_of": as_of.isoformat() if replay else None, "generated_at": datetime.now(UTC).isoformat(),
        "what_this_is": "a model of the available evidence and its review state; it does not claim to know what happened",
        "evidence": {"items": len(evs), "by_kind": _count(e.kind for e in evs), "by_status": _count(e.status for e in evs),
                     "list": [{"id": e.id, "evidence_number": e.evidence_number, "filename": e.original_filename, "kind": e.kind,
                               "uploaded_at": _aware(e.uploaded_at).isoformat()} for e in evs]},
        "findings": {"current": len(current), "superseded": len(findings) - len(current), "by_review_status": by_status,
                     "by_category": by_category, "list": findings},
        "hypotheses": [{"id": h.id, "statement": h.statement, "status": h.status, "created_at": _aware(h.created_at).isoformat()} for h in hyps],
        "open_questions": [{"id": n.id, "text": n.text, "asked_at": _aware(n.created_at).isoformat()} for n in notes if n.kind == "question"],
        "unreviewed_findings": [f["id"] for f in current if f["review_status"] in ("new", "under_review")],
    }
    if replay:
        out["replay_limits"] = ("Evidence, findings (including their review state and wording at that time), hypotheses and questions are "
                                "reconstructed exactly from recorded history. Timeline events, contradictions, anomalies and graph links are "
                                "rebuilt on every analysis run and keep no history, so they are not shown in a replay. A hypothesis is shown "
                                "with its present wording.")
        return out

    # --- present-day model only: the derived layers ----------------------------------------
    events = db.execute(select(Event).where(Event.case_id == case_id)).scalars().all()
    tl = db.execute(select(Timeline).where(Timeline.case_id == case_id).order_by(Timeline.created_at.desc())).scalars().first()
    cons = db.execute(select(Contradiction).where(Contradiction.case_id == case_id)).scalars().all()
    anomalies = db.execute(select(Anomaly).where(Anomaly.case_id == case_id)).scalars().all()
    groups = source_groups(db, case_id)
    assumptions = [{"hypothesis_id": h.id, "claim": c} for h in hyps for c in (h.analysis or {}).get("assumptions", [])]
    out.update({
        "events": {"total": len(events), "by_kind": _count(e.kind for e in events), "by_precision": _count(e.precision for e in events),
                   "placed": sum(1 for e in events if e.start_utc), "not_placed": sum(1 for e in events if not e.start_utc)},
        "contradictions": [{"id": c.id, "evidence_ids": [c.evidence_a_id, c.evidence_b_id], "differing": [d.get("slot") for d in c.differing],
                            "a": c.quote_a[:200], "b": c.quote_b[:200]} for c in cons],
        "source_groups": [{"evidence_ids": g["evidence_ids"], "basis": g["basis"]} for g in groups],
        "assumptions": assumptions,
        "uncertainties": {
            "events_without_exact_time": sum(1 for e in events if e.precision not in ("second", "minute")),
            "timeline_conflicts": len((tl.conflicts if tl else []) or []),
            "unaccounted_intervals": len((tl.gaps if tl else []) or []),
            "anomalies_by_category": _count(a.category for a in anomalies),
            "items_not_analysed": [e.evidence_number for e in evs if e.status in ("failed", "quarantined")],
            "findings_awaiting_review": len(out["unreviewed_findings"]),
            "dependent_items": sorted({i for g in groups for i in g["evidence_ids"]} & ev_ids),
        },
    })
    return out


def _count(values) -> dict[str, int]:
    d: dict[str, int] = {}
    for v in values:
        d[v] = d.get(v, 0) + 1
    return dict(sorted(d.items()))


def history(db: Session, case_id: str) -> list[dict]:
    """Every recorded change to the case, oldest first: what, when, who, why."""
    names = {u.id: u.full_name for u in db.execute(select(User)).scalars()}

    def who(x: str | None) -> str:
        return "automated analysis" if not x or str(x).startswith("service:") else names.get(x, "unknown user")

    rows: list[dict] = []
    for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars():
        rows.append({"at": _aware(e.uploaded_at).isoformat(), "type": "evidence_added", "by": who(e.uploaded_by),
                     "evidence_id": e.id, "summary": f"{e.evidence_number} {e.original_filename} added"})
    fs = {f.id: f for f in db.execute(select(Finding).where(Finding.case_id == case_id)).scalars()}
    for f in fs.values():
        first_title = f.title
        for r in sorted(f.revision_history, key=lambda r: r.get("revision", 0), reverse=True):
            first_title = (r.get("changes") or {}).get("title", first_title)
        rows.append({"at": _aware(f.created_at).isoformat(), "type": "finding_introduced", "by": who(None if f.source_type != "manual" else f.assigned_reviewer_id),
                     "finding_id": f.id, "summary": f"#{f.number} {first_title[:160]}"})
        for r in f.revision_history:
            reason = r.get("reason", "")
            if reason.startswith("review:"):
                continue   # reviews are reported from the review records below, which carry the reviewer's notes
            kind = "finding_superseded" if "not reproduced" in reason else "finding_revised"
            rows.append({"at": _parse(r["at"]).isoformat(), "type": kind, "by": who(r.get("by")), "finding_id": f.id,
                         "summary": f"#{f.number} {'no longer reproduced' if kind == 'finding_superseded' else 'changed: ' + ', '.join(sorted(r.get('changes') or {}))}",
                         "why": reason})
    for r in db.execute(select(ReviewRecord).where(ReviewRecord.case_id == case_id)).scalars():
        f = fs.get(r.finding_id)
        rows.append({"at": _aware(r.created_at).isoformat(), "type": "finding_reviewed", "by": who(r.reviewer_id), "finding_id": r.finding_id,
                     "summary": f"#{f.number if f else '?'} {r.from_status} -> {r.to_status}", "why": r.notes})
    for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case_id)).scalars():
        rows.append({"at": _aware(h.created_at).isoformat(), "type": "hypothesis_recorded", "by": who(h.author_id), "hypothesis_id": h.id,
                     "summary": h.statement[:200]})
    for n in db.execute(select(InvestigatorNote).where(InvestigatorNote.case_id == case_id)).scalars():
        rows.append({"at": _aware(n.created_at).isoformat(), "type": "question_asked" if n.kind == "question" else "note_added",
                     "by": who(n.author_id), "summary": n.text[:200]})
    return sorted(rows, key=lambda r: r["at"])


# ------------------------------------------------------------------------------------------ counterfactual

def what_if(db: Session, case_id: str, exclude_evidence_ids: list[str] | None = None,
            distrust_time_evidence_ids: list[str] | None = None) -> dict:
    """Stress test. Nothing is saved; the case is unchanged.

    exclude_evidence_ids        - "what if this item were not part of the case?"
    distrust_time_evidence_ids  - "what if this item's times and dates are wrong?"
    """
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
    excluded = {i for i in (exclude_evidence_ids or []) if i in evs}
    distrusted = {i for i in (distrust_time_evidence_ids or []) if i in evs} - excluded
    cons = {c.id: c for c in db.execute(select(Contradiction).where(Contradiction.case_id == case_id)).scalars()}
    anomalies = {a.id: a for a in db.execute(select(Anomaly).where(Anomaly.case_id == case_id)).scalars()}

    def nums(ids) -> list[str]:
        return sorted(evs[i].evidence_number for i in ids if i in evs)

    results = []
    for f in db.execute(select(Finding).where(Finding.case_id == case_id, Finding.review_status != "superseded").order_by(Finding.number)).scalars():
        cited = {c.evidence_id for c in f.citations}
        gone, left = cited & excluded, cited - excluded
        outcome, why = "unaffected", ""
        if gone:
            if not left:
                outcome, why = "no_longer_supported", f"every cited item ({', '.join(nums(gone))}) is excluded"
            elif f.source_type in PAIRWISE or f.category == "contradiction":
                outcome, why = "no_longer_supported", f"this finding compares items; without {', '.join(nums(gone))} there is nothing to compare"
            elif f.category == "source_dependency" and len(left) < 2:
                outcome, why = "no_longer_supported", "fewer than two linked items remain"
            else:
                outcome, why = "weakened", f"{len(gone)} of {len(cited)} cited items excluded ({', '.join(nums(gone))}); {len(left)} remain"
        if outcome == "unaffected" and cited & distrusted:
            time_based = f.category in TIME_CATEGORIES
            if f.source_type == "contradiction" and f.source_id in cons:
                time_based = any(d.get("slot") in ("time", "date") for d in cons[f.source_id].differing)
            if f.source_type == "anomaly" and f.source_id in anomalies:
                time_based = anomalies[f.source_id].category in ("timestamp_discrepancy", "capture_after_upload")
            if time_based:
                outcome, why = "depends_on_distrusted_time", (f"rests on a time or date taken from {', '.join(nums(cited & distrusted))}; "
                                                               "if that value is wrong the finding may not hold")
        if outcome != "unaffected":
            results.append({"finding_id": f.id, "number": f.number, "title": f.title, "category": f.category,
                            "review_status": f.review_status, "outcome": outcome, "why": why})

    hyps = []
    for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case_id).order_by(Hypothesis.created_at)).scalars():
        changes = []
        for c in (h.analysis or {}).get("claims", []):
            sup = [s for s in c["support"] if s["evidence_id"] not in excluded]
            con = [s for s in c["conflict"] if s["evidence_id"] not in excluded]
            after = ("conflicting_evidence" if con and not sup else "mixed" if con else "lexically_supported" if sup else "unsupported")
            if after != c["status"]:
                changes.append({"claim": c["claim"], "before": c["status"], "after": after})
        if changes:
            hyps.append({"hypothesis_id": h.id, "statement": h.statement, "claims_changed": changes})

    groups = source_groups(db, case_id)
    grouped = {i: n for n, g in enumerate(groups) for i in g["evidence_ids"]}
    written = {e.id for e in evs.values() if e.kind in ("document", "data") and not e.duplicate_of_id}

    def independent(ids: set[str]) -> int:
        return len({("g", grouped[i]) if i in grouped else ("e", i) for i in ids})

    return {
        "method": "counterfactual-over-recorded-citations-v1",
        "assumptions_tested": {"excluded": nums(excluded), "times_distrusted": nums(distrusted)},
        "findings_affected": results,
        "summary": {o: sum(1 for r in results if r["outcome"] == o) for o in ("no_longer_supported", "weakened", "depends_on_distrusted_time")},
        "hypotheses_affected": hyps,
        "independent_written_sources": {"before": independent(written), "after": independent(written - excluded)},
        "limits": ("Recalculated from the citations and passages already recorded. The detectors are not re-run, so a finding that "
                   "would appear only without the excluded item is not discovered here. Nothing was changed in the case."),
    }


# ------------------------------------------------------------------------------------------ competing hypotheses

def hypothesis_matrix(db: Session, case_id: str) -> dict:
    """Evidence items against every recorded hypothesis. Cells are relations found in the text, never weights."""
    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
    hyps = db.execute(select(Hypothesis).where(Hypothesis.case_id == case_id).order_by(Hypothesis.created_at)).scalars().all()
    cols, cell = [], {}
    for h in hyps:
        claims = (h.analysis or {}).get("claims", [])
        cols.append({"hypothesis_id": h.id, "statement": h.statement, "status": h.status, "analysed": bool(h.analysis),
                     "claims": len(claims), "claims_nothing_supports": [c["claim"] for c in claims if c["status"] == "unsupported"]})
        for c in claims:
            for kind in ("support", "conflict"):
                for s in c[kind]:
                    if s["evidence_id"] in evs:
                        d = cell.setdefault((s["evidence_id"], h.id), {"support": [], "conflict": []})
                        d[kind].append({"claim": c["claim"], "quote": (s.get("quote") or s.get("text") or "")[:240], "passage_id": s.get("passage_id")})
    rows = []
    for eid in sorted({e for e, _h in cell}, key=lambda i: evs[i].evidence_number):
        cells, rel = {}, []
        for h in hyps:
            d = cell.get((eid, h.id))
            r = "not_addressed" if d is None else "mixed" if d["support"] and d["conflict"] else "supports" if d["support"] else "contradicts"
            rel.append(r)
            cells[h.id] = {"relation": r, **({"support": d["support"][:3], "conflict": d["conflict"][:3]} if d else {})}
        rows.append({"evidence_id": eid, "evidence_number": evs[eid].evidence_number, "filename": evs[eid].original_filename,
                     "cells": cells, "distinguishes": len(hyps) > 1 and len(set(rel)) > 1})
    return {
        "method": "hypothesis-matrix-v1 (relations from the per-claim hypothesis review)",
        "hypotheses": cols, "rows": rows,
        "distinguishing_evidence": [r["evidence_number"] for r in rows if r["distinguishes"]],
        "non_distinguishing_evidence": [r["evidence_number"] for r in rows if not r["distinguishes"]],
        "what_would_help": [{"hypothesis_id": c["hypothesis_id"], "seek_evidence_for": c["claims_nothing_supports"]}
                            for c in cols if c["claims_nothing_supports"]],
        "reading_guide": ("'supports' means a passage uses the same terms as a claim; 'contradicts' means the closest passage carries a "
                          "different value. Neither is proof. There are no totals: counting cells would treat repeated or dependent "
                          "sources as independent and would reward the theory that was written in the most detail. Evidence that relates "
                          "the same way to every hypothesis does not help choose between them."),
    }
