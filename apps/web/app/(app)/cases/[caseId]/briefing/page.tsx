"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useUi } from "@/lib/store";
import { Badge, Empty, ErrorNote, Loading, Panel, Stat } from "@/components/ui";

const label = (s: string) => s.replace(/_/g, " ");

function FindingRows({ items, empty }: { items: any[]; empty: string }) {
  if (!items.length) return <Empty>{empty}</Empty>;
  return <ul>{items.map((f) => (
    <li key={f.id} className="px-3 py-2 border-b border-line/60 text-[13px]">
      <span className="mono text-slate-500">F-{f.number}</span> <span className="text-slate-200">{f.title}</span>{" "}
      <Badge value={f.review_status} label={label(f.review_status)} t="slate" /> <span className="mono text-[12px] text-slate-500">{f.evidence.join(" ")}</span>
      {f.reviewer_notes && <div className="text-slate-400 text-[12px]">Reviewer: {f.reviewer_notes}</div>}
    </li>))}</ul>;
}

export default function BriefingPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const open = useUi((s) => s.openSource);
  const q = useQuery({ queryKey: ["briefing", caseId], queryFn: () => api("/briefing", { params: { case_id: caseId } }) });
  if (q.isLoading) return <Loading />;
  const b = q.data;
  if (!b) return <div className="p-6"><ErrorNote error={q.error} /></div>;
  const base = `/cases/${caseId}`;
  return (
    <div className="p-6 space-y-4 max-w-6xl">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Case Briefing</h1>
      <p className="text-[12px] text-slate-500 max-w-3xl">For someone joining this case. Everything below is taken from what is recorded; none of it is written by a language model.</p>
      <Panel title={`${b.case.case_number} · ${b.case.title}`}>
        <div className="p-3 space-y-2 text-[13px] text-slate-300">
          {b.case.description && <p>{b.case.description}</p>}
          {b.case.context && <p className="text-slate-400">{b.case.context}</p>}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 pt-1">
            <Stat label="Evidence items" value={b.counts.evidence} sub={b.counts.evidence_added_from ? `added ${b.counts.evidence_added_from} to ${b.counts.evidence_added_to}` : undefined} />
            <Stat label="Findings" value={b.counts.findings} />
            <Stat label="Awaiting review" value={b.counts.awaiting_review} t={b.counts.awaiting_review ? "amber" : undefined} />
            <Stat label="Decided by a reviewer" value={b.counts.decided} />
          </div>
        </div>
      </Panel>
      <Panel title="1. Read these first">
        <p className="px-3 pt-2 text-[12px] text-slate-500">{b.read_first_note}</p>
        {!b.read_first.length ? <Empty>No finding cites any evidence yet. Run the analysis from the Case Overview.</Empty> : (
          <ol data-testid="read-first">{b.read_first.map((e: any, i: number) => (
            <li key={e.evidence_id} className="px-3 py-2 border-b border-line/60 text-[13px] flex gap-3">
              <span className="text-slate-500 w-5 text-right">{i + 1}</span>
              <button className="link mono" onClick={() => open({ evidence_id: e.evidence_id, evidence_number: e.evidence_number } as any)}>{e.evidence_number}</button>
              <span className="text-slate-200">{e.filename}</span><span className="text-slate-500">{e.reason}</span>
            </li>))}</ol>)}
      </Panel>
      <div className="grid lg:grid-cols-2 gap-4">
        <Panel title={`2. Conflicts nobody has resolved (${b.open_conflicts.length})`} actions={<Link className="link text-[13px]" href={`${base}/findings`}>Findings</Link>}>
          <FindingRows items={b.open_conflicts} empty="No unreviewed conflicts between statements or times." /></Panel>
        <Panel title={`3. Referred to but not held (${b.missing.length})`}><FindingRows items={b.missing} empty="Nothing referred to in the evidence is recorded as missing." /></Panel>
        <Panel title={`4. What reviewers have decided (${b.decided.length})`}><FindingRows items={b.decided} empty="No finding has been reviewed yet." /></Panel>
        <Panel title={`5. Theories on record (${b.theories.length})`} actions={<Link className="link text-[13px]" href={`${base}/hypotheses`}>Hypothesis Review</Link>}>
          {!b.theories.length ? <Empty>No theory has been recorded.</Empty> : <ul>{b.theories.map((t: any) => (
            <li key={t.id} className="px-3 py-2 border-b border-line/60 text-[13px] text-slate-200">{t.statement}
              <div className="text-[12px] text-slate-500">{Object.entries(t.claims || {}).map(([k, v]) => `${v} claim(s) ${label(k)}`).join(" · ") || "not yet analysed"}</div></li>))}</ul>}
        </Panel>
        <Panel title={`6. Open leads and tasks (${b.open_actions.length})`} actions={<Link className="link text-[13px]" href={`${base}/tasks`}>Leads &amp; Tasks</Link>}>
          {!b.open_actions.length ? <Empty>No open leads or tasks.</Empty> : <ul>{b.open_actions.map((a: any) => (
            <li key={a.id} className="px-3 py-2 border-b border-line/60 text-[13px]"><span className="mono text-slate-500">T-{a.number}</span> <span className="text-slate-200">{a.title}</span>
              <span className="text-[12px] text-slate-500"> {a.assigned_to || "unassigned"}{a.due_date ? ` · due ${a.due_date}` : ""}</span></li>))}</ul>}
        </Panel>
        <Panel title={`7. Open questions (${b.open_questions.length})`}>
          {!b.open_questions.length ? <Empty>No open questions recorded on the Case Overview.</Empty> : <ul>{b.open_questions.map((n: any) => (
            <li key={n.id} className="px-3 py-2 border-b border-line/60 text-[13px] text-slate-200">{n.text}<span className="text-[12px] text-slate-500"> · {n.author}</span></li>))}</ul>}
        </Panel>
      </div>
      <Panel title={`8. Evidence nothing cites yet (${b.not_yet_cited.count})`}>
        <p className="px-3 pt-2 text-[12px] text-slate-500">{b.not_yet_cited.note}</p>
        <div className="p-3 flex flex-wrap gap-1.5">{b.not_yet_cited.items.map((e: any) => (
          <button key={e.evidence_id} className="btn !py-0.5" onClick={() => open({ evidence_id: e.evidence_id, evidence_number: e.evidence_number } as any)}>
            <span className="mono">{e.evidence_number}</span> <span className="opacity-70">{e.filename}</span></button>))}</div>
      </Panel>
      <Panel title="9. Most recent changes" actions={<Link className="link text-[13px]" href={`${base}/model`}>Full history</Link>}>
        <ul>{b.recent_changes.map((c: any, i: number) => (
          <li key={i} className="px-3 py-1.5 border-b border-line/60 text-[13px]"><span className="mono text-[12px] text-slate-500">{String(c.at).slice(0, 16).replace("T", " ")}</span>{" "}
            <span className="text-slate-300">{label(c.type)}</span> <span className="text-slate-500">{c.by}{c.summary ? ` · ${c.summary}` : ""}</span></li>))}</ul>
      </Panel>
    </div>
  );
}
