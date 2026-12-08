"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { can, useAuth } from "@/lib/store";
import { GRAPH_COLORS } from "@/components/GraphView";
import { Badge, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

const GraphView = dynamic(() => import("@/components/GraphView"), { ssr: false });

export default function GraphPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [weak, setWeak] = useState(false);
  const [types, setTypes] = useState<string[]>([]);
  const [rels, setRels] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [sel, setSel] = useState<{ kind: "node" | "edge"; id: string } | null>(null);
  const [pathEnds, setPathEnds] = useState<string[]>([]);
  const [path, setPath] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  const g = useQuery({ queryKey: ["graph", caseId, weak], queryFn: () => api("/graphs", { params: { case_id: caseId, include_weak: weak } }) });
  const st = useQuery({ queryKey: ["graph-structure", caseId], queryFn: () => api("/graphs/structure", { params: { case_id: caseId } }) });
  const allTypes = useMemo(() => [...new Set((g.data?.nodes || []).map((n: any) => n.type))].sort() as string[], [g.data]);
  const allRels = useMemo(() => [...new Set((g.data?.edges || []).map((e: any) => e.relation))].sort() as string[], [g.data]);
  const nodes = useMemo(() => (g.data?.nodes || []).filter((n: any) => (!types.length || types.includes(n.type)) && (!search || n.label.toLowerCase().includes(search.toLowerCase()))), [g.data, types, search]);
  const edges = useMemo(() => { const ids = new Set(nodes.map((n: any) => n.id)); return (g.data?.edges || []).filter((e: any) => ids.has(e.source_id) && ids.has(e.target_id) && (!rels.length || rels.includes(e.relation))); }, [g.data, nodes, rels]);
  const byId = useMemo(() => Object.fromEntries((g.data?.nodes || []).map((n: any) => [n.id, n])), [g.data]);
  const node = sel?.kind === "node" ? byId[sel.id] : null;
  const edge = sel?.kind === "edge" ? (g.data?.edges || []).find((e: any) => e.id === sel.id) : null;
  const nodeEdges = node ? (g.data?.edges || []).filter((e: any) => e.source_id === node.id || e.target_id === node.id) : [];
  const toggle = (arr: string[], v: string, set: (a: string[]) => void) => set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  function onSelect(kind: "node" | "edge", id: string) {
    setSel({ kind, id });
    if (kind === "node") setPathEnds((p) => (p.length >= 2 ? [id] : p.includes(id) ? p : [...p, id]));
  }
  async function findPath() {
    setError(null);
    try { setPath(await api("/graphs/path", { params: { case_id: caseId, source: pathEnds[0], target: pathEnds[1] } })); } catch (e) { setError(e); }
  }
  async function review(status: string) {
    try { await api(`/graphs/edges/${edge.id}`, { method: "PATCH", body: { verification_status: status } }); qc.invalidateQueries({ queryKey: ["graph", caseId] }); } catch (e) { setError(e); }
  }
  async function rebuild() {
    try { await api("/graphs", { body: { case_id: caseId } }); qc.invalidateQueries({ queryKey: ["graph", caseId] }); qc.invalidateQueries({ queryKey: ["graph-structure", caseId] }); } catch (e) { setError(e); }
  }
  if (g.isLoading) return <Loading />;
  const hl = path?.path ? [...path.path.map((p: any) => p.node_id), ...path.path.filter((p: any) => p.via).map((p: any) => p.via.edge_id)] : [];
  return (
    <div className="h-full flex flex-col">
      <div className="px-4 py-2 border-b border-line flex flex-wrap items-center gap-2">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100 mr-2">Evidence Graph</h1>
        <input className="input w-48" placeholder="Search nodes" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search graph nodes" />
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={weak} onChange={(e) => setWeak(e.target.checked)} /> Show object-label and date nodes</label>
        <span className="text-[12px] text-slate-500">{nodes.length} nodes · {edges.length} relationships</span>
        {can(user, "analysis.run") && <button className="btn ml-auto" onClick={rebuild}>Rebuild graph</button>}
      </div>
      <div className="px-4 py-1.5 border-b border-line flex flex-wrap gap-1.5 items-center">
        <span className="label !mb-0">Node types</span>
        {allTypes.map((t) => <button key={t} aria-pressed={types.includes(t)} onClick={() => toggle(types, t, setTypes)} className={`rounded border px-1.5 text-[12px] ${types.includes(t) ? "border-accent text-sky-200" : "border-line text-slate-400"}`}><span className="inline-block w-2 h-2 rounded-full mr-1" style={{ background: GRAPH_COLORS[t] || "#94a3b8" }} />{t.replace(/_/g, " ")}</button>)}
        <span className="label !mb-0 ml-3">Relationships</span>
        {allRels.map((t) => <button key={t} aria-pressed={rels.includes(t)} onClick={() => toggle(rels, t, setRels)} className={`rounded border px-1.5 text-[12px] ${rels.includes(t) ? "border-accent text-sky-200" : "border-line text-slate-400"}`}>{t.replace(/_/g, " ")}</button>)}
      </div>
      <div className="flex-1 min-h-0 flex">
        <div className="flex-1 min-w-0 relative">
          {nodes.length ? <GraphView nodes={nodes} edges={edges} onSelect={onSelect} highlight={hl} /> : <Empty>The graph is empty. Run case analysis to build it.</Empty>}
          <div className="absolute left-2 bottom-2 bg-ink-900/90 border border-line rounded px-2 py-1 text-[12px] text-slate-400">
            <span className="inline-block w-6 border-t border-slate-500 align-middle mr-1" /> observed in evidence
            <span className="inline-block w-6 border-t border-dashed border-amber-600 align-middle mx-1 ml-3" /> hypothetical / candidate
            <span className="inline-block w-6 border-t border-emerald-500 align-middle mx-1 ml-3" /> verified by an investigator
          </div>
        </div>
        <aside className="w-80 shrink-0 border-l border-line overflow-auto" aria-label="Graph details">
          <div className="px-3 py-2 text-[12px] text-slate-500 border-b border-line">{g.data.note}</div>
          <ErrorNote error={error} />
          <Panel title="Path between two nodes" className="m-2">
            <div className="p-2 space-y-1.5">
              <div className="text-slate-400">Click two nodes: {pathEnds.map((id) => byId[id]?.label).filter(Boolean).join(" → ") || "none selected"}</div>
              <div className="flex gap-1.5"><button className="btn-primary" disabled={pathEnds.length !== 2} onClick={findPath}>Find shortest path</button><button className="btn" onClick={() => { setPathEnds([]); setPath(null); }}>Clear</button></div>
              {path && (path.path ? <ol className="space-y-0.5">{path.path.map((p: any, i: number) => <li key={i}>{p.via && <span className={`mono text-[12px] ${p.via.hypothetical ? "text-amber-300" : "text-slate-500"}`}>— {p.via.relation.replace(/_/g, " ")}{p.via.hypothetical ? " (hypothetical)" : ""} → </span>}<span className="text-slate-200">{p.label}</span></li>)}</ol> : <div className="text-slate-500">No path (weak label/date nodes are never used for paths).</div>)}
              {path && <div className="text-[12px] text-slate-500">{path.note}</div>}
            </div>
          </Panel>
          {node && (
            <Panel title={`Node: ${node.type.replace(/_/g, " ")}`} className="m-2">
              <div className="p-2 space-y-1.5">
                <div className="text-slate-100">{node.label}</div>
                {node.ref_id && ["image", "document", "evidence"].includes(node.type) && <Link className="btn" href={`/cases/${caseId}/evidence/${node.ref_id}`}>Open evidence item</Link>}
                <div className="label">Relationships ({nodeEdges.length})</div>
                {nodeEdges.map((e: any) => <button key={e.id} className="block w-full text-left rounded hover:bg-ink-800 px-1 py-0.5" onClick={() => setSel({ kind: "edge", id: e.id })}>
                  <span className={`mono text-[12px] ${e.hypothetical ? "text-amber-300" : "text-slate-500"}`}>{e.relation.replace(/_/g, " ")}</span> {byId[e.source_id === node.id ? e.target_id : e.source_id]?.label || "(filtered)"}</button>)}
              </div>
            </Panel>)}
          {edge && (
            <Panel title="Relationship" className="m-2">
              <div className="p-2 space-y-1.5">
                <div className="text-slate-100">{byId[edge.source_id]?.label} <span className="mono text-sky-300">{edge.relation.replace(/_/g, " ")}</span> {byId[edge.target_id]?.label}</div>
                <div className="flex gap-1"><Badge value={edge.hypothetical ? "possible_connection" : "ok"} label={edge.hypothetical ? "hypothetical" : "observed"} t={edge.hypothetical ? "amber" : "slate"} /><Badge value={edge.verification_status} /></div>
                <div><span className="label">Explanation</span>{edge.explanation}</div>
                {edge.uncertainty && <div><span className="label">Uncertainty</span><span className="text-amber-200/90">{edge.uncertainty}</span></div>}
                <div className="tech text-[12px] text-slate-500">Method: {edge.method} · supporting evidence items: {edge.evidence_ids.length}</div>
                <div className="flex flex-wrap gap-1">{edge.evidence_ids.map((id: string) => <Link key={id} className="btn mono" href={`/cases/${caseId}/evidence/${id}`}>open source</Link>)}</div>
                {can(user, "finding.review") && <div className="flex gap-1.5"><button className="btn-primary" onClick={() => review("verified")}>Mark verified</button><button className="btn-danger" onClick={() => review("rejected")}>Reject</button><button className="btn" onClick={() => review("unverified")}>Reset</button></div>}
              </div>
            </Panel>)}
          {st.data && (
            <Panel title="Structure" className="m-2">
              <div className="p-2 space-y-2">
                <div className="text-slate-400">{st.data.connected_components.length} connected component(s); {st.data.clusters.length} cluster(s).</div>
                <div className="label">Possible missing links ({st.data.missing_links.length})</div>
                {st.data.missing_links.length ? st.data.missing_links.map((m: any, i: number) => <div key={i} className="border-b border-line/50 pb-1"><span className="text-slate-200">{m.a.label}</span> and <span className="text-slate-200">{m.b.label}</span><div className="text-[12px] text-slate-500">both mention: {m.shared_entities.join(", ")}. {m.note}</div></div>) : <div className="text-slate-500">None suggested.</div>}
              </div>
            </Panel>)}
        </aside>
      </div>
    </div>
  );
}
