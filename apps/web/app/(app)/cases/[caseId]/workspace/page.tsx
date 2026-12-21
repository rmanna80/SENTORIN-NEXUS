"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { can, useAuth } from "@/lib/store";
import { ErrorNote, Loading, Panel } from "@/components/ui";

export default function WorkspacePage() {
  const { caseId } = useParams<{ caseId: string }>();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [unit, setUnit] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState("");
  const q = useQuery({ queryKey: ["workspace", caseId, unit], queryFn: () => api("/workspace", { params: { case_id: caseId, ...(unit ? { unit } : {}) } }) });
  if (q.isLoading && !q.data) return <Loading />;
  const d = q.data;
  const save = async () => {
    setError(null); setSaved("");
    try {
      await api(`/cases/${caseId}`, { method: "PATCH", body: { category: d.unit } });
      setSaved(`This case is now set as: ${d.name}.`); setUnit(null);
      qc.invalidateQueries({ queryKey: ["workspace", caseId] }); qc.invalidateQueries({ queryKey: ["case", caseId] });
    } catch (e) { setError(e); }
  };
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Unit Workspace</h1>
      <ErrorNote error={q.error || error} />
      {d && (<>
        <div className="flex flex-wrap items-end gap-3">
          <label><span className="block text-[12px] text-slate-500 mb-1">Kind of investigation</span>
            <select className="input" aria-label="Kind of investigation" value={d.unit} onChange={(e) => { setUnit(e.target.value); setSaved(""); }}>
              {d.units.map((u: any) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
          {d.unit !== d.case_unit && can(user, "case.update") && <button className="btn-primary" onClick={save}>Use this for the case</button>}
          {d.unit !== d.case_unit && <span className="text-[12px] text-slate-500">You are looking at a different workspace from the one set for this case.</span>}
          {saved && <span role="status" className="text-[12px] text-slate-500">{saved}</span>}
        </div>
        <p className="text-[13px] text-slate-300 max-w-4xl">{d.summary}</p>
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2">
            <Panel title="Where to work, in this order">
              <ol data-testid="workspace-tools">{d.tools.map((t: any, i: number) => (
                <li key={i} className="flex gap-3 px-3 py-2 border-b border-line/60 text-[13px]">
                  <span className="mono text-slate-500 w-5 shrink-0">{i + 1}</span>
                  <span><Link className="link font-medium" href={`/cases/${caseId}/${t.path}`}>{t.screen}</Link><span className="block text-slate-300">{t.use}</span></span>
                </li>))}</ol>
            </Panel>
          </div>
          <div className="space-y-4">
            <Panel title="Evidence these cases usually hold">
              <ul data-testid="workspace-evidence">{d.evidence.map((e: any) => (
                <li key={e.signal} className="flex justify-between gap-3 px-3 py-1.5 border-b border-line/60 text-[13px]">
                  <span className="text-slate-200">{e.label}</span>
                  <span className={e.held ? "text-slate-100 whitespace-nowrap" : "text-amber-300 whitespace-nowrap"}>{e.held ? `${e.held} in this case` : "none read yet"}</span>
                </li>))}</ul>
              {d.also_held.length > 0 && <p className="px-3 py-2 text-[12px] text-slate-500">Also in this case: {d.also_held.map((e: any) => `${e.label.toLowerCase()} (${e.held})`).join("; ")}.</p>}
            </Panel>
            <Panel title="This case now">
              <ul className="text-[13px]">
                <li className="flex justify-between px-3 py-1.5 border-b border-line/60"><Link className="link" href={`/cases/${caseId}/findings`}>Findings awaiting review</Link><span>{d.state.findings_awaiting_review}</span></li>
                <li className="flex justify-between px-3 py-1.5 border-b border-line/60"><Link className="link" href={`/cases/${caseId}/tasks`}>Open leads and tasks</Link><span>{d.state.open_tasks}</span></li>
                <li className="flex justify-between px-3 py-1.5"><Link className="link" href={`/cases/${caseId}/reports`}>Details protected for release</Link><span>{d.state.protected_details}</span></li>
              </ul>
            </Panel>
          </div>
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Panel title="Not built yet for this kind of case">
            {d.not_built_yet.length ? <ul className="list-disc pl-8 pr-3 py-2 text-[13px] text-slate-300 space-y-1">{d.not_built_yet.map((g: string) => <li key={g}>{g}</li>)}</ul>
              : <p className="px-3 py-2 text-[13px] text-slate-500">Nothing specific to this kind of case is outstanding.</p>}
          </Panel>
          <Panel title="What this system will not do">
            <ul className="list-disc pl-8 pr-3 py-2 text-[13px] text-slate-300 space-y-1">{d.will_not_do.map((g: string) => <li key={g}>{g}</li>)}</ul>
          </Panel>
        </div>
        <p className="text-[12px] text-slate-500 max-w-4xl">{d.note}</p>
      </>)}
    </div>
  );
}
