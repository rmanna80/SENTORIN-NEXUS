"""AI Case Assistant: case-scoped, citation-first question answering.

Three answer modes, reported to the user on every response:
  * structured  - the question maps to data the system has already computed (missing items,
                  conflicts, detected objects, unverified findings...). Answered from records.
  * extractive  - hybrid retrieval; the answer is the most relevant passages, quoted verbatim.
  * generated   - only when a local language model is enabled: the model writes sentences from
                  the retrieved sources, and every sentence is then checked by the Verification
                  Analyst. Sentences without a valid, supporting citation are removed.
If retrieval does not find passages that cover the question, the assistant says the
available evidence does not support a conclusion.
"""
from __future__ import annotations

import re
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.hypothesis_analyst import analyze_hypothesis
from agents.verification_analyst import check_citation, claim_supported
from engines.reasoning import llm
from engines.retrieval.search import Hit, search
from nexus_core.models import (
    Anomaly,
    Contradiction,
    DetectedObject,
    DocumentPassage,
    Evidence,
    Finding,
    Hypothesis,
    Timeline,
)
from nexus_core.storage import Vault

MIN_COVERAGE = 0.5
CLASS_BY_SOURCE = {"document": "reported_statement", "transcript": "reported_statement", "image_ocr": "computed_result",
                   "description": "computed_result"}
RE_EVNUM = re.compile(r"\bEV-\d{3,6}\b", re.I)


def _cite(db: Session, case_id: str, n: int, *, ev: Evidence, passage: DocumentPassage | None = None, quote: str = "",
          locator: dict | None = None, kind: str = "") -> dict | None:
    loc = dict(locator or {})
    if passage is not None:
        loc = {"page": passage.page_number, **{k: v for k, v in (passage.locator or {}).items()
                                               if k in ("bbox", "t_start", "t_end", "frame_id", "frame_index")}, **loc}
    payload = {"evidence_id": ev.id, "passage_id": passage.id if passage else None, "quote": quote, "locator": loc}
    if not check_citation(db, case_id, payload).ok:
        return None
    return {"n": n, **payload, "evidence_number": ev.evidence_number, "filename": ev.original_filename, "evidence_kind": ev.kind,
            "source_kind": kind or (passage.source_kind if passage else "record"),
            "extraction_method": passage.extraction_method if passage else "system-record"}


class _Builder:
    def __init__(self, db: Session, case_id: str):
        self.db, self.case_id = db, case_id
        self.evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}
        self.statements: list[dict] = []
        self.n = 0

    def add(self, text: str, classification: str, cites: list[dict]) -> None:
        resolved = []
        for c in cites:
            ev = self.evs.get(c.get("evidence_id") or "")
            if ev is None:
                continue
            self.n += 1
            p = self.db.get(DocumentPassage, c["passage_id"]) if c.get("passage_id") else None
            cit = _cite(self.db, self.case_id, self.n, ev=ev, passage=p, quote=c.get("quote", ""), locator=c.get("locator"))
            if cit:
                resolved.append(cit)
            else:
                self.n -= 1
        if resolved:  # a factual statement with no surviving citation is not shown
            self.statements.append({"text": text, "classification": classification, "citations": resolved})

    def done(self, mode: str, lead: str, empty: str, limitations: list[str] | None = None) -> dict:
        if not self.statements:
            return {"mode": mode, "insufficient": True, "answer": empty, "statements": [], "limitations": limitations or []}
        return {"mode": mode, "insufficient": False, "answer": lead, "statements": self.statements, "limitations": limitations or []}


def _anomaly_cites(a: Anomaly) -> list[dict]:
    out = [{"evidence_id": loc.get("evidence_id"), "passage_id": loc.get("passage_id"),
            "locator": {k: v for k, v in loc.items() if k in ("page", "row", "column", "metadata")}} for loc in (a.locators or [])]
    return out or [{"evidence_id": e, "locator": {"record": "evidence"}} for e in a.evidence_ids]


def _missing(b: _Builder) -> dict:
    cats = ("missing_referenced_file", "missing_attachment", "inventory_item_not_uploaded", "unprocessed_evidence",
            "incomplete_provenance", "inventory_sequence_gap")
    for a in b.db.execute(select(Anomaly).where(Anomaly.case_id == b.case_id, Anomaly.category.in_(cats)).order_by(Anomaly.category)).scalars():
        b.add(a.description, "computed_result", _anomaly_cites(a))
    return b.done("structured", "Items the records indicate are missing or incomplete:",
                  "No missing references, attachments or unprocessed items are currently recorded. Run case analysis if evidence was added recently.",
                  ["Based on file names, labels and inventory rows; a renamed file would not be matched."])


