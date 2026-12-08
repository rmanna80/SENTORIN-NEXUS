"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { can, useAuth } from "@/lib/store";
import { Badge, Cite, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

function Passage({ c, differing }: { c: any; differing?: any[] }) {
  return (
    <div className="border-l-2 border-line pl-2 my-1">
      <Cite c={{ evidence_id: c.evidence_id, evidence_number: c.evidence_number, passage_id: c.passage_id, quote: c.quote, locator: { page: c.page, ...c.locator }, source_kind: c.source_kind }} />
      <span className="text-slate-300"> “{c.quote}”</span>
      {differing?.map((d, i) => <span key={i} className="ml-1 mono rounded border border-amber-800 bg-amber-950/30 px-1 text-amber-200">{d.slot}: theory “{String(d.a)}” vs record “{String(d.b)}”</span>)}
    </div>
  );
}

export default function Hypotheses() {
  const { caseId } = useParams<{ caseId: string }>();
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const q = useQuery({ queryKey: ["hypotheses", caseId], queryFn: () => api("/hypotheses", { params: { case_id: caseId } }) });
  const run = async (fn: () => Promise<unknown>) => { setBusy(true); setError(null); try { await fn(); qc.invalidateQueries({ queryKey: ["hypotheses", caseId] }); } catch (e) { setError(e); } finally { setBusy(false); } };
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Hypothesis Review</h1>
      <p className="text-[12px] text-slate-500 max-w-3xl">Record a theory about the documented events. Each claim is checked against the case evidence, then challenged by the Skeptic Analyst. Theories are about events and evidence: the system does not assess anyone’s guilt, character or truthfulness and gives no overall score.</p>
      {can(user, "hypothesis.write") && (
        <Panel title="Add an investigative theory">
          <form className="p-3 space-y-2" onSubmit={(e) => { e.preventDefault(); run(() => api("/hypotheses", { body: { case_id: caseId, statement: text } }).then(() => setText(""))); }}>
            <textarea className="input" rows={3} maxLength={5000} placeholder="State the theory in plain sentences, one claim per sentence." value={text} onChange={(e) => setText(e.target.value)} aria-label="Theory statement" />
            <button className="btn-primary" disabled={busy || text.trim().length < 5}>{busy ? "Reviewing against evidence…" : "Add and review"}</button>
          </form>
        </Panel>)}
      <ErrorNote error={error} />
      {(q.data?.items.length || 0) >= 1 && <Matrix caseId={caseId} version={q.dataUpdatedAt} />}
      {q.isLoading ? <Loading /> : !q.data?.items.length ? <Panel><Empty>No theories recorded for this case.</Empty></Panel> : q.data.items.map((h: any) => {
        const a = h.analysis || {};
        return (
          <Panel key={h.id} title={<span>Theory · {h.origin} · {fmtTime(h.created_at)}</span>} actions={<><Badge value={h.status} t="slate" />
            {can(user, "analysis.run") && <button className="btn" disabled={busy} onClick={() => run(() => api(`/hypotheses/${h.id}/analyze`, { method: "POST" }))}>Re-review</button>}
            {can(user, "hypothesis.write") && <button className="btn" onClick={() => run(() => api(`/hypotheses/${h.id}`, { method: "PATCH", body: { status: h.status === "open" ? "set_aside" : "open" } }))}>{h.status === "open" ? "Set aside" : "Reopen"}</button>}</>}>
            <div className="p-3 space-y-3">
              <p className="text-slate-100 text-sm">{h.statement}</p>
              {a.summary && <div className="flex flex-wrap gap-1.5">{Object.entries(a.summary).map(([k, v]) => <Badge key={k} value={k} label={`${v} ${k.replace(/_/g, " ")}`} />)}</div>}
              {a.claims?.map((c: any, i: number) => (
                <div key={i} className="rounded border border-line bg-ink-900 p-2">
                  <div className="flex items-start justify-between gap-2"><span className="text-slate-200">{c.claim}</span><Badge value={c.status} /></div>
                  <div className="text-[12px] text-slate-500">{c.note}</div>
                  {c.support.length > 0 && <><div className="label mt-1.5">Passages using the same terms</div>{c.support.map((s: any, j: number) => <Passage key={j} c={s} />)}</>}
                  {c.conflict.length > 0 && <><div className="label mt-1.5 !text-amber-400">Passages with different values</div>{c.conflict.map((s: any, j: number) => <Passage key={j} c={s} differing={s.differing} />)}</>}
                </div>))}
              {a.alternatives?.length > 0 && <div><div className="label">Evidence-supported alternatives</div><ul className="list-disc pl-5 text-slate-300">{a.alternatives.map((x: any, i: number) => <li key={i}>{x.text} <Cite c={{ evidence_id: x.evidence_id, passage_id: x.passage_id, quote: x.quote }} /></li>)}</ul></div>}
              {a.skeptic && <div className="rounded border border-amber-900/60 bg-amber-950/20 p-2">
                <div className="label !text-amber-400">Skeptic Analyst</div>
                {a.skeptic.challenges.length ? <ul className="space-y-1">{a.skeptic.challenges.map((c: any, i: number) => <li key={i}><Badge value="x" label={c.kind.replace(/_/g, " ")} t="amber" /> <span className="text-slate-200">{c.text}</span></li>)}</ul> : <div className="text-slate-400">No specific challenge was raised.</div>}
                <div className="text-[12px] text-slate-500 mt-1">{a.skeptic.note}</div></div>}
              {a.limitations?.map((l: string, i: number) => <p key={i} className="text-[12px] text-slate-500">{l}</p>)}
              {h.analysis_history?.length > 0 && <details className="text-[12px] text-slate-500"><summary className="cursor-pointer">Earlier reviews ({h.analysis_history.length})</summary>{h.analysis_history.map((x: any, i: number) => <div key={i} className="mono">{fmtTime(x.analyzed_at)} · {JSON.stringify(x.summary)} · {x.skeptic_points} skeptic point(s)</div>)}</details>}
            </div>
          </Panel>);
      })}
    </div>
  );
}

