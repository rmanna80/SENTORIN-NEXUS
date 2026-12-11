"""Agent 5 - Evidence Connection Analyst: knowledge-graph construction and graph queries.

The graph is derived data and is rebuilt from the database; investigator verification
status on an edge is carried across rebuilds by the edge's natural key.

Guard rails:
  * object-label nodes ("car", "bottle") are *weak*: sharing a label is not a relationship,
    so they are excluded from path finding, clustering and missing-link suggestions;
  * observed and hypothetical edges are distinguished by ``hypothetical``;
  * no centrality measure is computed or exposed: centrality is not evidence of anything.
"""
from __future__ import annotations

from collections import defaultdict

import networkx as nx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from nexus_core.models import (
    Case,
    Contradiction,
    DetectedObject,
    Document,
    Event,
    Evidence,
    ExtractedEntity,
    GraphEdge,
    GraphNode,
    Hypothesis,
    uid,
)

METHOD = "graph-build-v1"
ENTITY_NODE_TYPES = {"location": "location", "organization": "organization", "identifier": "identifier",
                     "coordinate": "location", "date": "date",
                     "person": "person", "phone": "phone", "email_address": "email_address", "account": "account"}
WEAK_TYPES = {"object_label", "date", "case"}


def build_graph(db: Session, case_id: str, cross_image: dict | None = None) -> dict:
    case = db.get(Case, case_id)
    old_status = {}
    old_nodes = {n.id: n for n in db.execute(select(GraphNode).where(GraphNode.case_id == case_id)).scalars()}
    for e in db.execute(select(GraphEdge).where(GraphEdge.case_id == case_id)).scalars():
        s, t = old_nodes.get(e.source_id), old_nodes.get(e.target_id)
        if s and t and e.verification_status != "unverified":
            old_status[(s.type, s.key, t.type, t.key, e.relation)] = e.verification_status
    db.execute(delete(GraphEdge).where(GraphEdge.case_id == case_id))
    db.execute(delete(GraphNode).where(GraphNode.case_id == case_id))
    db.flush()
    nodes: dict[tuple[str, str], GraphNode] = {}
    edges: dict[tuple[str, str, str], GraphEdge] = {}

    def node(type_: str, key: str, label: str, ref_id: str | None = None, **data) -> GraphNode:
        k = (type_, key)
        if k not in nodes:
            # id assigned here so edges can reference the node without a database round-trip per node
            nodes[k] = GraphNode(id=uid(), org_id=case.org_id, case_id=case_id, type=type_, key=key[:300], label=label[:500], ref_id=ref_id, data=data)
            db.add(nodes[k])
        return nodes[k]

    def edge(a: GraphNode, b: GraphNode, relation: str, *, evidence_ids: list[str], explanation: str, method: str = METHOD,
             hypothetical: bool = False, uncertainty: str = "", **data) -> None:
        k = (a.id, b.id, relation)
        if k in edges:
            edges[k].evidence_ids = sorted(set(edges[k].evidence_ids) | set(evidence_ids))
            return
        status = old_status.get((a.type, a.key, b.type, b.key, relation), "unverified")
        edges[k] = GraphEdge(org_id=case.org_id, case_id=case_id, source_id=a.id, target_id=b.id, relation=relation,
                             hypothetical=hypothetical, evidence_ids=sorted(set(evidence_ids)), method=method,
                             verification_status=status, explanation=explanation, uncertainty=uncertainty, data=data)
        # edges are added to the session only after all nodes are flushed (see the end of build_graph)

    evs = {e.id: e for e in db.execute(select(Evidence).where(Evidence.case_id == case_id, Evidence.status.in_(("completed", "requires_review")))).scalars()}
    docs = {d.evidence_id: d for d in db.execute(select(Document).where(Document.case_id == case_id)).scalars()}
    ev_node = {}
    for e in evs.values():
        typ = {"image": "image", "document": "document", "data": "document"}.get(e.kind, "evidence")
        ev_node[e.id] = node(typ, e.id, f"{e.evidence_number} {e.original_filename}", e.id, kind=e.kind, evidence_number=e.evidence_number,
                             doc_type=docs[e.id].doc_type if e.id in docs else None)
    by_num = {e.evidence_number.upper(): e for e in evs.values()}
    by_file = {e.original_filename.lower(): e for e in evs.values()}

    for e in evs.values():
        if e.duplicate_of_id in ev_node:
            edge(ev_node[e.id], ev_node[e.duplicate_of_id], "duplicates", evidence_ids=[e.id, e.duplicate_of_id],
                 explanation="identical SHA-256", method="sha256")

    ents = db.execute(select(ExtractedEntity).where(ExtractedEntity.case_id == case_id)).scalars().all()
    for en in ents:
        if en.evidence_id not in ev_node or not en.normalized:
            continue
        src = ev_node[en.evidence_id]
        if en.type in ENTITY_NODE_TYPES and not (en.type == "date" and len(en.normalized) != 10):
            n = node(ENTITY_NODE_TYPES[en.type], f"{en.type}:{en.normalized}", en.value)
            edge(n, src, "mentioned_in", evidence_ids=[en.evidence_id], explanation=f"'{en.value}' appears in the text of this item",
                 method=en.method, passage_id=en.passage_id)
        elif en.type == "evidence_ref" and en.normalized in by_num and by_num[en.normalized].id != en.evidence_id:
            edge(src, ev_node[by_num[en.normalized].id], "references", evidence_ids=[en.evidence_id, by_num[en.normalized].id],
                 explanation=f"text refers to {en.normalized}", method=en.method, passage_id=en.passage_id)
        elif en.type == "file_ref":
            if en.normalized in by_file and by_file[en.normalized].id != en.evidence_id:
                edge(src, ev_node[by_file[en.normalized].id], "references", evidence_ids=[en.evidence_id, by_file[en.normalized].id],
                     explanation=f"text names the file '{en.value}'", method=en.method, passage_id=en.passage_id)
            elif en.normalized not in by_file:
                n = node("missing_reference", f"file:{en.normalized}", f"not uploaded: {en.value}")
                edge(src, n, "requires_verification", evidence_ids=[en.evidence_id], hypothetical=True,
                     explanation=f"'{en.value}' is referenced but not present in the case", method=en.method, passage_id=en.passage_id)

    labels: dict[tuple[str, str], int] = defaultdict(int)
    for o in db.execute(select(DetectedObject).where(DetectedObject.case_id == case_id)).scalars():
        if o.evidence_id in ev_node:
            labels[(o.label, o.evidence_id)] += 1
    for (label, eid), n_obj in labels.items():
        n = node("object_label", label, label, weak=True)
        edge(n, ev_node[eid], "appears_in", evidence_ids=[eid], method="object-detector",
             explanation=f"detector reported {n_obj} x '{label}'", uncertainty="detector label only; says nothing about whether it is the same object elsewhere", count=n_obj)

    for c in db.execute(select(Contradiction).where(Contradiction.case_id == case_id)).scalars():
        if c.evidence_a_id in ev_node and c.evidence_b_id in ev_node:
            cn = node("contradiction", c.id, f"conflict: {', '.join(sorted({d['slot'] for d in c.differing}))}", c.id)
            edge(cn, ev_node[c.evidence_a_id], "extracted_from", evidence_ids=[c.evidence_a_id], explanation=c.quote_a[:300], method=c.method)
            edge(cn, ev_node[c.evidence_b_id], "extracted_from", evidence_ids=[c.evidence_b_id], explanation=c.quote_b[:300], method=c.method)
            if c.evidence_a_id != c.evidence_b_id:
                edge(ev_node[c.evidence_a_id], ev_node[c.evidence_b_id], "contradicts", evidence_ids=[c.evidence_a_id, c.evidence_b_id],
                     explanation=c.explanation, method=c.method, uncertainty="the passages may not describe the same matter",
                     contradiction_id=c.id)

    if cross_image:
        for r in cross_image.get("relations", []):
            if r["a"] in ev_node and r["b"] in ev_node:
                edge(ev_node[r["a"]], ev_node[r["b"]], "duplicates" if r["relation"] == "exact_pixels" else "potentially_related_to",
                     evidence_ids=[r["a"], r["b"]], hypothetical=r["relation"] != "exact_pixels", method=cross_image["method"],
                     explanation=f"{r['relation']}: phash distance {r['phash_distance']}, {r['orb_inliers']} consistent feature matches",
                     uncertainty="visual similarity is a candidate relationship, not proof of identity", relation_detail=r["relation"])
        for s in cross_image.get("shared_text", []):
            ids = [o["evidence_id"] for o in s["occurrences"] if o["evidence_id"] in ev_node]
            for a, b in zip(ids, ids[1:], strict=False):
                edge(ev_node[a], ev_node[b], "potentially_related_to", evidence_ids=[a, b], hypothetical=True, method="ocr-shared-distinctive-token",
                     explanation=f"the marking '{s['token']}' was read in both images", uncertainty="OCR may misread characters")

    placed = db.execute(select(Event).where(Event.case_id == case_id, Event.kind == "reported_event", Event.start_utc.is_not(None),
                                            Event.precision.in_(("minute", "second"))).order_by(Event.start_utc).limit(200)).scalars().all()
    prev = None
    for ev_ in placed:
        if ev_.evidence_id not in ev_node:
            continue
        n = node("reported_event", ev_.id, f"{ev_.original_value}: {ev_.title[:80]}", ev_.id, start_utc=ev_.start_utc.isoformat())
        edge(n, ev_node[ev_.evidence_id], "extracted_from", evidence_ids=[ev_.evidence_id], explanation=ev_.title[:300], method=ev_.method)
        if prev is not None and prev[1].start_utc < ev_.start_utc:
            edge(prev[0], n, "occurred_before", evidence_ids=sorted({prev[1].evidence_id, ev_.evidence_id}), method=ev_.method,
                 explanation="ordering of reported times after normalization", uncertainty=ev_.uncertainty or "reported times; time zone may be assumed")
        prev = (n, ev_)

    for h in db.execute(select(Hypothesis).where(Hypothesis.case_id == case_id)).scalars():
        hn = node("hypothesis", h.id, h.statement[:120], h.id, origin=h.origin)
        for claim in (h.analysis or {}).get("claims", []):
            for stance, rel in (("support", "supports"), ("conflict", "contradicts")):
                for c in claim.get(stance, []):
                    if c["evidence_id"] in ev_node:
                        edge(ev_node[c["evidence_id"]], hn, rel, evidence_ids=[c["evidence_id"]], hypothetical=True,
                             method="hypothesis-review-v1", explanation=c.get("quote", "")[:300],
                             uncertainty="lexical matching against an investigator theory; requires review")
    db.flush()                      # all nodes first ...
    db.add_all(edges.values())      # ... then the edges that reference them
    db.flush()
    return {"nodes": len(nodes), "edges": len(edges), "method": METHOD,
            "hypothetical_edges": sum(1 for e in edges.values() if e.hypothetical)}