def _conflicts(b: _Builder, time_only: bool) -> dict:
    q = select(Contradiction).where(Contradiction.case_id == b.case_id)
    if time_only:
        q = q.where(Contradiction.kind == "time_conflict")
    for c in b.db.execute(q).scalars():
        diff = "; ".join(f"{d['slot']}: \"{d['a']}\" vs \"{d['b']}\"" for d in c.differing)
        b.add(f"Two statements differ ({diff}). Which is accurate has not been determined.", "contradicted_claim",
              [{"evidence_id": c.evidence_a_id, "passage_id": c.passage_a_id, "quote": c.quote_a},
               {"evidence_id": c.evidence_b_id, "passage_id": c.passage_b_id, "quote": c.quote_b}])
    if time_only:
        tl = b.db.execute(select(Timeline).where(Timeline.case_id == b.case_id).order_by(Timeline.created_at.desc())).scalars().first()
        for c in (tl.conflicts if tl else []):
            b.add(c["description"], "computed_result", [{"evidence_id": e, "locator": {"record": "timeline-event"}} for e in c["evidence_ids"]])
    return b.done("structured", "Conflicting records found by the contradiction and timeline checks:",
                  "No conflicting statements are currently recorded for this case.",
                  ["Conflicts are detected between similarly worded sentences with different values; differently worded conflicts can be missed."])


def _objects(b: _Builder, numbers: list[str]) -> dict:
    per: dict[str, dict[str, list[DetectedObject]]] = defaultdict(lambda: defaultdict(list))
    for o in b.db.execute(select(DetectedObject).where(DetectedObject.case_id == b.case_id)).scalars():
        per[o.evidence_id][o.label].append(o)
    for eid, labels in sorted(per.items(), key=lambda kv: b.evs[kv[0]].evidence_number if kv[0] in b.evs else ""):
        ev = b.evs.get(eid)
        if ev is None or (numbers and ev.evidence_number.upper() not in numbers):
            continue
        text = f"{ev.evidence_number}: detector reported " + ", ".join(f"{len(v)} x {k}" for k, v in sorted(labels.items())) + "."
        cites = [{"evidence_id": eid, "locator": {"bbox": {"x": o.x, "y": o.y, "w": o.w, "h": o.h}, "label": o.label,
                                                  "detector_score": o.score, **({"frame_id": o.frame_id} if o.frame_id else {})}}
                 for v in labels.values() for o in v[:3]]
        b.add(text, "computed_result", cites)
    return b.done("structured", "Objects reported by the local object detector (labels are detector output, not confirmed identifications):",
                  "The detector reported no objects for the requested photographs, or they have not been processed.",
                  ["Detector covers 80 everyday categories only; anything else is not detected. Scores are uncalibrated."])


def _same_scene(b: _Builder) -> dict:
    for f in b.db.execute(select(Finding).where(Finding.case_id == b.case_id, Finding.category == "cross_image",
                                                Finding.review_status != "superseded")).scalars():
        b.add(f"{f.title}. {f.description}", "possible_connection",
              [{"evidence_id": c.evidence_id, "passage_id": c.passage_id, "quote": c.quote, "locator": c.locator} for c in f.citations])
    return b.done("structured", "Candidate visual relationships between photographs:",
                  "No candidate same-scene or duplicate photographs are recorded. Run case analysis to compare photographs.",
                  ["Visual similarity is a candidate relationship, not proof of the same scene or object."])


def _changes(b: _Builder, numbers: list[str]) -> dict:
    from agents.vision_analyst import compare_two

    by = {e.evidence_number.upper(): e for e in b.evs.values()}
    a, c = by.get(numbers[0]), by.get(numbers[1])
    if a is None or c is None or a.kind != "image" or c.kind != "image":
        return {"mode": "structured", "insufficient": True, "statements": [], "limitations": [],
                "answer": "Both items must be photographs in this case (give two evidence numbers, e.g. EV-0003 and EV-0007)."}
    r = compare_two(b.db, Vault(), a, c)
    if r["relation"] == "none":
        b.add(f"{a.evidence_number} and {c.evidence_number} could not be aligned ({r['orb_inliers']} consistent feature matches), "
              "so a region-by-region comparison is not meaningful.", "computed_result",
              [{"evidence_id": a.id, "locator": {}}, {"evidence_id": c.id, "locator": {}}])
    else:
        regs = r["changed_regions"]
        b.add(f"After aligning {c.evidence_number} to {a.evidence_number} ({r['relation']}), {len(regs)} region(s) differ.",
              "computed_result", [{"evidence_id": a.id, "locator": {"regions": regs[:8]}}, {"evidence_id": c.id, "locator": {}}])
    return b.done("structured", "Comparison of the two photographs:", "Comparison unavailable.",
                  ["Differences also arise from lighting, viewpoint and compression; inspect the regions on the originals."])


