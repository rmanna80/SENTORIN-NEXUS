"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtBytes, fmtTime } from "@/lib/format";
import { Badge, Empty, ErrorNote, Loading, Panel, Stat } from "@/components/ui";

export default function CommandCenter() {
  const q = useQuery({ queryKey: ["command-center"], queryFn: () => api("/command-center"), refetchInterval: 5000 });
  if (q.isLoading) return <Loading what="Loading command center" />;
  if (q.error) return <div className="p-4"><ErrorNote error={q.error} /></div>;
  const d = q.data;
  const cov = d.evidence.coverage;
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-end justify-between">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Command Center</h1>
        <span className="text-[12px] text-slate-500">All figures are live counts over records you are authorized to see.</span>
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">
        <Stat label="Active cases" value={d.active_case_count} />
        <Stat label="Evidence items" value={d.evidence.total} sub={Object.entries(d.evidence.by_status).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(" · ") || "none"} />
        <Stat label="Evidence coverage" value={cov.total ? `${Math.round((cov.analyzed / cov.total) * 100)}%` : "–"} sub={`${cov.analyzed} of ${cov.total} analysed`} />
        <Stat label="Processing queue" value={d.queue_depth} t={d.queue_depth ? undefined : "green"} sub="queued or running jobs" />
        <Stat label="Pending reviews" value={d.pending_reviews} t={d.pending_reviews ? "amber" : "green"} sub="findings awaiting an investigator" />
        <Stat label="Storage free" value={fmtBytes(d.system.storage_free_bytes)} sub={`of ${fmtBytes(d.system.storage_total_bytes)}`} />
      </div>
      <div className="grid lg:grid-cols-3 gap-3">
        <Panel title="Active cases" actions={<Link className="btn" href="/cases">All cases</Link>}>
          {d.active_cases.length ? d.active_cases.map((c: any) => (
            <Link key={c.id} href={`/cases/${c.id}`} className="flex items-center justify-between gap-2 px-3 py-2 border-b border-line/60 hover:bg-ink-800">
              <span className="min-w-0"><span className="mono text-sky-300">{c.case_number}</span> <span className="text-slate-200">{c.title}</span>{c.is_synthetic && <span className="ml-1"><Badge value="x" label="FICTIONAL" t="amber" /></span>}</span>
              <Badge value={c.status} t="slate" />
            </Link>)) : <Empty>You are not a member of any active case.</Empty>}
        </Panel>
        <Panel title="New findings">
          {d.new_findings.length ? d.new_findings.map((f: any) => (
            <Link key={f.id} href={`/cases/${f.case_id}/findings?open=${f.id}`} className="block px-3 py-2 border-b border-line/60 hover:bg-ink-800">
              <span className="mono text-sky-300">{f.case_number} #{f.number}</span> <span className="text-slate-300">{f.title}</span></Link>)) : <Empty>No unreviewed findings.</Empty>}
        </Panel>
        <Panel title="Recent contradictions">
          {d.recent_contradictions.length ? d.recent_contradictions.map((c: any) => (
            <Link key={c.id} href={`/cases/${c.case_id}/documents`} className="block px-3 py-2 border-b border-line/60 hover:bg-ink-800">
              <span className="mono text-sky-300">{c.case_number}</span> <Badge value="contradicted_claim" label={c.kind.replace("_", " ")} /> <span className="text-slate-300">{c.summary}</span></Link>)) : <Empty>None recorded.</Empty>}
        </Panel>
        <Panel title="Recently uploaded evidence">
          {d.recent_evidence.length ? d.recent_evidence.map((e: any) => (
            <Link key={e.id} href={`/cases/${e.case_id}/evidence/${e.id}`} className="flex items-center justify-between gap-2 px-3 py-2 border-b border-line/60 hover:bg-ink-800">
              <span className="min-w-0 truncate"><span className="mono text-sky-300">{e.case_number}/{e.evidence_number}</span> {e.filename}</span><Badge value={e.status} /></Link>)) : <Empty>No evidence uploaded yet.</Empty>}
        </Panel>
        <Panel title="Processing queue">
          {d.processing_queue.length ? d.processing_queue.map((j: any) => (
            <div key={j.id} className="flex items-center justify-between px-3 py-2 border-b border-line/60">
              <span><span className="mono text-sky-300">{j.case_number}</span> {j.type.replace(/_/g, " ")}{j.step ? `: ${j.step}` : ""}</span><Badge value={j.status} /></div>)) : <Empty>Queue is empty.</Empty>}
        </Panel>
        <Panel title="Local AI status">
          {d.local_ai.map((m: any) => (
            <div key={m.task} className="flex items-center justify-between px-3 py-1.5 border-b border-line/60">
              <span className="text-slate-400">{m.task.replace(/_/g, " ")}</span>
              <span className="flex items-center gap-2"><span className="mono text-slate-300">{m.name}</span><Badge value={m.available ? "ok" : "off"} label={m.available ? "available" : "not available"} t={m.available ? "green" : "slate"} /></span>
            </div>))}
          <div className="px-3 py-2 text-[12px] text-slate-500">No external AI service is used. Database: {d.system.database ? "connected" : "unreachable"}.</div>
        </Panel>
      </div>
      <Panel title="Authorized investigator activity (last 7 days)">
        {d.activity.length ? <table className="w-full"><tbody>{d.activity.map((a: any, i: number) => (
          <tr key={i}><td className="td mono text-slate-500 w-48">{fmtTime(a.at)}</td><td className="td">{a.actor}</td><td className="td mono">{a.action}</td><td className="td mono text-sky-300">{a.case_number}</td></tr>))}</tbody></table> : <Empty>No activity recorded.</Empty>}
      </Panel>
    </div>
  );
}
