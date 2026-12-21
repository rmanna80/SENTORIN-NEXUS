from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import case_assistant, connection_analyst, timeline_analyst
from agents import findings as findings_mod
from agents.hypothesis_analyst import analyze_hypothesis
from apps.api.deps import client_ip, current_user, page, ser
from engines.retrieval.search import search
from nexus_core.db import get_db
from nexus_core.models import (
    REVIEW_STATUSES,
    Anomaly,
    Case,
    ChatMessage,
    Contradiction,
    Event,
    Evidence,
    EvidenceMetadata,
    ExtractedEntity,
    Finding,
    GraphEdge,
    GraphNode,
    Hypothesis,
    Observation,
    ReviewRecord,
    Timeline,
    User,
)
from security.audit import audit
from security.authorization import case_for, member_case_ids, require

router = APIRouter(tags=["intelligence"])


def _evnums(db: Session, case_id: str) -> dict[str, dict]:
    return {e.id: {"evidence_number": e.evidence_number, "filename": e.original_filename, "evidence_kind": e.kind}
            for e in db.execute(select(Evidence).where(Evidence.case_id == case_id)).scalars()}


# ----------------------------------------------------------------------------- findings

def _finding_out(f: Finding, evn: dict) -> dict:
    return ser(f, "id", "case_id", "number", "title", "description", "category", "classification", "source_type", "source_id",
               "extraction_method", "model_version", "alternative_explanations", "uncertainty", "verification_procedure", "review_status",
               "assigned_reviewer_id", "reviewer_notes", "verification_report", "revision", "revision_history", "affected_by_evidence",
               "created_at", "updated_at",
               citations=[{**ser(c, "id", "evidence_id", "stance", "passage_id", "locator", "quote", "extraction_method", "validated"),
                           **evn.get(c.evidence_id, {})} for c in f.citations])


def _finding(db: Session, user: User, finding_id: str, permission: str = "evidence.read") -> Finding:
    f = db.get(Finding, finding_id)
    if f is None or f.org_id != user.org_id:
        raise HTTPException(404, "finding not found")
    case_for(db, user, f.case_id, permission)
    return f