def _unverified(b: _Builder) -> dict:
    for f in b.db.execute(select(Finding).where(Finding.case_id == b.case_id, Finding.review_status.in_(("new", "under_review", "inconclusive")))
                          .order_by(Finding.number)).scalars():
        b.add(f"Finding #{f.number} [{f.review_status}] {f.title}", f.classification,
              [{"evidence_id": c.evidence_id, "passage_id": c.passage_id, "quote": c.quote, "locator": c.locator} for c in f.citations[:3]])
    return b.done("structured", "Findings that no investigator has verified yet:", "There are no unverified findings.")


def _alternatives(b: _Builder) -> dict:
    for f in b.db.execute(select(Finding).where(Finding.case_id == b.case_id, Finding.review_status.in_(("new", "under_review")))
                          .order_by(Finding.number).limit(15)).scalars():
        if f.alternative_explanations:
            b.add(f"Finding #{f.number} ({f.title}) - explanations that also fit: " + "; ".join(f.alternative_explanations) + ".",
                  "ai_hypothesis", [{"evidence_id": c.evidence_id, "passage_id": c.passage_id, "quote": c.quote, "locator": c.locator} for c in f.citations[:2]])
    return b.done("structured", "Alternative explanations recorded against open findings (hypotheses, not facts):",
                  "No open findings with recorded alternative explanations.")


def _theory(b: _Builder, question: str) -> dict:
    h = b.db.execute(select(Hypothesis).where(Hypothesis.case_id == b.case_id, Hypothesis.origin == "investigator")
                     .order_by(Hypothesis.updated_at.desc())).scalars().first()
    if h is None:
        return {"mode": "structured", "insufficient": True, "statements": [], "limitations": [],
                "answer": "No investigator theory is recorded for this case. Add one under Hypothesis Review and ask again."}
    res = analyze_hypothesis(b.db, h)
    for cl in res["claims"]:
        for c in cl["conflict"]:
            diff = "; ".join(f"{d['slot']}: theory \"{d['a']}\" vs record \"{d['b']}\"" for d in c["differing"])
            b.add(f"Against the claim \"{cl['claim']}\": {diff}.", "contradicted_claim",
                  [{"evidence_id": c["evidence_id"], "passage_id": c["passage_id"], "quote": c["quote"]}])
    extra = [f"Skeptic: {x['text']}" for x in res["skeptic"]["challenges"]]
    out = b.done("structured", f"Evidence that differs from the theory \"{h.statement[:200]}\":",
                 "No passage with values conflicting with the recorded theory was found. That is not confirmation of the theory.",
                 res["limitations"])
    out["skeptic"] = extra
    if res["assumptions"]:
        out["unsupported_assumptions"] = res["assumptions"]
    return out


def _retrieval(b: _Builder, question: str) -> dict:
    hits = search(b.db, b.case_id, question, limit=8)
    good = [h for h in hits if h.coverage >= MIN_COVERAGE]
    if not good:
        return {"mode": "extractive", "insufficient": True, "statements": [], "limitations": [],
                "answer": "The available evidence does not support a conclusion on this question: no passage in this case covers enough of "
                          "what was asked. Closest material, if any, is listed for reference only.",
                "closest": [{"evidence_number": h.evidence_number, "text": h.text[:200], "coverage": h.coverage} for h in hits[:3]]}
    st = llm.status()
    if st["available"]:
        # Passages that read like instructions to an AI are never given to the model at all.
        clean = [h for h in good if not h.locator.get("instruction_like_text")]
        gen = _generate(b, question, clean[:6]) if clean else None
        if gen is not None:
            return gen
    for h in good[:5]:
        label = {"document": "states", "transcript": "machine transcript reads", "image_ocr": "text read by OCR",
                 "description": "automated description"}[h.source_kind]
        if h.locator.get("instruction_like_text"):
            label = "contains instruction-like text, shown as evidence content only"
        b.add(f"{h.evidence_number} ({h.filename}) - {label}: \"{h.text[:500]}\"", CLASS_BY_SOURCE[h.source_kind],
              [{"evidence_id": h.evidence_id, "passage_id": h.passage_id, "quote": h.text[:500]}])
    return b.done("extractive", "Most relevant passages in this case (quoted verbatim; no interpretation added):",
                  "The available evidence does not support a conclusion on this question.",
                  ["Extractive mode: passages are ranked by lexical relevance. Read them in context before relying on them."])


