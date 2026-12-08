"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { can, useAuth } from "@/lib/store";
import { Badge, Empty, ErrorNote, Field, Loading, Modal, Panel } from "@/components/ui";

export default function Cases() {
  const user = useAuth((s) => s.user);
  const router = useRouter();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [archived, setArchived] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ case_number: "", title: "", category: "general", description: "", context: "" });
  const [error, setError] = useState<unknown>(null);
  const list = useQuery({ queryKey: ["cases", q, status, archived], queryFn: () => api("/cases", { params: { q, status, include_archived: archived } }) });

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try { const c = await api("/cases", { body: form }); router.push(`/cases/${c.id}`); } catch (err) { setError(err); }
  }
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Cases</h1>
        {can(user, "case.create") && <button className="btn-primary" onClick={() => setCreating(true)}>New case</button>}
      </div>
      <div className="flex gap-2">
        <input className="input max-w-sm" placeholder="Filter by number, title, description" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter cases" />
        <select className="input w-40" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
          <option value="">Any status</option>{["open", "active", "suspended", "closed", "archived"].map((s) => <option key={s}>{s}</option>)}
        </select>
        <label className="flex items-center gap-2 text-slate-400"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Include archived</label>
      </div>
      <Panel>
        {list.isLoading ? <Loading /> : list.error ? <div className="p-3"><ErrorNote error={list.error} /></div> : !list.data.items.length ? <Empty>No cases. You only see cases you are a member of.</Empty> : (
          <table className="w-full">
            <thead><tr><th className="th">Case</th><th className="th">Title</th><th className="th">Category</th><th className="th">Status</th><th className="th">Evidence</th><th className="th">Findings to review</th><th className="th">Updated</th></tr></thead>
            <tbody>{list.data.items.map((c: any) => (
              <tr key={c.id} className="hover:bg-ink-800">
                <td className="td mono"><Link className="text-sky-300 hover:underline" href={`/cases/${c.id}`}>{c.case_number}</Link></td>
                <td className="td text-slate-200">{c.title} {c.is_synthetic && <Badge value="x" label="FICTIONAL" t="amber" />}</td>
                <td className="td">{c.category}</td><td className="td"><Badge value={c.status} t="slate" /></td>
                <td className="td tabular-nums">{c.evidence_total}</td>
                <td className="td tabular-nums">{(c.finding_counts.new || 0) + (c.finding_counts.under_review || 0)}</td>
                <td className="td mono text-slate-500">{fmtTime(c.updated_at)}</td>
              </tr>))}</tbody>
          </table>)}
      </Panel>
      {creating && (
        <Modal title="New case" onClose={() => setCreating(false)}>
          <form onSubmit={create} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Case number"><input className="input mono" required maxLength={80} value={form.case_number} onChange={(e) => setForm({ ...form, case_number: e.target.value })} /></Field>
              <Field label="Category"><input className="input" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} /></Field>
            </div>
            <Field label="Title"><input className="input" required maxLength={300} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
            <Field label="Description"><textarea className="input" rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
            <Field label="Case context for analysis"><textarea className="input" rows={3} value={form.context} onChange={(e) => setForm({ ...form, context: e.target.value })} /></Field>
            <ErrorNote error={error} />
            <button className="btn-primary">Create case</button>
          </form>
        </Modal>
      )}
    </div>
  );
}
