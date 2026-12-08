"use client";
import cytoscape from "cytoscape";
import { useEffect, useRef } from "react";

const COLORS: Record<string, string> = {
  image: "#38bdf8", document: "#a78bfa", evidence: "#94a3b8", location: "#34d399", organization: "#f472b6", identifier: "#facc15",
  contradiction: "#f59e0b", hypothesis: "#fb923c", reported_event: "#64748b", missing_reference: "#ef4444", object_label: "#475569", date: "#475569",
};

export default function GraphView({ nodes, edges, onSelect, highlight }: { nodes: any[]; edges: any[]; onSelect: (kind: "node" | "edge", id: string) => void; highlight?: string[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    const cy = cytoscape({
      container: ref.current,
      elements: [
        ...nodes.map((n) => ({ data: { id: n.id, label: n.label.length > 34 ? n.label.slice(0, 33) + "…" : n.label, type: n.type } })),
        ...edges.map((e) => ({ data: { id: e.id, source: e.source_id, target: e.target_id, label: e.relation.replace(/_/g, " "), hyp: e.hypothetical ? 1 : 0, status: e.verification_status } })),
      ],
      style: [
        { selector: "node", style: { "background-color": (el: any) => COLORS[el.data("type")] || "#94a3b8", label: "data(label)", color: getComputedStyle(document.documentElement).getPropertyValue("--slate-300").trim().replace(/(\d+) (\d+) (\d+)/, "rgb($1,$2,$3)") || "#334155", "font-size": 9, "text-valign": "bottom", "text-margin-y": 3, width: 16, height: 16, "text-wrap": "ellipsis", "text-max-width": "140px" } },
        { selector: "node[type='contradiction'], node[type='hypothesis'], node[type='missing_reference']", style: { shape: "diamond" } },
        { selector: "node[type='image'], node[type='document'], node[type='evidence']", style: { shape: "round-rectangle", width: 22, height: 16 } },
        { selector: "edge", style: { width: 1.2, "line-color": "#94a3b8", "target-arrow-color": "#94a3b8", "target-arrow-shape": "triangle", "curve-style": "bezier", label: "data(label)", "font-size": 7, color: "#64748b", "text-rotation": "autorotate" } },
        // hypothetical relationships are always visually distinct: dashed, amber
        { selector: "edge[hyp = 1]", style: { "line-style": "dashed", "line-color": "#b45309", "target-arrow-color": "#b45309" } },
        { selector: "edge[status = 'verified']", style: { "line-color": "#10b981", "target-arrow-color": "#10b981", "line-style": "solid" } },
        { selector: "edge[status = 'rejected']", style: { "line-color": "#7f1d1d", "target-arrow-color": "#7f1d1d", opacity: 0.5 } },
        { selector: ".hl", style: { "border-width": 3, "border-color": "#f59e0b", "line-color": "#f59e0b", "target-arrow-color": "#f59e0b", width: 3 } },
        { selector: ":selected", style: { "border-width": 3, "border-color": "#38bdf8", "line-color": "#38bdf8" } },
      ] as any,
      layout: { name: "cose", animate: false, nodeRepulsion: () => 60000, idealEdgeLength: () => 120, nodeOverlap: 24, componentSpacing: 90, gravity: 0.3, numIter: 2500, padding: 30 } as any,
      wheelSensitivity: 0.3,
    });
    cy.on("tap", "node", (e) => onSelect("node", e.target.id()));
    cy.on("tap", "edge", (e) => onSelect("edge", e.target.id()));
    cyRef.current = cy;
    return () => cy.destroy();
  }, [nodes, edges]);
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().removeClass("hl");
    (highlight || []).forEach((id) => cy.getElementById(id).addClass("hl"));
  }, [highlight]);
  return <div ref={ref} className="w-full h-full bg-ink-950" role="application" aria-label="Evidence graph. Use the tables beside the graph for a text alternative." />;
}

export const GRAPH_COLORS = COLORS;
