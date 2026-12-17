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
      {can(user, "evidence.export") && <Redaction caseId={caseId} onError={setError} />}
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


const PLAN: Record<string, string> = {
  text: "Redacted in place", pdf: "Redacted in place (text removed from the page)", text_only: "Released as text only, redacted",
  unchecked: "Withheld: cannot be checked by reading", quarantined: "Quarantined: never included",
};

function Redaction({ caseId, onError }: { caseId: string; onError: (e: unknown) => void }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["redactions", caseId], queryFn: () => api("/redactions", { params: { case_id: caseId } }) });
  const n = list.data?.items?.length ?? 0;
  const pv = useQuery({ queryKey: ["redaction-preview", caseId, n], queryFn: () => api("/redactions/preview", { params: { case_id: caseId } }), enabled: n > 0 });
  const [form, setForm] = useState({ text: "", category: "protected_person" });
  const [unchecked, setUnchecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["redactions", caseId] }); qc.invalidateQueries({ queryKey: ["redaction-preview", caseId] }); };
  const add = async (e: React.FormEvent) => {
    e.preventDefault(); onError(null);
    try { await api("/redactions", { method: "POST", body: { case_id: caseId, ...form } }); setForm({ ...form, text: "" }); refresh(); } catch (err) { onError(err); }
  };
  const remove = async (id: string) => { onError(null); try { await api(`/redactions/${id}`, { method: "DELETE" }); refresh(); } catch (err) { onError(err); } };
  const get = async () => {
    setBusy(true); onError(null); setDone("");
    try { await download(`/disclosure/package?case_id=${caseId}&redacted=true&include_unchecked=${unchecked}`, "disclosure_REDACTED.zip"); setDone("Redacted copy produced and recorded. Read it before it is released."); }
    catch (e) { onError(e); } finally { setBusy(false); }
  };
  const t = pv.data?.totals;
  return (
    <Panel title="Redacted copy for release">
      <div className="p-3 space-y-3 text-[13px] text-slate-300" data-testid="redaction">
        <p>When a name, address or number must not leave the case team (a child, a protected witness, an informant), enter it here. A redacted copy of the disclosure package
          replaces it everywhere it is found in text. Originals, and what your team sees on screen, are never changed.</p>
        <form onSubmit={add} className="flex flex-wrap gap-2 items-end">
          <label className="grow min-w-[220px]"><span className="block text-[12px] text-slate-500 mb-1">Detail to protect, exactly as written in the evidence</span>
            <input className="input w-full" required minLength={3} maxLength={300} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} aria-label="Detail to protect" /></label>
          <label><span className="block text-[12px] text-slate-500 mb-1">What it is</span>
            <select className="input" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} aria-label="What it is">
              {Object.entries((list.data?.categories ?? {}) as Record<string, string>).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <button className="btn" type="submit">Protect</button>
        </form>
        {n === 0 ? <p className="text-slate-500">Nothing is protected in this case yet, so no redacted copy can be produced.</p> : (
          <ul className="divide-y divide-edge border border-edge rounded" aria-label="Protected details">
            {list.data.items.map((p: any) => (
              <li key={p.id} className="flex items-center gap-2 px-2 py-1.5">
                <span className="font-medium text-slate-100">{p.text}</span><Badge value={p.category} label={list.data.categories[p.category]} />
                <span className="text-[12px] text-slate-500 ml-auto">{p.created_by}, {fmtTime(p.created_at)}</span>
                <button className="btn" onClick={() => remove(p.id)} aria-label={`Stop protecting ${p.text}`}>Remove</button>
              </li>))}
          </ul>)}
        {n > 0 && t && (
          <div className="space-y-2">
            <p><b>What a redacted copy would do:</b> {t.with_matches} of {t.items} item(s) contain a protected detail in the text read from them; {t.released_as_text_only} would be
              released as text only; <b>{t.withheld_unless_included} would be withheld</b> because software cannot check a photograph, recording or scan by reading it.</p>
            <details><summary className="cursor-pointer text-slate-400">Item by item</summary>
              <table className="w-full text-[12px] mt-1"><thead><tr className="text-left text-slate-500"><th className="py-1 pr-2">Item</th><th className="pr-2">File</th><th className="pr-2">Places found</th><th>In a redacted copy</th></tr></thead>
                <tbody>{pv.data.items.map((i: any) => (
                  <tr key={i.evidence_id} className="border-t border-edge"><td className="py-1 pr-2 whitespace-nowrap">{i.evidence_number}</td><td className="pr-2 break-all">{i.filename}</td>
                    <td className="pr-2">{i.places_in_stored_text}{i.filename_matches ? " + file name" : ""}</td><td>{PLAN[i.plan] ?? i.plan}</td></tr>))}</tbody></table>
            </details>
            <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={unchecked} onChange={(e) => setUnchecked(e.target.checked)} />
              <span>Include photographs, recordings and other unchecked files <b>unredacted</b>. Only tick this if a person has looked at every one of them.</span></label>
            <div className="flex gap-2 items-center">
              <button className="btn-primary" disabled={busy} onClick={get}>{busy ? "Preparing…" : "Download redacted copy"}</button>
              {done && <span role="status" className="text-[12px] text-slate-500">{done}</span>}
            </div>
            <p className="text-[12px] text-slate-500">Redaction finds the exact details entered above, however they are spaced or capitalised. It does not recognise a nickname, a description
              of a person, or anything inside a picture. A person must read the redacted copy before it is released.</p>
          </div>)}
      </div>
    </Panel>
  );
}
