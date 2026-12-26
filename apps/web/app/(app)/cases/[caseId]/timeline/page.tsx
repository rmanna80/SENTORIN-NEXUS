"use client";
import { useParams } from "next/navigation";
import { Fragment, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { can, useAuth, useUi } from "@/lib/store";
import { Badge, ClassBadge, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

const KINDS: [string, string][] = [["reported_event", "Reported events"], ["message_sent", "E-mails sent"], ["interview_session", "Interview sessions (ARGUS)"], ["record_entry", "Record entries (payments, calls, messages)"], ["document_date", "Document dates"], ["capture_time", "Camera capture times"], ["file_time", "File/container times"], ["evidence_acquisition", "Acquisition and upload"]];

export default function TimelinePage() {
  const { caseId } = useParams<{ caseId: string }>();
  const user = useAuth((s) => s.user);
  const open = useUi((s) => s.openSource);
  const qc = useQueryClient();
  const [kinds, setKinds] = useState<string[]>(["reported_event", "message_sent", "interview_session", "capture_time", "file_time"]);
  const [tz, setTz] = useState("");
  const [error, setError] = useState<unknown>(null);
  const q = useQuery({ queryKey: ["timeline", caseId], queryFn: () => api("/timelines", { params: { case_id: caseId } }) });
  const [term, setTerm] = useState("");
  const [limit, setLimit] = useState(300);
  const all = useMemo(() => (q.data?.events || []).filter((e: any) => kinds.includes(e.kind) && (!term || `${e.title} ${e.evidence_number}`.toLowerCase().includes(term.toLowerCase()))), [q.data, kinds, term]);
  const counts = useMemo(() => { const c: Record<string, number> = {}; for (const e of q.data?.events || []) c[e.kind] = (c[e.kind] || 0) + 1; return c; }, [q.data]);
  const events = useMemo(() => all.slice(0, limit), [all, limit]);
  const placed = all.filter((e: any) => e.start_utc);
  const gapAfter: Record<string, any> = Object.fromEntries((q.data?.gaps || []).map((g: any) => [g.before_event_id, g]));
  const conflictIds = new Set((q.data?.conflicts || []).flatMap((c: any) => c.event_ids));
  async function rebuild() {
    setError(null);
    try { await api("/timelines", { body: { case_id: caseId, timezone: tz || undefined } }); qc.invalidateQueries({ queryKey: ["timeline", caseId] }); } catch (e) { setError(e); }
  }
  if (q.isLoading) return <Loading />;
  const span = placed.length > 1 ? [new Date(placed[0].start_utc).getTime(), new Date(placed[placed.length - 1].start_utc).getTime()] : null;
  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Case Timeline</h1>
        {can(user, "analysis.run") && <div className="flex items-center gap-2"><input className="input w-52" placeholder={`Time zone (${q.data?.params?.timezone_assumed || "UTC"})`} value={tz} onChange={(e) => setTz(e.target.value)} aria-label="IANA time zone for unzoned times" /><button className="btn" onClick={rebuild}>Rebuild timeline</button></div>}
      </div>
      <ErrorNote error={error} />
      {!q.data?.built ? <Empty>The timeline has not been built yet. Run case analysis or rebuild the timeline.</Empty> : (
        <>
          <p className="text-[12px] text-slate-500">{q.data.note} Times without a stated zone are interpreted in <span className="mono">{q.data.params.timezone_assumed}</span>; all values below are UTC and each event keeps its original text.</p>
          <div className="flex flex-wrap gap-3">{KINDS.map(([k, label]) => <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={kinds.includes(k)} onChange={(e) => setKinds(e.target.checked ? [...kinds, k] : kinds.filter((x) => x !== k))} />{label}{counts[k] ? <span className="text-slate-500 mono text-[12px]">{counts[k]}</span> : null}</label>)}</div>
          {span && span[1] > span[0] && (
            <Panel title="Distribution over time">
              <div className="relative h-10 mx-3 my-3 border-b border-line" role="img" aria-label="Event positions between the first and last placed event">
                {(q.data.gaps || []).map((g: any, i: number) => <div key={i} title={`No documented event for ${g.minutes} minutes`} className="absolute top-0 h-full bg-amber-500/15 border-x border-amber-600/40" style={{ left: `${((new Date(g.from_utc).getTime() - span[0]) / (span[1] - span[0])) * 100}%`, width: `${((new Date(g.to_utc).getTime() - new Date(g.from_utc).getTime()) / (span[1] - span[0])) * 100}%` }} />)}
                {placed.filter((e: any) => e.end_utc).map((e: any) => <div key={`iv-${e.id}`} title={`Between ${fmtTime(e.start_utc)} and ${fmtTime(e.end_utc)} (source gives the ${e.precision} only): ${e.title}`} className="absolute bottom-0 h-1.5 bg-sky-400/25 border-x border-sky-500/50" style={{ left: `${Math.max(0, ((new Date(e.start_utc).getTime() - span[0]) / (span[1] - span[0])) * 100)}%`, width: `${Math.max(0.3, Math.min(100, ((new Date(e.end_utc).getTime() - new Date(e.start_utc).getTime()) / (span[1] - span[0])) * 100))}%` }} />)}
                {placed.map((e: any) => <div key={e.id} title={`${fmtTime(e.start_utc)} ${e.title}`} className={`absolute bottom-0 w-px ${conflictIds.has(e.id) ? "bg-amber-400 h-full" : e.kind === "reported_event" ? "bg-sky-400 h-3/4" : "bg-slate-500 h-1/2"}`} style={{ left: `${((new Date(e.start_utc).getTime() - span[0]) / (span[1] - span[0])) * 100}%` }} />)}
              </div>
              <div className="flex justify-between px-3 pb-2 mono text-[11.5px] text-slate-500"><span>{fmtTime(placed[0].start_utc)}</span><span>amber band = interval with no documented event · blue bar = uncertain period (day or hour known, not the time)</span><span>{fmtTime(placed[placed.length - 1].start_utc)}</span></div>
            </Panel>)}
          {q.data.conflicts.length > 0 && <Panel title={`Contradictory time records (${q.data.conflicts.length})`}>{q.data.conflicts.map((c: any, i: number) => (
            <div key={i} className="px-3 py-2 border-b border-line/60"><Badge value="contradicted_claim" label={c.type.replace(/_/g, " ")} /> <span className="text-slate-200">{c.description}</span>
              <div className="text-[12px] text-slate-500">Possible benign explanations: {(c.benign_explanations || []).join("; ")}</div></div>))}</Panel>}
          <Panel title={`Events (${all.length})`} actions={<input className="input w-56" placeholder="Filter events" aria-label="Filter events" value={term} onChange={(e) => setTerm(e.target.value)} />}>
            {!events.length ? <Empty>No events of the selected kinds.</Empty> : (
              <table className="w-full"><thead><tr><th className="th">UTC</th><th className="th">Precision</th><th className="th">Classification</th><th className="th">Source</th><th className="th">Original value</th><th className="th">Text / uncertainty</th></tr></thead>
                <tbody>{events.map((e: any) => (
                  <Fragment key={e.id}>
                    <tr className={`hover:bg-ink-800 cursor-pointer ${conflictIds.has(e.id) ? "bg-amber-950/20" : ""}`} onClick={() => open({ evidence_id: e.evidence_id, evidence_number: e.evidence_number, filename: e.filename, passage_id: e.locator?.passage_id, locator: e.locator, quote: e.locator?.passage_id ? e.title : undefined })}>
                      <td className="td mono whitespace-nowrap">{!e.start_utc ? "unplaced" : e.end_utc ? <span title="The source gives no exact time: the event lies somewhere in this interval">{fmtTime(e.start_utc)}<span className="text-slate-500"> → {fmtTime(e.end_utc)}</span></span> : fmtTime(e.start_utc)}</td><td className="td">{e.precision}</td><td className="td"><ClassBadge value={e.classification} /><div className="text-[12px] text-slate-500">{e.kind.replace(/_/g, " ")}</div></td>
                      <td className="td mono text-sky-300 whitespace-nowrap">{e.evidence_number}</td><td className="td mono">{e.original_value}</td>
                      <td className="td"><div className="text-slate-200">{e.title}</div>{e.uncertainty && <div className="text-[12px] text-amber-300">{e.uncertainty}</div>}</td>
                    </tr>
                    {gapAfter[e.id] && <tr><td colSpan={6} className="td bg-amber-950/20 text-amber-200/90 text-center">Unaccounted interval: {gapAfter[e.id].minutes} minutes with no documented event. Nothing is inferred to fill it.</td></tr>}
                  </Fragment>))}</tbody></table>)}
            {all.length > events.length && <div className="p-3 text-center"><button className="btn" onClick={() => setLimit(limit + 500)}>Show more ({all.length - events.length} not shown)</button></div>}
          </Panel>
          {q.data.unplaced.length > 0 && <Panel title={`Time expressions not placed on the timeline (${q.data.unplaced.length})`}>
            <table className="w-full"><tbody>{q.data.unplaced.slice(0, 200).map((u: any, i: number) => (
              <tr key={i} className="hover:bg-ink-800 cursor-pointer" onClick={() => open({ evidence_id: u.evidence_id, evidence_number: u.evidence_number, passage_id: u.passage_id, locator: { page: u.page } })}>
                <td className="td mono text-sky-300">{u.evidence_number}</td><td className="td mono">{u.expression}</td><td className="td text-slate-500">{u.reason}</td><td className="td text-slate-300">{u.text}</td></tr>))}</tbody></table></Panel>}
        </>)}
    </div>
  );
}
