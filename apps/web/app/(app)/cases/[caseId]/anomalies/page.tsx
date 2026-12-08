"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Badge, Cite, Empty, Loading, Panel } from "@/components/ui";

export default function Anomalies() {
  const { caseId } = useParams<{ caseId: string }>();
  const [cat, setCat] = useState("");
  const q = useQuery({ queryKey: ["anomalies", caseId], queryFn: () => api("/anomalies", { params: { case_id: caseId, limit: 500 } }) });
  if (q.isLoading) return <Loading />;
  const cats = [...new Set((q.data?.items || []).map((a: any) => a.category))].sort() as string[];
  const items = (q.data?.items || []).filter((a: any) => !cat || a.category === cat);
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Anomalies</h1>
      <p className="text-[12px] text-slate-500 max-w-3xl">Anomalies are irregularities in the records: discrepancies, gaps and unusual values. Severity rates the data-quality issue only. An anomaly is not an indication of wrongdoing, and nothing here rates a person.</p>
      <div className="flex flex-wrap gap-1.5">
        <button className={!cat ? "btn-primary" : "btn"} onClick={() => setCat("")}>All ({q.data?.items.length || 0})</button>
        {cats.map((c) => <button key={c} className={cat === c ? "btn-primary" : "btn"} onClick={() => setCat(c)}>{c.replace(/_/g, " ")} ({q.data.items.filter((a: any) => a.category === c).length})</button>)}
      </div>
      <Panel>
        {!items.length ? <Empty>No anomalies recorded. Run case analysis after adding evidence.</Empty> : items.map((a: any) => (
          <article key={a.id} className="px-3 py-2.5 border-b border-line/70 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5"><Badge value={a.category} t="slate" /><Badge value={a.data_quality_severity} label={`data-quality severity: ${a.data_quality_severity}`} t={a.data_quality_severity === "high" ? "red" : a.data_quality_severity === "medium" ? "amber" : "slate"} /></div>
            <p className="text-slate-100">{a.description}</p>
            <div className="grid md:grid-cols-2 gap-x-6 gap-y-1 text-slate-400">
              <div><span className="label">Why it was flagged</span>{a.reason}</div>
              <div><span className="label">Benign explanations</span>{a.benign_explanations.join("; ") || "-"}</div>
              <div><span className="label">Uncertainty</span>{a.uncertainty || "-"}</div>
              <div><span className="label">How to verify</span>{a.verification_procedure || "-"}</div>
            </div>
            <div className="flex flex-wrap gap-1 items-center"><span className="tech text-[12px] text-slate-500">{a.method}</span>
              {(a.locators.length ? a.locators : a.evidence.map((e: any) => ({ evidence_id: e.id }))).map((l: any, i: number) => {
                const e = a.evidence.find((x: any) => x.id === l.evidence_id) || {};
                return <Cite key={i} c={{ evidence_id: l.evidence_id, evidence_number: e.evidence_number, filename: e.filename, passage_id: l.passage_id, quote: l.passage_id ? undefined : undefined, locator: { page: l.page, row: l.row, metadata: l.metadata } }} />;
              })}</div>
          </article>))}
      </Panel>
    </div>
  );
}
