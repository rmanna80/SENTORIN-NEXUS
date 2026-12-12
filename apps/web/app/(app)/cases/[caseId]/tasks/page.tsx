"use client";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Badge, Empty, ErrorNote, Field, Loading, Panel } from "@/components/ui";

const KIND: Record<string, string> = { lead: "Lead to follow", task: "Task", request: "Record to obtain" };
const STATUS: Record<string, string> = { open: "Open", in_progress: "In progress", done: "Done", not_pursued: "Not pursued" };
const TONE: Record<string, any> = { open: "amber", in_progress: "blue", done: "green", not_pursued: "slate" };

export default function TasksPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const sp = useSearchParams();
  const qc = useQueryClient();
  const [show, setShow] = useState<"open" | "">("open");
  const [error, setError] = useState<unknown>(null);
  const [form, setForm] = useState({ title: "", detail: "", kind: "task", assigned_to_id: "", due_date: "", finding_id: "" });
  const [closing, setClosing] = useState<{ id: string; status: string; outcome: string } | null>(null);
  const q = useQuery({ queryKey: ["actions", caseId, show], queryFn: () => api("/actions", { params: { case_id: caseId, status: show } }) });
  const run = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); qc.invalidateQueries({ queryKey: ["actions", caseId] }); } catch (e) { setError(e); } };
  useEffect(() => {
    const f = sp.get("finding");
    if (f) setForm((x) => ({ ...x, finding_id: f, title: sp.get("title") || x.title, detail: sp.get("detail") || x.detail }));
  }, [sp]);
  if (q.isLoading) return <Loading />;
  const items = q.data?.items || [], loose = q.data?.unsettled_findings_without_a_task || [];
  const create = () => run(async () => {
    await api("/actions", { body: { case_id: caseId, title: form.title, detail: form.detail, kind: form.kind, due_date: form.due_date,
      assigned_to_id: form.assigned_to_id || null, finding_id: form.finding_id || null } });
    setForm({ title: "", detail: "", kind: "task", assigned_to_id: "", due_date: "", finding_id: "" });
  });
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Leads &amp; Tasks</h1>
      <ErrorNote error={error || q.error} />
      <Panel title={form.finding_id ? "New task for a finding" : "New lead or task"}>
        <form className="p-3 grid md:grid-cols-6 gap-3" onSubmit={(e) => { e.preventDefault(); create(); }}>
          <div className="md:col-span-4"><Field label="What needs doing"><input className="input" required minLength={3} maxLength={300} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} aria-label="What needs doing" /></Field></div>
          <Field label="Kind"><select className="input" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} aria-label="Kind">{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Due"><input type="date" className="input" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} aria-label="Due date" /></Field>
          <div className="md:col-span-4"><Field label="Detail (optional)"><input className="input" value={form.detail} onChange={(e) => setForm({ ...form, detail: e.target.value })} aria-label="Detail" /></Field></div>
          <Field label="Assigned to"><select className="input" value={form.assigned_to_id} onChange={(e) => setForm({ ...form, assigned_to_id: e.target.value })} aria-label="Assigned to"><option value="">Nobody yet</option>{(q.data?.members || []).map((m: any) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
          <div className="flex items-end"><button className="btn-primary w-full">Add</button></div>
          {form.finding_id && <div className="md:col-span-6 text-[12px] text-slate-500">Linked to a finding. <button type="button" className="link" onClick={() => setForm({ ...form, finding_id: "" })}>Remove the link</button></div>}
        </form>
      </Panel>
      {loose.length > 0 && (
        <Panel title={`Findings a reviewer could not settle, with no task (${loose.length})`}>
          <ul data-testid="loose-findings">{loose.map((f: any) => (
            <li key={f.id} className="px-3 py-2 border-b border-line/60 flex gap-3 items-start">
              <div className="flex-1 text-[13px]"><span className="mono text-slate-500">F-{f.number}</span> <span className="text-slate-200">{f.title}</span>
                {f.suggested && <div className="text-slate-500 text-[12px]">How to verify: {f.suggested}</div>}</div>
              <button className="btn shrink-0" onClick={() => setForm({ ...form, finding_id: f.id, title: `Follow up F-${f.number}`, detail: f.suggested || "" })}>Add a task</button>
            </li>))}</ul>
        </Panel>)}
      <Panel title={`${show === "open" ? "Open" : "All"} (${items.length})`} actions={
        <label className="flex items-center gap-2 text-[13px] text-slate-300"><input type="checkbox" checked={show === ""} onChange={(e) => setShow(e.target.checked ? "" : "open")} /> Show closed</label>}>
        {!items.length ? <Empty>{show === "open" ? "Nothing open. Tasks are added by people, here or from a finding; the analysis never creates them." : "No leads or tasks recorded."}</Empty> : (
          <ul data-testid="task-list">{items.map((a: any) => (
            <li key={a.id} className="px-3 py-3 border-b border-line/60">
              <div className="flex flex-wrap items-center gap-2">
                <span className="mono text-slate-500">T-{a.number}</span>
                <span className="text-slate-100 font-medium">{a.title}</span>
                <Badge value={a.status} label={STATUS[a.status]} t={TONE[a.status]} />
                {a.overdue && <Badge value="overdue" label="Overdue" t="red" />}
                <span className="text-[12px] text-slate-500">{KIND[a.kind]}{a.assigned_to ? ` · ${a.assigned_to}` : " · unassigned"}{a.due_date ? ` · due ${a.due_date}` : ""}
                  {a.finding_number ? <> · <Link className="link" href={`/cases/${caseId}/findings`}>F-{a.finding_number}</Link></> : null}</span>
                <span className="ml-auto flex gap-2">
                  {a.status === "open" && <button className="btn" onClick={() => run(() => api(`/actions/${a.id}`, { method: "PATCH", body: { status: "in_progress" } }))}>Start</button>}
                  {(a.status === "open" || a.status === "in_progress") && <>
                    <button className="btn" onClick={() => setClosing({ id: a.id, status: "done", outcome: "" })}>Done</button>
                    <button className="btn" onClick={() => setClosing({ id: a.id, status: "not_pursued", outcome: "" })}>Not pursuing</button></>}
                </span>
              </div>
              {a.detail && <div className="text-[13px] text-slate-400 mt-1">{a.detail}</div>}
              {a.outcome && <div className="text-[13px] text-slate-300 mt-1"><span className="label">Outcome</span> {a.outcome}</div>}
              {closing && closing.id === a.id && (() => { const c = closing; return (
                <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(async () => { await api(`/actions/${a.id}`, { method: "PATCH", body: { status: c.status, outcome: c.outcome } }); setClosing(null); }); }}>
                  <input className="input" autoFocus required minLength={10} placeholder={c.status === "done" ? "What was done and what it showed" : "Why this is not being pursued"}
                    aria-label="Outcome" value={c.outcome} onChange={(e) => setClosing({ ...c, outcome: e.target.value })} />
                  <button className="btn-primary">Record</button><button type="button" className="btn" onClick={() => setClosing(null)}>Cancel</button>
                </form>); })()}
            </li>))}</ul>)}
      </Panel>
    </div>
  );
}