# ----------------------------------------------------------------------------- queries

def load(db: Session, case_id: str, include_weak: bool = False) -> tuple[nx.Graph, dict[str, GraphNode]]:
    nodes = {n.id: n for n in db.execute(select(GraphNode).where(GraphNode.case_id == case_id)).scalars()}
    g = nx.Graph()
    for n in nodes.values():
        if include_weak or n.type not in WEAK_TYPES:
            g.add_node(n.id, type=n.type, label=n.label)
    for e in db.execute(select(GraphEdge).where(GraphEdge.case_id == case_id)).scalars():
        if e.source_id in g and e.target_id in g:
            g.add_edge(e.source_id, e.target_id, relation=e.relation, hypothetical=e.hypothetical, edge_id=e.id)
    return g, nodes


def shortest_path(db: Session, case_id: str, source: str, target: str) -> list[dict] | None:
    g, nodes = load(db, case_id)
    if source not in g or target not in g:
        return None
    try:
        path = nx.shortest_path(g, source, target)
    except nx.NetworkXNoPath:
        return None
    out = []
    for i, nid in enumerate(path):
        step = {"node_id": nid, "type": nodes[nid].type, "label": nodes[nid].label}
        if i:
            d = g.edges[path[i - 1], nid]
            step["via"] = {"relation": d["relation"], "hypothetical": d["hypothetical"], "edge_id": d["edge_id"]}
        out.append(step)
    return out


