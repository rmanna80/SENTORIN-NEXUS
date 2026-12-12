"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, download } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { can, useAuth } from "@/lib/store";
import { Badge, Empty, ErrorNote, Loading, Modal, Panel } from "@/components/ui";

export default function Reports() {
  const { caseId } = useParams<{ caseId: string }>();
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [type, setType] = useState("case_summary");
  const [error, setError] = useState<unknown>(null);
  const [view, setView] = useState<any>(null);
  const types = useQuery({ queryKey: ["report-types"], queryFn: () => api("/reports/types") });
  const list = useQuery({ queryKey: ["reports", caseId], queryFn: () => api("/reports", { params: { case_id: caseId } }) });
  const run = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); qc.invalidateQueries({ queryKey: ["reports", caseId] }); } catch (e) { setError(e); } };
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Reports</h1>
      {can(user, "report.create") && (
        <Panel title="Generate a report">
          <div className="p-3 flex gap-2">
            <select className="input max-w-sm" value={type} onChange={(e) => setType(e.target.value)} aria-label="Report type">{Object.entries(types.data?.types || {}).map(([k, v]) => <option key={k} value={k}>{String(v)}</option>)}</select>
            <button className="btn-primary" onClick={() => run(() => api("/reports", { body: { case_id: caseId, type } }))}>Generate draft</button>
          </div>
          <div className="px-3 pb-3 text-[12px] text-slate-500">Reports are compiled from database records and are marked DRAFT until a user with approval rights approves them. Every export is audit-logged.</div>
        </Panel>)}
      {can(user, "evidence.export") && <Disclosure caseId={caseId} onError={setError} />}
      <ErrorNote error={error} />
      <Panel title="Reports for this case">
        {list.isLoading ? <Loading /> : !list.data?.items.length ? <Empty>No reports generated.</Empty> : (
          <table className="w-full"><thead><tr><th className="th">Report</th><th className="th">Status</th><th className="th">Generated</th><th className="th">Content SHA-256</th><th className="th">Actions</th></tr></thead>
            <tbody>{list.data.items.map((r: any) => (
              <tr key={r.id}><td className="td text-slate-200">{r.title}</td><td className="td"><Badge value={r.status} label={r.status === "approved" ? `approved ${fmtTime(r.approved_at)}` : "DRAFT — not approved"} /></td>
                <td className="td mono text-slate-500">{fmtTime(r.created_at)}</td><td className="td mono text-slate-500"><span className="tech">{r.content_sha256.slice(0, 16)}…</span></td>
                <td className="td"><div className="flex flex-wrap gap-1">
                  <button className="btn" onClick={async () => setView(await api(`/reports/${r.id}`))}>View</button>
                  {can(user, "evidence.export") && ["pdf", "docx", "csv", "json"].map((f) => <button key={f} className="btn uppercase" onClick={() => run(() => download(`/reports/${r.id}/export`, `${r.type}.${f}`, { params: { format: f } }))}>{f}</button>)}
                  {can(user, "report.approve") && r.status !== "approved" && <button className="btn-primary" onClick={() => run(() => api(`/reports/${r.id}/approve`, { method: "POST" }))}>Approve</button>}
                </div></td></tr>))}</tbody></table>)}
      </Panel>
      {view && (
        <Modal title={view.title} onClose={() => setView(null)} wide>
          <div className="space-y-3 max-h-[70vh] overflow-auto">
            <Badge value={view.status} label={view.status === "approved" ? "APPROVED" : "DRAFT — AI-ASSISTED OUTPUT — NOT REVIEWED OR APPROVED"} />
            <div className="text-slate-400">{view.content.header.author} · {view.content.header.generated_at} · {view.content.header.verification_summary}</div>
            <div className="text-[12px] text-slate-500">Models: {view.content.header.models.join("; ") || "none"}</div>
            {view.content.sections.map((s: any, i: number) => (
              <section key={i}><h3 className="text-slate-100 font-medium mt-2">{s.title}</h3>
                {s.paragraphs?.map((p: string, j: number) => <p key={j} className="text-slate-300">{p}</p>)}
                {s.table?.rows.length > 0 && <div className="overflow-auto border border-line rounded mt-1"><table className="w-full"><thead><tr>{s.table.columns.map((c: string) => <th key={c} className="th">{c}</th>)}</tr></thead>
                  <tbody>{s.table.rows.slice(0, 300).map((r: any[], j: number) => <tr key={j}>{r.map((c, k) => <td key={k} className="td text-[13px]">{String(c ?? "")}</td>)}</tr>)}</tbody></table></div>}
              </section>))}
          </div>
        </Modal>)}
    </div>
  );
}


function Disclosure({ caseId, onError }: { caseId: string; onError: (e: unknown) => void }) {
  const est = useQuery({ queryKey: ["disclosure-estimate", caseId], queryFn: () => api("/disclosure/estimate", { params: { case_id: caseId } }) });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const get = async (originals: boolean) => {
    setBusy(true); onError(null); setDone("");
    try { await download(`/disclosure/package?case_id=${caseId}&originals=${originals}`, "disclosure.zip"); setDone("Package produced. The export has been recorded in the custody log of every file."); }
    catch (e) { onError(e); } finally { setBusy(false); }
  };
  const mb = est.data ? (est.data.bytes / 1048576).toFixed(1) : "…";
  const over = est.data && est.data.bytes > est.data.limit_bytes;
  return (
    <Panel title="Disclosure package">
      <div className="p-3 space-y-2 text-[13px] text-slate-300" data-testid="disclosure">
        <p>One zip file for a prosecutor, defence reviewer or auditor: every original file, a hash list they can check with one command, the full custody log, and <b>every</b> finding
          whatever a reviewer decided, including rejected ones. Nothing can be left out of it.</p>
        <p className="text-slate-500">{est.data?.files ?? "…"} file(s), {mb} MB{est.data?.quarantined ? `; ${est.data.quarantined} quarantined file(s) are listed but their contents are not included` : ""}.
          {over ? " The originals are over the size limit for one package; use the records-only package and copy originals from the vault backup." : ""}</p>
        <div className="flex gap-2 items-center">
          <button className="btn-primary" disabled={busy || !!over} onClick={() => get(true)}>{busy ? "Preparing…" : "Download full package"}</button>
          <button className="btn" disabled={busy} onClick={() => get(false)}>Records only (no originals)</button>
          {done && <span role="status" className="text-[12px] text-slate-500">{done}</span>}
        </div>
      </div>
    </Panel>
  );
}
