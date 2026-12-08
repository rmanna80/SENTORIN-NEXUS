"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { Badge, Empty, ErrorNote, Loading, Panel, Stat } from "@/components/ui";

const OUTCOME: Record<string, [string, "red" | "amber"]> = {
  no_longer_supported: ["No longer supported", "red"], weakened: ["Weakened", "amber"], depends_on_distrusted_time: ["Depends on that time", "amber"],
};
const CHANGE: Record<string, string> = {
  evidence_added: "Evidence added", finding_introduced: "Finding introduced", finding_reviewed: "Finding reviewed", finding_revised: "Finding revised",
  finding_superseded: "Finding superseded", hypothesis_recorded: "Theory recorded", question_asked: "Question asked", note_added: "Note added",
};

export default function CaseModelPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const [asOf, setAsOf] = useState<string>("");            // ISO time; empty = now
  const model = useQuery({ queryKey: ["case-model", caseId, asOf], queryFn: () => api("/case-model", { params: { case_id: caseId, as_of: asOf || undefined } }) });
  const hist = useQuery({ queryKey: ["case-history", caseId], queryFn: () => api("/case-model/history", { params: { case_id: caseId } }) });
  const m = model.data;
  return (
    <div className="p-6 space-y-4">
      <div>
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Case Model &amp; Replay</h1>
        <p className="text-[13px] text-slate-500 max-w-3xl">
          One structured view of what the evidence currently establishes, what is assumed and what is uncertain. It is a model of the
          available evidence and its review state. It does not claim to know what happened.
        </p>
      </div>
      <Panel title="Case replay — what was known at a point in time"
        actions={<>{asOf && <Badge value="x" label={`AS OF ${fmtTime(asOf)}`} t="amber" />}<button className="btn" onClick={() => setAsOf("")} disabled={!asOf}>Return to now</button></>}>
        <div className="p-3 flex flex-wrap items-end gap-2">
          <label className="text-[12px] text-slate-500">Show the case as of
            <input type="datetime-local" className="input mt-1" aria-label="Replay date and time"
              value={asOf ? new Date(new Date(asOf).getTime() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : ""}
              onChange={(e) => setAsOf(e.target.value ? new Date(e.target.value).toISOString() : "")} />
          </label>
          <span className="text-[12px] text-slate-500 pb-2">or click any entry in the change history.</span>
        </div>
        <ErrorNote error={model.error} />
        {model.isLoading || !m ? <Loading what="Building the case model" /> : (
          <div className="px-3 pb-3 space-y-3" data-testid="case-model">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
              <Stat label="Evidence items" value={m.evidence.items} />
              <Stat label="Findings" value={m.findings.current} sub={`${m.findings.superseded} superseded`} />
              <Stat label="Awaiting review" value={m.unreviewed_findings.length} t={m.unreviewed_findings.length ? "amber" : undefined} />
              <Stat label="Verified" value={(m.findings.by_review_status.verified || 0) + (m.findings.by_review_status.partially_verified || 0)} t="green" />
              <Stat label="Open questions" value={m.open_questions.length} />
            </div>
            {m.replay_limits && <div className="text-[12px] text-amber-300/90 border border-amber-500/30 rounded px-2 py-1.5">{m.replay_limits}</div>}
            <div className="grid lg:grid-cols-2 gap-3">
              <div>
                <div className="label mb-1">Findings {asOf ? "as they stood then" : "now"}</div>
                {!m.findings.list.length ? <Empty>No findings existed yet.</Empty> : (
                  <div className="max-h-72 overflow-auto border border-line rounded">
                    {m.findings.list.map((f: any) => (
                      <div key={f.id} className="px-2 py-1.5 border-b border-line/60 text-[13px] flex gap-2 items-start">
                        <span className="mono text-sky-300 shrink-0">#{f.number}</span>
                        <span className="text-slate-200 grow">{f.title}</span>
                        <Badge value={f.review_status} />
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div className="space-y-2">
                <div className="label">Open questions {asOf ? "at that time" : ""}</div>
                {m.open_questions.length ? m.open_questions.map((q: any) => <div key={q.id} className="text-[13px] text-slate-300">• {q.text}</div>) : <div className="text-[13px] text-slate-500">None recorded.</div>}
                {!asOf && m.uncertainties && (
                  <>
                    <div className="label pt-2">Assumptions (claims nothing in the case supports)</div>
                    {m.assumptions.length ? m.assumptions.slice(0, 8).map((a: any, i: number) => <div key={i} className="text-[13px] text-amber-200">• {a.claim}</div>) : <div className="text-[13px] text-slate-500">None recorded. Add a theory under Hypothesis Review to surface its assumptions.</div>}
                    <div className="label pt-2">Uncertainties</div>
                    <div className="text-[13px] text-slate-300 space-y-0.5">
                      <div>{m.uncertainties.events_without_exact_time} of {m.events.total} timeline entries have no exact time · {m.events.not_placed} could not be placed</div>
                      <div>{m.uncertainties.timeline_conflicts} conflicting time records · {m.uncertainties.unaccounted_intervals} unaccounted intervals</div>
                      <div>{m.contradictions.length} conflicting statements · {m.source_groups.length} group(s) of dependent sources ({m.uncertainties.dependent_items.length} items)</div>
                      <div>{m.uncertainties.items_not_analysed.length} item(s) not analysed{m.uncertainties.items_not_analysed.length ? `: ${m.uncertainties.items_not_analysed.join(", ")}` : ""}</div>
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>
        )}
      </Panel>
      <WhatIf caseId={caseId} evidence={model.data?.evidence.list || []} />
      <Panel title="Change history — what changed, when, who, and why">
        {hist.isLoading ? <Loading /> : !hist.data?.items.length ? <Empty>No history yet.</Empty> : (
          <div className="max-h-96 overflow-auto" data-testid="case-history">
            {[...hist.data.items].reverse().map((r: any, i: number) => (
              <button key={i} className="w-full text-left px-3 py-1.5 border-b border-line/60 hover:bg-white/5 flex gap-3 items-baseline" onClick={() => setAsOf(r.at)} title="Show the case as of this moment">
                <span className="mono text-[12px] text-slate-500 shrink-0 w-40">{fmtTime(r.at)}</span>
                <span className="text-[12px] text-sky-300 shrink-0 w-36">{CHANGE[r.type] || r.type}</span>
                <span className="text-[13px] text-slate-200 grow">{r.summary}{r.why && <span className="text-slate-500"> — {r.why}</span>}</span>
                <span className="text-[12px] text-slate-500 shrink-0">{r.by}</span>
              </button>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

function WhatIf({ caseId, evidence }: { caseId: string; evidence: any[] }) {
  const [exclude, setExclude] = useState<string[]>([]);
  const [distrust, setDistrust] = useState<string[]>([]);
  const [res, setRes] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (list: string[], set: (v: string[]) => void, id: string) => set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  async function run() {
    setBusy(true); setError(null);
    try { setRes(await api("/case-model/what-if", { body: { case_id: caseId, exclude_evidence_ids: exclude, distrust_time_evidence_ids: distrust } })); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <Panel title="What if? — stress-test the findings" actions={<button className="btn-primary" onClick={run} disabled={busy || (!exclude.length && !distrust.length)}>Recalculate</button>}>
      <div className="p-3 grid lg:grid-cols-2 gap-3">
        <div>
          <p className="text-[12px] text-slate-500 mb-1">Tick an item to ask “what if this were not part of the case?” or “what if its times and dates are wrong?”. Nothing in the case is changed.</p>
          <div className="max-h-64 overflow-auto border border-line rounded">
            <table className="w-full text-[13px]"><thead><tr><th className="th">Item</th><th className="th w-20">Exclude</th><th className="th w-24">Time wrong</th></tr></thead>
              <tbody>{evidence.map((e: any) => (
                <tr key={e.id}><td className="td"><span className="mono text-sky-300">{e.evidence_number}</span> <span className="text-slate-300">{e.filename}</span></td>
                  <td className="td text-center"><input type="checkbox" aria-label={`Exclude ${e.evidence_number}`} checked={exclude.includes(e.id)} onChange={() => toggle(exclude, setExclude, e.id)} /></td>
                  <td className="td text-center"><input type="checkbox" aria-label={`Distrust times of ${e.evidence_number}`} checked={distrust.includes(e.id)} onChange={() => toggle(distrust, setDistrust, e.id)} /></td></tr>
              ))}</tbody></table>
          </div>
        </div>
        <div data-testid="what-if-result">
          <ErrorNote error={error} />
          {!res ? <Empty>Choose one or more items and recalculate.</Empty> : (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-1.5">
                <Badge value="x" label={`${res.summary.no_longer_supported} no longer supported`} t={res.summary.no_longer_supported ? "red" : "slate"} />
                <Badge value="x" label={`${res.summary.weakened} weakened`} t={res.summary.weakened ? "amber" : "slate"} />
                <Badge value="x" label={`${res.summary.depends_on_distrusted_time} depend on that time`} t={res.summary.depends_on_distrusted_time ? "amber" : "slate"} />
                <Badge value="x" label={`independent written sources ${res.independent_written_sources.before} → ${res.independent_written_sources.after}`} t="slate" />
              </div>
              {!res.findings_affected.length && <div className="text-[13px] text-slate-400">No current finding depends on the selected items.</div>}
              <div className="max-h-56 overflow-auto space-y-1">
                {res.findings_affected.map((f: any) => (
                  <div key={f.finding_id} className="text-[13px] border border-line rounded px-2 py-1">
                    <div className="flex gap-2 items-start"><span className="mono text-sky-300">#{f.number}</span><span className="text-slate-200 grow">{f.title}</span><Badge value="x" label={OUTCOME[f.outcome][0]} t={OUTCOME[f.outcome][1]} /></div>
                    <div className="text-slate-500">{f.why}</div>
                  </div>
                ))}
                {res.hypotheses_affected.map((h: any) => (
                  <div key={h.hypothesis_id} className="text-[13px] border border-line rounded px-2 py-1">
                    <div className="text-slate-200">Theory: {h.statement}</div>
                    {h.claims_changed.map((c: any, i: number) => <div key={i} className="text-slate-400">“{c.claim}”: {c.before.replace(/_/g, " ")} → <span className="text-amber-300">{c.after.replace(/_/g, " ")}</span></div>)}
                  </div>
                ))}
              </div>
              <div className="text-[12px] text-slate-500">{res.limits}</div>
            </div>
          )}
        </div>
      </div>
    </Panel>
  );
}
