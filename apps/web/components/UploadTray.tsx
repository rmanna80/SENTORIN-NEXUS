"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { uploading, useUploads } from "@/lib/uploads";

/** Header indicator for uploads in progress. Visible on every screen. */
export default function UploadTray() {
  const { jobs: own, remote, dismiss } = useUploads();
  const elsewhere = Object.values(remote).flat();
  const jobs = [...elsewhere.map((j) => ({ ...j, id: -j.id - j.startedAt, away: true })), ...own.map((j) => ({ ...j, away: false }))];
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const busy = uploading(jobs), ownBusy = uploading(own);
  const sent = jobs.reduce((n, j) => n + j.sent, 0);
  const seen = useRef(0);

  useEffect(() => {                      // refresh evidence lists as files arrive, whichever screen is showing
    if (sent !== seen.current) { seen.current = sent; qc.invalidateQueries({ queryKey: ["evidence-list"] }); qc.invalidateQueries({ queryKey: ["metrics"] }); }
  }, [sent, qc]);
  useEffect(() => {                      // closing or reloading the tab would stop the upload: let the browser ask first
    if (!ownBusy) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [ownBusy]);

  if (!jobs.length) return null;
  const active = jobs.filter((j) => j.state === "uploading");
  const total = active.reduce((n, j) => n + j.total, 0), done = active.reduce((n, j) => n + j.sent, 0);
  const trouble = jobs.some((j) => j.state === "stopped" || j.rejected > 0);
  const text = busy ? `Uploading ${done} of ${total}` : trouble ? "Upload needs attention" : "Upload finished";
  return (
    <div className="relative">
      <button className={`btn !py-1 flex items-center gap-2 ${trouble && !busy ? "!border-amber-400" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open} data-testid="upload-tray">
        <span role="status" aria-live="polite">{text}</span>
        {busy && <span className="w-20 h-1.5 rounded bg-ink-700 overflow-hidden" aria-hidden><span className="block h-full bg-sky-500 transition-all" style={{ width: `${total ? (100 * done) / total : 0}%` }} /></span>}
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-2 w-[26rem] max-h-[70vh] overflow-y-auto rounded-lg border border-line bg-ink-900 shadow-lg z-40 text-[13px]" role="dialog" aria-label="Uploads">
          <div className="px-3 py-2 border-b border-line text-slate-500 text-[12px]">Uploads carry on while you use other screens. Closing or reloading the browser tab they were started in stops them.</div>
          {jobs.slice().reverse().map((j) => (
            <div key={j.id} className="px-3 py-2 border-b border-line/60">
              <div className="flex items-center gap-2">
                <Link className="link font-medium" href={`/cases/${j.caseId}/evidence`} onClick={() => setOpen(false)}>{j.label}</Link>
                <span className="text-slate-500">{j.state === "uploading" ? `${j.sent} of ${j.total} sent` : j.state === "finished" ? "finished" : "stopped"}</span>
                {j.away ? <span className="ml-auto text-[12px] text-slate-500">from another browser tab</span>
                  : j.state !== "uploading" && <button className="ml-auto link text-[12px]" onClick={() => dismiss(j.id)}>Clear</button>}
              </div>
              <div className="text-slate-300">{j.accepted} accepted, {j.rejected} rejected or quarantined{j.state !== "uploading" && j.sent < j.total ? `, ${j.total - j.sent} not sent` : ""}.</div>
              {j.error && <div className="text-red-300">{j.error}</div>}
              {j.problems.slice(0, 20).map((p, i) => <div key={i} className="text-red-300">{p.name}: {p.reason}</div>)}
            </div>))}
        </div>)}
    </div>
  );
}
