"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtBytes, fmtTime } from "@/lib/format";
import { can, useAuth } from "@/lib/store";
import { Badge, Empty, ErrorNote, Field, Loading, Panel } from "@/components/ui";

export default function EvidenceVault() {
  const { caseId } = useParams<{ caseId: string }>();
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [acq, setAcq] = useState({ acquired_by: "", acquired_at: "", acquired_from: "", acquisition_method: "", description: "" });
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useQuery({
    queryKey: ["evidence-list", caseId, kind, status, q], queryFn: () => api("/evidence", { params: { case_id: caseId, kind, status, q, limit: 500 } }),
    refetchInterval: (r) => (r.state.data?.items.some((e: any) => ["uploaded", "validating", "processing", "analyzing"].includes(e.status)) ? 2000 : false),
  });

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true); setError(null); setResult(null);
    const form = new FormData();
    form.append("case_id", caseId);
    Object.entries(acq).forEach(([k, v]) => v && form.append(k, v));
    Array.from(files).forEach((f) => form.append("files", f));
    try { setResult(await api("/evidence/upload", { form })); qc.invalidateQueries({ queryKey: ["evidence-list", caseId] }); }
    catch (e) { setError(e); } finally { setBusy(false); if (input.current) input.current.value = ""; }
  }
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Evidence Vault</h1>
      {can(user, "evidence.upload") && (
        <Panel title="Upload evidence">
          <div className="p-3 space-y-3">
            <div className="grid md:grid-cols-4 gap-2">
              <Field label="Acquired by"><input className="input" value={acq.acquired_by} onChange={(e) => setAcq({ ...acq, acquired_by: e.target.value })} /></Field>
              <Field label="Acquired at"><input className="input" placeholder="2026-03-15 08:30" value={acq.acquired_at} onChange={(e) => setAcq({ ...acq, acquired_at: e.target.value })} /></Field>
              <Field label="Acquired from"><input className="input" value={acq.acquired_from} onChange={(e) => setAcq({ ...acq, acquired_from: e.target.value })} /></Field>
              <Field label="Method"><input className="input" value={acq.acquisition_method} onChange={(e) => setAcq({ ...acq, acquisition_method: e.target.value })} /></Field>
            </div>
            <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); upload(e.dataTransfer.files); }}
              className="border border-dashed border-line rounded p-5 text-center bg-ink-900">
              <input ref={input} id="files" type="file" multiple className="sr-only" onChange={(e) => upload(e.target.files)} />
              <label htmlFor="files" className="btn-primary cursor-pointer">{busy ? "Uploading and hashing…" : "Choose files"}</label>
              <p className="mt-2 text-slate-500">or drop files here. Images, PDF, DOCX, TXT, CSV, XLSX, JSON, video and audio. Originals are hashed (SHA-256), stored unmodified and never overwritten.</p>
            </div>
            <ErrorNote error={error} />
            {result && (
              <div className="text-slate-300" role="status">
                {result.accepted} accepted, {result.rejected} rejected or quarantined.
                <ul className="mt-1">{result.items.filter((i: any) => !i.accepted).map((i: any, n: number) => <li key={n} className="text-red-300">{i.original_filename}: {i.status} — {i.status_detail}</li>)}</ul>
              </div>
            )}
          </div>
        </Panel>
      )}
      <div className="flex gap-2">
        <input className="input max-w-xs" placeholder="Filter by name or evidence number" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter evidence" />
        <select className="input w-36" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind"><option value="">All kinds</option>{["image", "document", "data", "video", "audio"].map((k) => <option key={k}>{k}</option>)}</select>
        <select className="input w-44" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="">Any status</option>{["uploaded", "validating", "processing", "analyzing", "completed", "requires_review", "failed", "quarantined"].map((k) => <option key={k} value={k}>{k.replace("_", " ")}</option>)}</select>
      </div>
      <Panel title={`Evidence inventory${list.data ? ` (${list.data.total})` : ""}`}>
        {list.isLoading ? <Loading /> : list.error ? <div className="p-3"><ErrorNote error={list.error} /></div> : !list.data.items.length ? <Empty>No evidence matches.</Empty> : (
          <table className="w-full">
            <thead><tr><th className="th">Evidence</th><th className="th">File</th><th className="th">Kind</th><th className="th">Size</th><th className="th tech">Fingerprint (SHA-256)</th><th className="th">Status</th><th className="th">Uploaded</th></tr></thead>
            <tbody>{list.data.items.map((e: any) => (
              <tr key={e.id} className="hover:bg-ink-800">
                <td className="td mono"><Link className="text-sky-300 hover:underline" href={`/cases/${caseId}/evidence/${e.id}`}>{e.evidence_number}</Link></td>
                <td className="td text-slate-200">{e.original_filename}{e.status_detail && <div className="text-[12px] text-slate-500 max-w-md">{e.status_detail}</div>}</td>
                <td className="td">{e.kind} <span className="text-slate-600">{e.detected_type}</span></td>
                <td className="td tabular-nums whitespace-nowrap">{fmtBytes(e.size_bytes)}</td>
                <td className="td tech mono text-slate-500" title={e.sha256}>{e.sha256.slice(0, 16)}…</td>
                <td className="td"><Badge value={e.status} />{e.duplicate_of_id && <span className="ml-1"><Badge value="dup" label="exact duplicate" t="slate" /></span>}</td>
                <td className="td mono text-slate-500 whitespace-nowrap">{fmtTime(e.uploaded_at)}</td>
              </tr>))}</tbody>
          </table>)}
      </Panel>
    </div>
  );
}
