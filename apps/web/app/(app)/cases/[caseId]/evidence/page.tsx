"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useUploads } from "@/lib/uploads";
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
  const input = useRef<HTMLInputElement>(null);
  const list = useQuery({
    queryKey: ["evidence-list", caseId, kind, status, q], queryFn: () => api("/evidence", { params: { case_id: caseId, kind, status, q, limit: 500 } }),
    refetchInterval: (r) => (r.state.data?.items.some((e: any) => ["uploaded", "validating", "processing", "analyzing"].includes(e.status)) ? 2000 : false),
  });

  const uploads = useUploads();
  const cs = useQuery({ queryKey: ["case", caseId], queryFn: () => api(`/cases/${caseId}`) });
  const caseLabel = cs.data?.case_number || "Case";
  const mine = uploads.jobs.filter((j) => j.caseId === caseId);
  const job = mine.at(-1);
  function upload(files: FileList | null) {
    if (!files?.length) return;
    // Handed to the upload manager, which keeps going when this screen is left. Copy the list first: the input is cleared below.
    uploads.start(caseId, caseLabel, Array.from(files), acq);
    if (input.current) input.current.value = "";
  }
  const [refError, setRefError] = useState<unknown>(null);
  async function argusReference() {
    setRefError(null);
    try {
      const ref = await api(`/cases/${caseId}/argus-reference`);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(ref, null, 1)], { type: "application/json" }));
      a.download = `nexus-case-reference-${String(ref.case_number).replace(/[^A-Za-z0-9._-]+/g, "_")}.json`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch (e) { setRefError(e); }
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
              <label htmlFor="files" className="btn-primary cursor-pointer">{job?.state === "uploading" ? "Add more files" : "Choose files"}</label>
              <p className="mt-2 text-slate-500">or drop files here. Images, PDF, DOCX, TXT, CSV, XLSX, JSON, video and audio. Originals are hashed (SHA-256), stored unmodified and never overwritten.</p>
            </div>
            {job && (
              <div className="text-slate-300" data-testid="upload-progress">
                <div role="status">{job.state === "uploading" ? `Uploading: ${job.sent} of ${job.total} sent. ` : ""}{job.accepted} accepted, {job.rejected} rejected or quarantined{job.state !== "uploading" && job.sent < job.total ? `, ${job.total - job.sent} not sent` : ""}.</div>
                {job.state === "uploading" && <>
                  <div className="mt-1 h-1.5 rounded bg-ink-700 overflow-hidden" aria-hidden><div className="h-full bg-sky-500 transition-all" style={{ width: `${(100 * job.sent) / job.total}%` }} /></div>
                  <p className="mt-1 text-[12px] text-slate-500">You can leave this screen; the upload carries on and shows at the top of every screen. Closing or reloading the browser tab stops it.</p></>}
                {job.error && <div className="text-red-300">{job.error}</div>}
                <ul className="mt-1">{job.problems.map((i, n) => <li key={n} className="text-red-300">{i.name}: {i.reason}</li>)}</ul>
              </div>
            )}
          </div>
        </Panel>
      )}
      {can(user, "evidence.upload") && cs.data?.status !== "archived" && (
        <Panel title="Interviews run with ARGUS">
          <div className="p-3 space-y-2 text-slate-300" data-testid="argus-panel">
            <p>ARGUS is the Sentorin session console for guided interviews. Before an interview for this case, download the case reference and load it in ARGUS setup. Afterwards ARGUS can send its <strong>interview record</strong> here (or you can upload the file): when the interview happened, what was asked and answered, the consent recorded and the interviewer&apos;s notes.</p>
            <p className="text-[12px] text-slate-500">The reference holds this case&apos;s number and ID and nothing else. A record made for another case is refused. NEXUS never accepts ARGUS pulse, face or voice measurements: they cannot show whether someone is truthful and do not belong in a case file.</p>
            <button className="btn" onClick={argusReference}>Download case reference for ARGUS</button>
            {refError ? <ErrorNote error={refError} /> : null}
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