@router.get("/findings")
def list_findings(case_id: str, category: str = "", review_status: str = "", include_superseded: bool = False, limit: int = 200, offset: int = 0,
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    q = select(Finding).where(Finding.case_id == case.id).order_by(Finding.number)
    if category:
        q = q.where(Finding.category == category)
    if review_status:
        q = q.where(Finding.review_status == review_status)
    elif not include_superseded:
        q = q.where(Finding.review_status != "superseded")
    evn = _evnums(db, case.id)
    return page(db, q, limit, offset, lambda f: _finding_out(f, evn))


@router.get("/findings/{finding_id}")
def get_finding(finding_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _finding(db, user, finding_id)
    out = _finding_out(f, _evnums(db, f.case_id))
    out["reviews"] = [ser(r, "id", "reviewer_id", "from_status", "to_status", "notes", "created_at") for r in db.execute(
        select(ReviewRecord).where(ReviewRecord.finding_id == f.id).order_by(ReviewRecord.created_at)).scalars()]
    return out


class ReviewIn(BaseModel):
    status: str
    notes: str = Field(default="", max_length=20_000)


@router.post("/findings/{finding_id}/review")
def review_finding(finding_id: str, body: ReviewIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _finding(db, user, finding_id, "finding.review")
    if body.status not in REVIEW_STATUSES or body.status in ("new", "superseded"):
        raise HTTPException(400, "status must be one of: under_review, verified, partially_verified, rejected, inconclusive")
    if body.status in ("rejected", "verified", "partially_verified") and not body.notes.strip():
        raise HTTPException(400, "reviewer notes are required when verifying or rejecting a finding")
    prev = f.review_status
    db.add(ReviewRecord(org_id=f.org_id, case_id=f.case_id, finding_id=f.id, reviewer_id=user.id, from_status=prev, to_status=body.status, notes=body.notes))
    before = {"review_status": prev, "reviewer_notes": f.reviewer_notes}
    f.review_status, f.reviewer_notes, f.assigned_reviewer_id = body.status, body.notes, f.assigned_reviewer_id or user.id
    if body.status == "verified" and f.classification != "investigator_verified":
        before["classification"] = f.classification     # recorded so a case replay can show the earlier label
        f.classification = "investigator_verified"
    f.revision_history = [*f.revision_history, {"revision": f.revision, "at": datetime.now(UTC).isoformat(), "by": user.id,
                                                "changes": before, "reason": f"review: {body.status}"}]
    f.revision += 1
    audit(db, actor=user.id, action="finding.review", org_id=f.org_id, case_id=f.case_id, target_type="finding", target_id=f.id,
          detail={"from": prev, "to": body.status}, ip=client_ip(request))
    db.commit()
    return _finding_out(f, _evnums(db, f.case_id))


class FindingPatch(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    description: str | None = None
    assigned_reviewer_id: str | None = None
    reason: str = Field(min_length=3, max_length=2000)


@router.patch("/findings/{finding_id}")
def correct_finding(finding_id: str, body: FindingPatch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Investigator correction/annotation. The previous text is kept in the revision history."""
    f = _finding(db, user, finding_id, "finding.review")
    changes = {}
    for k in ("title", "description", "assigned_reviewer_id"):
        v = getattr(body, k)
        if v is not None and v != getattr(f, k):
            if k == "assigned_reviewer_id":
                u = db.get(User, v)
                if u is None or u.org_id != user.org_id:
                    raise HTTPException(404, "reviewer not found")
            changes[k] = getattr(f, k)
            setattr(f, k, v)
    if changes:
        f.revision_history = [*f.revision_history, {"revision": f.revision, "at": datetime.now(UTC).isoformat(), "by": user.id,
                                                    "changes": changes, "reason": body.reason}]
        f.revision += 1
        audit(db, actor=user.id, action="finding.corrected", org_id=f.org_id, case_id=f.case_id, target_type="finding", target_id=f.id,
              detail={"fields": sorted(changes)}, ip=client_ip(request))
        db.commit()
    return _finding_out(f, _evnums(db, f.case_id))


class ManualFindingIn(BaseModel):
    case_id: str
    title: str = Field(min_length=3, max_length=500)
    description: str = Field(min_length=3)
    citations: list[dict] = Field(min_length=1)


@router.post("/findings", status_code=201)
def create_finding(body: ManualFindingIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Investigator-authored finding. It goes through the same citation verification as machine findings."""
    case = case_for(db, user, body.case_id, "finding.review")
    fp = findings_mod.fingerprint("manual", user.id, body.title, datetime.now(UTC).isoformat())
    f, report = findings_mod.upsert_finding(
        db, org_id=case.org_id, case_id=case.id, fp=fp, title=body.title, description=body.description, category="investigator_finding",
        classification="reported_statement", source_type="manual", source_id=None, method=f"investigator:{user.id}", citations=body.citations,
        alternatives=[], uncertainty="", verification_procedure="", actor=user.id)
    if f is None:
        raise HTTPException(422, {"message": "citations failed verification", "report": report})
    audit(db, actor=user.id, action="finding.create", org_id=case.org_id, case_id=case.id, target_type="finding", target_id=f.id, ip=client_ip(request))
    db.commit()
    return _finding_out(f, _evnums(db, case.id))


# ----------------------------------------------------------------------------- observations / anomalies / contradictions

@router.get("/observations")
def observations(case_id: str, kind: str = "", evidence_id: str = "", limit: int = 200, offset: int = 0,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    q = select(Observation).where(Observation.case_id == case.id).order_by(Observation.created_at.desc())
    if kind:
        q = q.where(Observation.kind == kind)
    if evidence_id:
        q = q.where(Observation.evidence_id == evidence_id)
    evn = _evnums(db, case.id)
    return page(db, q, limit, offset, lambda o: {**ser(o, "id", "evidence_id", "kind", "classification", "text", "data", "locator", "method", "created_at"),
                                                  **evn.get(o.evidence_id, {})})


@router.get("/anomalies")
def anomalies(case_id: str, category: str = "", limit: int = 200, offset: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    q = select(Anomaly).where(Anomaly.case_id == case.id).order_by(Anomaly.category, Anomaly.created_at)
    if category:
        q = q.where(Anomaly.category == category)
    evn = _evnums(db, case.id)
    return page(db, q, limit, offset, lambda a: ser(
        a, "id", "category", "description", "reason", "evidence_ids", "locators", "benign_explanations", "data_quality_severity",
        "uncertainty", "verification_procedure", "method", "created_at", evidence=[evn.get(e, {}) | {"id": e} for e in a.evidence_ids]))


@router.get("/contradictions")
def contradictions(case_id: str, kind: str = "", limit: int = 200, offset: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    q = select(Contradiction).where(Contradiction.case_id == case.id).order_by(Contradiction.created_at)
    if kind:
        q = q.where(Contradiction.kind == kind)
    evn = _evnums(db, case.id)
    return page(db, q, limit, offset, lambda c: ser(
        c, "id", "kind", "passage_a_id", "passage_b_id", "evidence_a_id", "evidence_b_id", "quote_a", "quote_b", "differing", "explanation",
        "method", "created_at", a=evn.get(c.evidence_a_id, {}), b=evn.get(c.evidence_b_id, {}),
        note="Both passages are shown as written. The system does not decide which is accurate."))


# ----------------------------------------------------------------------------- hypotheses

class HypothesisIn(BaseModel):
    case_id: str
    statement: str = Field(min_length=5, max_length=5000)


class HypothesisPatch(BaseModel):
    statement: str | None = Field(default=None, min_length=5, max_length=5000)
    status: str | None = Field(default=None, pattern="^(open|set_aside|closed)$")


def _hyp_out(h: Hypothesis) -> dict:
    return ser(h, "id", "case_id", "origin", "statement", "status", "author_id", "analysis", "analysis_history", "created_at", "updated_at")


def _hyp(db: Session, user: User, hid: str, permission: str = "evidence.read") -> Hypothesis:
    h = db.get(Hypothesis, hid)
    if h is None or h.org_id != user.org_id:
        raise HTTPException(404, "hypothesis not found")
    case_for(db, user, h.case_id, permission)
    return h


@router.get("/hypotheses")
def list_hypotheses(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    return {"items": [_hyp_out(h) for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id).order_by(Hypothesis.created_at)).scalars()]}


@router.post("/hypotheses", status_code=201)
def create_hypothesis(body: HypothesisIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, body.case_id, "hypothesis.write")
    h = Hypothesis(org_id=case.org_id, case_id=case.id, origin="investigator", statement=body.statement, author_id=user.id)
    db.add(h)
    db.flush()
    analyze_hypothesis(db, h)
    audit(db, actor=user.id, action="hypothesis.create", org_id=case.org_id, case_id=case.id, target_type="hypothesis", target_id=h.id, ip=client_ip(request))
    db.commit()
    return _hyp_out(h)


@router.patch("/hypotheses/{hypothesis_id}")
def patch_hypothesis(hypothesis_id: str, body: HypothesisPatch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    h = _hyp(db, user, hypothesis_id, "hypothesis.write")
    if body.statement is not None:
        h.statement = body.statement
    if body.status is not None:
        h.status = body.status
    if body.statement is not None:
        analyze_hypothesis(db, h)
    audit(db, actor=user.id, action="hypothesis.update", org_id=h.org_id, case_id=h.case_id, target_type="hypothesis", target_id=h.id, ip=client_ip(request))
    db.commit()
    return _hyp_out(h)


@router.post("/hypotheses/{hypothesis_id}/analyze")
def reanalyze_hypothesis(hypothesis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    h = _hyp(db, user, hypothesis_id, "analysis.run")
    analyze_hypothesis(db, h)
    db.commit()
    return _hyp_out(h)


# ----------------------------------------------------------------------------- case model: replay, what-if, matrix

class WhatIfIn(BaseModel):
    case_id: str
    exclude_evidence_ids: list[str] = Field(default_factory=list, max_length=500)
    distrust_time_evidence_ids: list[str] = Field(default_factory=list, max_length=500)


@router.get("/hypotheses/matrix")
def hypotheses_matrix(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Competing hypotheses against the same evidence. No totals and no ranking."""
    from agents import case_model

    case = case_for(db, user, case_id, "evidence.read")
    return case_model.hypothesis_matrix(db, case.id)


@router.get("/case-model")
def case_model_(case_id: str, as_of: datetime | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The case as a single model. With ``as_of`` it is a replay: what was known at that moment."""
    from agents import case_model

    case = case_for(db, user, case_id, "evidence.read")
    return case_model.snapshot(db, case.id, as_of)


@router.get("/case-model/history")
def case_history(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from agents import case_model

    case = case_for(db, user, case_id, "evidence.read")
    return {"items": case_model.history(db, case.id)}


@router.post("/case-model/what-if")
def case_what_if(body: WhatIfIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Counterfactual stress test. Read-only: nothing in the case changes."""
    from agents import case_model

    case = case_for(db, user, body.case_id, "evidence.read")
    return case_model.what_if(db, case.id, body.exclude_evidence_ids, body.distrust_time_evidence_ids)


# ----------------------------------------------------------------------------- people, identifiers, records

@router.get("/entities")
def entities_(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Index of names, numbers, addresses and accounts found in the case's evidence. Alphabetical; no scoring of anyone."""
    from agents import entity_index

    case = case_for(db, user, case_id, "evidence.read")
    return entity_index.index(db, case.id)


@router.get("/entities/detail")
def entity_detail_(case_id: str, kind: str, key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from agents import entity_index

    case = case_for(db, user, case_id, "evidence.read")
    out = entity_index.detail(db, case.id, kind, key)
    if out is None:
        raise HTTPException(404, "Not found in this case")
    return out


@router.get("/workspace")
def workspace_(case_id: str, unit: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The playbook for a kind of investigation, checked against what this case holds. Guidance only."""
    from agents import workspace

    case = case_for(db, user, case_id, "evidence.read")
    return workspace.for_case(db, case, unit)


@router.get("/conversations")
def conversations_(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Message exports as threads, and who-contacts-whom tables for call logs and messages. Counts and order only."""
    from agents import conversations

    case = case_for(db, user, case_id, "evidence.read")
    return conversations.overview(db, case.id)


@router.get("/conversations/thread")
def conversation_thread_(case_id: str, table: str, key: str, q: str = "", offset: int = 0, limit: int = 200,
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    from agents import conversations

    case = case_for(db, user, case_id, "evidence.read")
    out = conversations.thread(db, case.id, table, key, q, max(0, offset), max(1, min(limit, 500)))
    if out is None:
        raise HTTPException(404, "Not found in this case")
    return out


@router.get("/records")
def records_(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Plain summaries of the tables in the case (ledgers, call logs, message exports): how each column was read, totals, busiest pairs."""
    from agents import records_analyst

    case = case_for(db, user, case_id, "evidence.read")
    return {"tables": records_analyst.summaries(db, case.id),
            "note": "Column meanings are inferred from column names. Check how each column was read before relying on a total."}


# ----------------------------------------------------------------------------- timeline

@router.get("/timelines")
def get_timeline(case_id: str, kinds: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    tl = db.execute(select(Timeline).where(Timeline.case_id == case.id).order_by(Timeline.created_at.desc())).scalars().first()
    if tl is None:
        return {"built": False, "events": [], "conflicts": [], "gaps": [], "unplaced": []}
    q = select(Event).where(Event.case_id == case.id, Event.build_id == tl.id).order_by(Event.start_utc)
    if kinds:
        q = q.where(Event.kind.in_(kinds.split(",")))
    evn = _evnums(db, case.id)
    return {"built": True, "timeline_id": tl.id, "built_at": tl.created_at.isoformat(), "params": tl.params,
            "events": [{**ser(e, "id", "evidence_id", "kind", "classification", "title", "original_value", "start_utc", "end_utc", "precision",
                              "timezone_assumed", "uncertainty", "locator", "method"), **evn.get(e.evidence_id, {})} for e in db.execute(q).scalars()],
            "conflicts": tl.conflicts, "gaps": tl.gaps, "unplaced": [{**u, **evn.get(u["evidence_id"], {})} for u in tl.unplaced],
            "note": "File and camera times describe files and device clocks, not necessarily the events depicted. Gaps are intervals without records; nothing is inferred to fill them."}


class TimelineBuildIn(BaseModel):
    case_id: str
    timezone: str | None = None


@router.post("/timelines")
def rebuild_timeline(body: TimelineBuildIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    case = case_for(db, user, body.case_id, "analysis.run")
    if body.timezone:
        try:
            ZoneInfo(body.timezone)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise HTTPException(400, "unknown time zone") from e
    tl = timeline_analyst.build_timeline(db, case.id, body.timezone)
    audit(db, actor=user.id, action="timeline.rebuild", org_id=case.org_id, case_id=case.id, detail={"timezone": body.timezone}, ip=client_ip(request))
    db.commit()
    return {"timeline_id": tl.id, "events": tl.event_count, "conflicts": len(tl.conflicts), "gaps": len(tl.gaps)}


# ----------------------------------------------------------------------------- graph

def _node_out(n: GraphNode) -> dict:
    return ser(n, "id", "type", "key", "label", "ref_id", "data")


def _edge_out(e: GraphEdge) -> dict:
    return ser(e, "id", "source_id", "target_id", "relation", "hypothetical", "evidence_ids", "method", "verification_status",
               "explanation", "uncertainty", "data", "created_at")


@router.get("/graphs")
def get_graph(case_id: str, node_types: str = "", relations: str = "", evidence_id: str = "", include_weak: bool = False,
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    nodes = db.execute(select(GraphNode).where(GraphNode.case_id == case.id)).scalars().all()
    edges = db.execute(select(GraphEdge).where(GraphEdge.case_id == case.id)).scalars().all()
    if not include_weak:
        nodes = [n for n in nodes if n.type not in ("object_label", "date")]
    if node_types:
        keep = set(node_types.split(","))
        nodes = [n for n in nodes if n.type in keep]
    ids = {n.id for n in nodes}
    edges = [e for e in edges if e.source_id in ids and e.target_id in ids]
    if relations:
        keep = set(relations.split(","))
        edges = [e for e in edges if e.relation in keep]
    if evidence_id:
        edges = [e for e in edges if evidence_id in e.evidence_ids]
        ids = {e.source_id for e in edges} | {e.target_id for e in edges}
        nodes = [n for n in nodes if n.id in ids]
    return {"nodes": [_node_out(n) for n in nodes], "edges": [_edge_out(e) for e in edges],
            "legend": {"hypothetical": "dashed - candidate relationship requiring verification", "observed": "solid - present in the evidence text or records"},
            "note": "Graph position or connectedness is not evidence of involvement in anything."}


@router.post("/graphs")
def rebuild_graph(body: TimelineBuildIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from nexus_core.models import AnalysisJob

    case = case_for(db, user, body.case_id, "analysis.run")
    last = db.execute(select(AnalysisJob).where(AnalysisJob.case_id == case.id, AnalysisJob.type == "comprehensive_analysis",
                                                AnalysisJob.status == "succeeded").order_by(AnalysisJob.created_at.desc())).scalars().first()
    out = connection_analyst.build_graph(db, case.id, (last.result.get("steps", {}).get("cross_image") if last else None))
    db.commit()
    return out


@router.get("/graphs/path")
def graph_path(case_id: str, source: str, target: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    path = connection_analyst.shortest_path(db, case.id, source, target)
    return {"path": path, "note": "A path shows how records are linked; it does not show that the things they describe are linked."}


@router.get("/graphs/structure")
def graph_structure(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    return {"connected_components": connection_analyst.components(db, case.id), "clusters": connection_analyst.clusters(db, case.id),
            "missing_links": connection_analyst.missing_links(db, case.id)}


@router.get("/graphs/nodes/{node_id}")
def graph_node(node_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(GraphNode, node_id)
    if n is None or n.org_id != user.org_id:
        raise HTTPException(404, "node not found")
    case_for(db, user, n.case_id, "evidence.read")
    edges = db.execute(select(GraphEdge).where((GraphEdge.source_id == n.id) | (GraphEdge.target_id == n.id))).scalars().all()
    other = {e.target_id if e.source_id == n.id else e.source_id for e in edges}
    nodes = db.execute(select(GraphNode).where(GraphNode.id.in_(other))).scalars().all() if other else []
    return {"node": _node_out(n), "edges": [_edge_out(e) for e in edges], "neighbors": [_node_out(x) for x in nodes]}


class EdgePatch(BaseModel):
    verification_status: str = Field(pattern="^(unverified|verified|rejected)$")


@router.patch("/graphs/edges/{edge_id}")
def verify_edge(edge_id: str, body: EdgePatch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    e = db.get(GraphEdge, edge_id)
    if e is None or e.org_id != user.org_id:
        raise HTTPException(404, "edge not found")
    case_for(db, user, e.case_id, "finding.review")
    e.verification_status = body.verification_status
    audit(db, actor=user.id, action="graph.edge_review", org_id=e.org_id, case_id=e.case_id, target_type="graph_edge", target_id=e.id,
          detail={"status": body.verification_status}, ip=client_ip(request))
    db.commit()
    return _edge_out(e)


# ----------------------------------------------------------------------------- search & chat

@router.get("/search")
def global_search(q: str, case_id: str = "", kinds: str = "", limit: int = 20, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Authorized search. With case_id: one case. Without: every case the caller is a member of -
    each searched separately, so results from different cases are never ranked or mixed in one index."""
    require(user, "evidence.read")
    if len(q.strip()) < 2:
        raise HTTPException(400, "query too short")
    if case_id:
        case_ids = [case_for(db, user, case_id, "evidence.read").id]
    else:
        case_ids = member_case_ids(db, user)
    limit = max(1, min(limit, 50))
    cases = {c.id: c for c in db.execute(select(Case).where(Case.id.in_(case_ids))).scalars()} if case_ids else {}
    like = f"%{q.strip()}%"
    out = {"passages": [], "evidence": [], "findings": [], "cases": []}
    for cid in case_ids:
        c = cases[cid]
        ref = {"case_id": cid, "case_number": c.case_number}
        for h in search(db, cid, q, limit=limit, kinds=kinds.split(",") if kinds else None):
            out["passages"].append({**ref, "evidence_id": h.evidence_id, "evidence_number": h.evidence_number, "filename": h.filename,
                                    "passage_id": h.passage_id, "source_kind": h.source_kind, "page": h.page_number, "locator": h.locator,
                                    "text": h.text[:600], "score": h.score, "coverage": h.coverage, "matched_terms": h.matched_terms})
        for e in db.execute(select(Evidence).where(Evidence.case_id == cid, (Evidence.original_filename.ilike(like)) | (Evidence.evidence_number.ilike(like))
                                                   | (Evidence.sha256 == q.strip().lower()) | (Evidence.description.ilike(like))).limit(limit)).scalars():
            out["evidence"].append({**ref, "evidence_id": e.id, "evidence_number": e.evidence_number, "filename": e.original_filename, "kind": e.kind, "status": e.status})
        for f in db.execute(select(Finding).where(Finding.case_id == cid, (Finding.title.ilike(like)) | (Finding.description.ilike(like))).limit(limit)).scalars():
            out["findings"].append({**ref, "finding_id": f.id, "number": f.number, "title": f.title, "review_status": f.review_status, "category": f.category})
        if q.lower() in c.title.lower() or q.lower() in c.case_number.lower():
            out["cases"].append({**ref, "title": c.title, "status": c.status})
    out["passages"] = sorted(out["passages"], key=lambda h: -h["score"])[: limit * 2] if case_id else out["passages"]
    out["searched_cases"] = len(case_ids)
    return out


class ChatIn(BaseModel):
    case_id: str
    question: str = Field(min_length=2, max_length=4000)


@router.post("/chat")
def chat(body: ChatIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, body.case_id, "evidence.read")
    res = case_assistant.answer(db, case.id, body.question)
    db.add(ChatMessage(org_id=case.org_id, case_id=case.id, user_id=user.id, role="user", content=body.question))
    msg = ChatMessage(org_id=case.org_id, case_id=case.id, user_id=user.id, role="assistant", content=res["answer"], payload=res)
    db.add(msg)
    audit(db, actor=user.id, action="chat.ask", org_id=case.org_id, case_id=case.id, detail={"route": res["route"], "mode": res["mode"]}, ip=client_ip(request))
    db.commit()
    return {"id": msg.id, **res}


@router.get("/chat")
def chat_history(case_id: str, limit: int = 50, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    rows = db.execute(select(ChatMessage).where(ChatMessage.case_id == case.id, ChatMessage.user_id == user.id)
                      .order_by(ChatMessage.created_at.desc()).limit(max(1, min(limit, 200)))).scalars().all()
    return {"items": [ser(m, "id", "role", "content", "payload", "created_at") for m in reversed(rows)]}


# ----------------------------------------------------------------------------- geospatial

@router.get("/geo")
def geo(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Locations already documented in authorized evidence: EXIF GPS positions and coordinates written in
    documents. Street addresses are listed as text only - nothing is geocoded, and no movement or route is inferred."""
    case = case_for(db, user, case_id, "evidence.read")
    evn = _evnums(db, case.id)
    points, addresses = [], []
    for md in db.execute(select(EvidenceMetadata).where(EvidenceMetadata.case_id == case.id, EvidenceMetadata.source == "exif")).scalars():
        g = md.data.get("gps")
        if g:
            points.append({"lat": g["lat"], "lon": g["lon"], "source": "exif-gps", "classification": "extracted_metadata", "evidence_id": md.evidence_id,
                           **evn.get(md.evidence_id, {}), "uncertainty": "device-reported position; accuracy not recorded; may be stale or absent indoors"})
    for e in db.execute(select(ExtractedEntity).where(ExtractedEntity.case_id == case.id, ExtractedEntity.type.in_(("coordinate", "location")))).scalars():
        if e.type == "coordinate":
            lat, lon = (float(x) for x in e.normalized.split(","))
            points.append({"lat": lat, "lon": lon, "source": "document-text", "classification": "reported_statement", "evidence_id": e.evidence_id,
                           "passage_id": e.passage_id, **evn.get(e.evidence_id, {}), "text": e.value,
                           "uncertainty": "coordinates as written in the document; precision as stated"})
        else:
            addresses.append({"text": e.value, "evidence_id": e.evidence_id, "passage_id": e.passage_id, **evn.get(e.evidence_id, {}),
                              "uncertainty": "address as written; not geocoded (no external service is contacted)"})
    return {"points": points, "addresses": addresses}