def _generate(b: _Builder, question: str, hits: list[Hit]) -> dict | None:
    sources = [(i, f"{h.evidence_number} {h.filename} ({h.source_kind})", h.text[:900]) for i, h in enumerate(hits, start=1)]
    prompt = (f"{llm.sources_block(sources)}\n\nQUESTION: {question}\n\n"
              'Return JSON: {"insufficient": bool, "sentences": [{"text": str, "sources": [int]}]}. '
              "Use at most 5 sentences. Only state what the sources state.")
    try:
        out = llm.generate_json(prompt)
    except llm.LLMUnavailable:
        return None
    removed = 0
    for s in out.get("sentences", []) if isinstance(out.get("sentences"), list) else []:
        if not isinstance(s, dict):
            continue
        text = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", str(s.get("text", ""))).strip()
        nums = [n for n in s.get("sources", []) if isinstance(n, int) and 1 <= n <= len(hits)]
        ok, _ = claim_supported(text, [hits[n - 1].text for n in nums])
        if not text or not nums or not ok:
            removed += 1
            continue
        b.add(text, "ai_hypothesis", [{"evidence_id": hits[n - 1].evidence_id, "passage_id": hits[n - 1].passage_id,
                                       "quote": hits[n - 1].text[:500]} for n in nums])
    if not b.statements:
        return None  # fall back to extractive rather than show unverified generated text
    res = b.done("generated", "Model-written summary of the cited passages (each sentence passed citation verification):", "",
                 [f"Written by local model {llm.status().get('model')}. {removed} sentence(s) were removed for lacking a supporting citation.",
                  "Generated wording is an interpretation; the cited passages are the evidence."])
    return res


ROUTES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(what|which).*\b(changed|differ(?:s|ent|ences?)?)\b.*\b(photo|image|picture|EV-)", re.I), "changes"),
    (re.compile(r"\b(theory|hypothesis)\b", re.I), "theory"),
    (re.compile(r"\b(missing|not (?:been )?uploaded|haven't been uploaded|absent)\b", re.I), "missing"),
    (re.compile(r"\bconflict\w*\s+(time|timestamp)|\b(time|timestamp)s?\b.*\b(conflict|contradict|inconsisten|discrepan)", re.I), "time_conflicts"),
    (re.compile(r"\b(contradict\w*|conflicting|inconsistent|inconsistenc\w+|discrepanc\w+)\b", re.I), "conflicts"),
    (re.compile(r"\b(objects?|items?)\b.*\b(appear|visible|shown?|in)\b.*\b(photo\w*|image\w*|picture\w*)", re.I), "objects"),
    (re.compile(r"\b(same scene|similar (?:photo|image)\w*|duplicate (?:photo|image)\w*|show the same)\b", re.I), "same_scene"),
    (re.compile(r"\b(unverified|not (?:yet )?verified|remain\w* unverified|pending review)\b", re.I), "unverified"),
    (re.compile(r"\balternative explanation", re.I), "alternatives"),
]


def answer(db: Session, case_id: str, question: str) -> dict:
    b = _Builder(db, case_id)
    numbers = [n.upper() for n in RE_EVNUM.findall(question)]
    route = next((name for rx, name in ROUTES if rx.search(question)), "retrieval")
    if route == "changes" and len(numbers) < 2:
        route = "retrieval"
    res = {"changes": lambda: _changes(b, numbers), "theory": lambda: _theory(b, question), "missing": lambda: _missing(b),
           "time_conflicts": lambda: _conflicts(b, True), "conflicts": lambda: _conflicts(b, False),
           "objects": lambda: _objects(b, numbers), "same_scene": lambda: _same_scene(b), "unverified": lambda: _unverified(b),
           "alternatives": lambda: _alternatives(b), "retrieval": lambda: _retrieval(b, question)}[route]()
    res["route"] = route
    res["llm"] = llm.status()["detail"]
    return res
