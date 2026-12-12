"use client";
import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime, titleize } from "@/lib/format";
import { can, useAuth } from "@/lib/store";
import { Badge, Cite, ClassBadge, Empty, ErrorNote, Loading } from "./ui";

export function FindingCard({ f, compact, onChanged }: { f: any; compact?: boolean; onChanged?: () => void }) {
  const user = useAuth((s) => s.user);
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function review(status: string) {
    setBusy(true);
    setError(null);
    try { await api(`/findings/${f.id}/review`, { body: { status, notes } }); setNotes(""); onChanged?.(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <article className={`border-b border-line/70 ${compact ? "px-3 py-2.5" : "px-4 py-3"} ${open ? "bg-ink-800/40" : ""}`} aria-label={`Finding ${f.number}`}>
      <div className="flex items-start gap-3">
        <button className="mono text-sky-300 shrink-0 mt-0.5" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Finding ${f.number}: ${open ? "hide" : "show"} details`}>#{f.number}</button>
        <div className="min-w-0 flex-1">
          <button className="text-left font-medium text-slate-100 hover:underline" onClick={() => setOpen(!open)}>{f.title}</button>
          <div className="flex flex-wrap gap-1 mt-1.5">
            <Badge value={f.review_status} /><ClassBadge value={f.classification} /><Badge value={f.category} t="slate" />
            {f.affected_by_evidence?.length > 0 && <Badge value="affected" label={`May be affected by ${f.affected_by_evidence.length} new item(s)`} t="amber" />}
            {f.revision > 1 && <span className="tech"><Badge value="rev" label={`rev ${f.revision}`} t="slate" /></span>}
          </div>
        </div>
        {!compact && <button className="btn shrink-0" onClick={() => setOpen(!open)} tabIndex={-1} aria-hidden>{open ? "Close" : ["new", "under_review"].includes(f.review_status) ? "Review" : "Open"}</button>}
      </div>
      {open && (
        <div className="mt-3 space-y-3 pl-9 max-w-4xl">
          <p className="text-slate-300">{f.description}</p>
          <div>
            <div className="label">Evidence</div>
            <div className="flex flex-wrap gap-1">{f.citations.map((c: any) => <Cite key={c.id} c={c} />)}</div>
            {f.citations.filter((c: any) => c.quote).map((c: any) => <blockquote key={c.id} className="mt-1 border-l-2 border-line pl-2 text-slate-400"><span className="mono text-sky-300/80">{c.evidence_number}</span> “{c.quote}”</blockquote>)}
          </div>
          {f.alternative_explanations?.length > 0 && <div><div className="label">Other explanations that fit</div><ul className="list-disc pl-5 text-slate-400">{f.alternative_explanations.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul></div>}
          {f.uncertainty && <div><div className="label">Uncertainty</div><p className="text-slate-400">{f.uncertainty}</p></div>}
          {f.verification_procedure && <div><div className="label">How to verify</div><p className="text-slate-400">{f.verification_procedure}</p></div>}
          <div><Link className="link text-[13px]" href={`/cases/${f.case_id}/tasks?finding=${f.id}&title=${encodeURIComponent(`Follow up F-${f.number}`)}&detail=${encodeURIComponent(f.verification_procedure || "")}`}>Add a task for this finding</Link></div>
          <div className="tech text-[12px] text-slate-500">Method: {f.extraction_method}{f.model_version ? ` · ${f.model_version}` : ""} · citations checked: {f.verification_report?.citations_valid}/{f.verification_report?.citations_checked} · created {fmtTime(f.created_at)}</div>
          {f.reviewer_notes && <div className="rounded bg-ink-900 border border-line px-2 py-1.5"><span className="label inline">Reviewer notes </span>{f.reviewer_notes}</div>}
          {f.revision_history?.length > 0 && (
            <details className="text-[12px] text-slate-500"><summary className="cursor-pointer">Revision history ({f.revision_history.length})</summary>
              <ul className="mt-1 space-y-0.5">{f.revision_history.map((r: any, i: number) => <li key={i} className="mono">rev {r.revision} · {fmtTime(r.at)} · {r.reason} · changed: {Object.keys(r.changes).join(", ")}</li>)}</ul>
            </details>
          )}
          {can(user, "finding.review") && f.review_status !== "superseded" && (
            <div className="space-y-1.5">
              <textarea className="input" rows={2} placeholder="Reviewer notes (required to verify or reject)" value={notes} onChange={(e) => setNotes(e.target.value)} aria-label="Reviewer notes" />
              <div className="flex flex-wrap gap-1.5">
                <button className="btn" disabled={busy} onClick={() => review("under_review")}>Under review</button>
                <button className="btn-primary" disabled={busy || !notes.trim()} onClick={() => review("verified")}>Verify</button>
                <button className="btn" disabled={busy || !notes.trim()} onClick={() => review("partially_verified")}>Partially verified</button>
                <button className="btn" disabled={busy} onClick={() => review("inconclusive")}>Inconclusive</button>
                <button className="btn-danger" disabled={busy || !notes.trim()} onClick={() => review("rejected")}>Reject</button>
              </div>
              <ErrorNote error={error} />
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export default function FindingsList({ caseId, compact, category, status }: { caseId: string; compact?: boolean; category?: string; status?: string }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["findings", caseId, category, status],
    queryFn: () => api("/findings", { params: { case_id: caseId, category, review_status: status, include_superseded: status === "superseded" } }),
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <div className="p-3"><ErrorNote error={q.error} /></div>;
  if (!q.data.items.length) return <Empty>No findings{status ? ` with status “${titleize(status)}”` : ""}. Findings appear after case analysis has run and passed citation verification.</Empty>;
  return <div>{q.data.items.map((f: any) => <FindingCard key={f.id} f={f} compact={compact} onChanged={() => qc.invalidateQueries({ queryKey: ["findings", caseId] })} />)}</div>;
}
