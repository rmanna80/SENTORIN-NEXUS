"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useUi } from "@/lib/store";
import { Badge, Empty, Loading, Panel } from "@/components/ui";

export default function Documents() {
  const { caseId } = useParams<{ caseId: string }>();
  const open = useUi((s) => s.openSource);
  const docs = useQuery({ queryKey: ["evidence-list", caseId, "docs"], queryFn: async () => {
    const [a, b] = await Promise.all([api("/evidence", { params: { case_id: caseId, kind: "document", limit: 500 } }), api("/evidence", { params: { case_id: caseId, kind: "data", limit: 500 } })]);
    return [...a.items, ...b.items];
  } });
  const con = useQuery({ queryKey: ["contradictions", caseId], queryFn: () => api("/contradictions", { params: { case_id: caseId } }) });
  const profiles = useQuery({ queryKey: ["observations", caseId, "document_profile"], queryFn: () => api("/observations", { params: { case_id: caseId, kind: "document_profile", limit: 500 } }) });
  const prof: Record<string, any> = Object.fromEntries((profiles.data?.items || []).map((o: any) => [o.evidence_id, o.data]));
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Document Intelligence</h1>
      <Panel title={`Conflicting statements${con.data ? ` (${con.data.total})` : ""}`}>
        <div className="px-3 py-2 text-[12px] text-slate-500 border-b border-line">Both original passages are shown side by side. The system does not decide which statement is accurate, and a conflict is not evidence of deception.</div>
        {con.isLoading ? <Loading /> : !con.data?.items.length ? <Empty>No conflicting statements recorded. Run case analysis after adding documents.</Empty> : con.data.items.map((c: any) => (
          <div key={c.id} className="border-b border-line/70 p-3">
            <div className="flex flex-wrap items-center gap-1.5 mb-2"><Badge value="contradicted_claim" label={c.kind.replace(/_/g, " ")} />
              {c.differing.map((d: any, i: number) => <span key={i} className="mono rounded border border-amber-800 bg-amber-950/30 px-1.5 text-amber-200">{d.slot}{d.subject ? ` (${d.subject})` : ""}: {String(d.a)} ≠ {String(d.b)}</span>)}</div>
            <div className="grid md:grid-cols-2 gap-3">
              {[["a", c.quote_a, c.passage_a_id, c.evidence_a_id], ["b", c.quote_b, c.passage_b_id, c.evidence_b_id]].map(([k, quote, pid, eid]) => (
                <button key={k as string} className="text-left rounded border border-line bg-ink-900 p-2 hover:border-accent-dim"
                  onClick={() => open({ evidence_id: eid as string, passage_id: pid as string, quote: quote as string, evidence_number: c[k as string].evidence_number, filename: c[k as string].filename })}>
                  <div className="mono text-sky-300">{c[k as string].evidence_number} <span className="text-slate-500">{c[k as string].filename}</span></div>
                  <p className="text-slate-200 mt-1">“{quote as string}”</p>
                </button>))}
            </div>
            <div className="tech text-[12px] text-slate-500 mt-1">{c.method}</div>
          </div>))}
      </Panel>
      <Panel title="Documents">
        {docs.isLoading ? <Loading /> : !docs.data?.length ? <Empty>No documents in this case.</Empty> : (
          <table className="w-full"><thead><tr><th className="th">Evidence</th><th className="th">File</th><th className="th">Type (rule-based)</th><th className="th">Pages</th><th className="th">Passages</th><th className="th">OCR pages</th><th className="th">Status</th></tr></thead>
            <tbody>{docs.data.map((e: any) => (
              <tr key={e.id} className="hover:bg-ink-800"><td className="td mono"><Link className="text-sky-300 hover:underline" href={`/cases/${caseId}/evidence/${e.id}`}>{e.evidence_number}</Link></td>
                <td className="td text-slate-200">{e.original_filename}</td><td className="td">{prof[e.id]?.doc_type?.replace(/_/g, " ") || "-"}</td><td className="td tabular-nums">{prof[e.id]?.pages ?? "-"}</td>
                <td className="td tabular-nums">{prof[e.id]?.passages ?? "-"}</td><td className="td tabular-nums">{prof[e.id]?.ocr_pages ?? "-"}</td><td className="td"><Badge value={e.status} /></td></tr>))}</tbody></table>)}
      </Panel>
    </div>
  );
}