def components(db: Session, case_id: str) -> list[list[str]]:
    g, _ = load(db, case_id)
    return [sorted(c) for c in sorted(nx.connected_components(g), key=len, reverse=True)]


def clusters(db: Session, case_id: str) -> list[list[str]]:
    g, _ = load(db, case_id)
    if g.number_of_edges() == 0:
        return []
    return [sorted(c) for c in nx.community.greedy_modularity_communities(g) if len(c) > 1]


def missing_links(db: Session, case_id: str, min_shared: int = 2) -> list[dict]:
    """Evidence pairs sharing >= ``min_shared`` specific entities (identifier/location/organization)
    that have no direct edge. Suggestions for an investigator to look at - not relationships."""
    g, nodes = load(db, case_id)
    ev_types = {"image", "document", "evidence"}
    shared: dict[tuple[str, str], list[str]] = defaultdict(list)
    for nid, n in nodes.items():
        if n.type in ("identifier", "location", "organization") and nid in g:
            evs = sorted(x for x in g.neighbors(nid) if nodes[x].type in ev_types)
            if len(evs) <= 6:
                for i, a in enumerate(evs):
                    for b in evs[i + 1:]:
                        shared[(a, b)].append(n.label)
    out = []
    for (a, b), labels in shared.items():
        if len(labels) >= min_shared and not g.has_edge(a, b):
            out.append({"a": {"node_id": a, "label": nodes[a].label, "evidence_id": nodes[a].ref_id},
                        "b": {"node_id": b, "label": nodes[b].label, "evidence_id": nodes[b].ref_id}, "shared_entities": sorted(labels),
                        "note": "these items mention the same specific entities but nothing links them directly; review whether they are related"})
    return sorted(out, key=lambda x: -len(x["shared_entities"]))[:50]