const REL: Record<string, [string, string]> = {
  supports: ["Supports", "bg-emerald-950/60 text-emerald-300 border-emerald-800"], contradicts: ["Contradicts", "bg-red-950/60 text-red-300 border-red-800"],
  mixed: ["Mixed", "bg-amber-950/50 text-amber-300 border-amber-800"], not_addressed: ["Not addressed", "text-slate-600 border-line"],
};

/** Competing explanations against the same evidence. Deliberately no totals and no ranking. */
function Matrix({ caseId, version }: { caseId: string; version: number }) {
  const m = useQuery({ queryKey: ["hypothesis-matrix", caseId, version], queryFn: () => api("/hypotheses/matrix", { params: { case_id: caseId } }) });
  if (m.isLoading || !m.data) return null;
  const d = m.data;
  return (
    <Panel title="Competing explanations — the same evidence against every theory">
      <div className="p-3 space-y-2" data-testid="hypothesis-matrix">
        {d.hypotheses.length < 2 && <div className="text-[13px] text-amber-300">Only one theory is recorded. Add at least one alternative explanation: evidence can only help choose between theories when there is more than one.</div>}
        {!d.rows.length ? <Empty>No evidence in the case relates to the recorded theories yet.</Empty> : (
          <div className="overflow-auto">
            <table className="w-full text-[13px]">
              <thead><tr><th className="th">Evidence</th>{d.hypotheses.map((h: any, i: number) => <th key={h.hypothesis_id} className="th !whitespace-normal min-w-40" title={h.statement}>Theory {i + 1}<div className="normal-case tracking-normal text-slate-400 font-normal line-clamp-2">{h.statement}</div></th>)}<th className="th">Helps choose?</th></tr></thead>
              <tbody>
                {d.rows.map((r: any) => (
                  <tr key={r.evidence_id}>
                    <td className="td"><span className="mono text-sky-300">{r.evidence_number}</span><div className="text-slate-500 text-[12px]">{r.filename}</div></td>
                    {d.hypotheses.map((h: any) => { const c = r.cells[h.hypothesis_id]; const q = (c.support?.[0] || c.conflict?.[0])?.quote; return (
                      <td key={h.hypothesis_id} className="td"><span className={`inline-block border rounded px-1.5 py-0.5 ${REL[c.relation][1]}`} title={q || ""}>{REL[c.relation][0]}</span></td>); })}
                    <td className="td">{r.distinguishes ? <span className="text-emerald-300">Yes — relates differently</span> : <span className="text-slate-500">No — same for every theory</span>}</td>
                  </tr>
                ))}
                <tr><td className="td text-slate-400">Claims nothing supports</td>{d.hypotheses.map((h: any) => <td key={h.hypothesis_id} className="td text-amber-200">{h.claims_nothing_supports.length ? h.claims_nothing_supports.map((c: string, i: number) => <div key={i}>• {c}</div>) : <span className="text-slate-600">none</span>}</td>)}<td className="td" /></tr>
              </tbody>
            </table>
          </div>
        )}
        {d.what_would_help.length > 0 && <div className="text-[13px] text-slate-300"><span className="label">Evidence that would help distinguish between these theories</span>Anything that confirms or rules out: {d.what_would_help.flatMap((w: any) => w.seek_evidence_for).map((c: string) => `“${c}”`).join(" · ")}</div>}
        <div className="text-[12px] text-slate-500">{d.reading_guide}</div>
      </div>
    </Panel>
  );
}
