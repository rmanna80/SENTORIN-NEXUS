"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { can, useAuth } from "@/lib/store";
import { Badge, Empty, ErrorNote, Field, Loading, Panel, Stat } from "@/components/ui";

function Analysis({ caseId }: { caseId: string }) {
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const q = useQuery({
    queryKey: ["comprehensive", caseId], queryFn: () => api("/analysis/comprehensive", { params: { case_id: caseId } }),
    refetchInterval: (r) => (["running", "queued", "paused"].includes(r.state.data?.status) ? 1500 : false),
  });
  const p = q.data;
  const active = p && ["running", "queued", "paused"].includes(p.status);
  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); } catch (e) { setError(e); }
    qc.invalidateQueries({ queryKey: ["comprehensive", caseId] });
    qc.invalidateQueries({ queryKey: ["findings", caseId] });
  }
  const run = () => act(() => api("/analysis/comprehensive", { body: { case_id: caseId }, headers: { "Idempotency-Key": crypto.randomUUID() } }));
  const ctl = (a: string) => act(() => api(`/analysis/comprehensive/${p.job_id}/${a}`, { method: "POST" }));
  const fin = p?.result?.steps?.finalize;
  const steps = p?.result?.steps || {};
  return (
    <Panel title="Automated case analysis" actions={p?.status && p.status !== "never_run" ? <Badge value={p.status} /> : undefined}>
      <div id="analysis" className="p-6 space-y-4 scroll-mt-4">
        <p className="text-[13px] text-slate-500 max-w-3xl">One button examines everything in the case: it builds the timeline, compares statements and photographs, looks for missing items and record problems, and lists what it found for you to review. It can be repeated whenever evidence is added.</p>
        <div className="flex flex-wrap items-center gap-2">
          <button className="btn-primary !px-5 !py-2.5 !text-[14px]" disabled={!can(user, "analysis.run") || active} onClick={run}>Run comprehensive case analysis</button>
          {p?.status === "running" && <button className="btn" onClick={() => ctl("pause")}>Pause</button>}
          {p?.status === "paused" && <button className="btn" onClick={() => ctl("resume")}>Resume</button>}
          {active && <button className="btn-danger" onClick={() => ctl("cancel")}>Cancel</button>}
          {p?.finished_at && <span className="text-[12px] text-slate-500">Last run finished {fmtTime(p.finished_at)}</span>}
        </div>
        <ErrorNote error={error} />
        {p?.error && <div className="rounded border border-red-900 bg-red-950/40 px-3 py-2 text-red-200">{p.error}</div>}
        {p && p.status !== "never_run" && (
          <div>
            <div className="flex justify-between text-[12px] text-slate-500 mb-1">
              <span>{p.steps_completed} of {p.steps_total} analysis steps completed{p.evidence_jobs_outstanding ? ` · waiting for ${p.evidence_jobs_outstanding} evidence processing job(s)` : ""}</span>
              <span>progress is counted from finished jobs</span>
            </div>
            <div className="h-1.5 bg-ink-700 rounded overflow-hidden" role="progressbar" aria-label="Analysis progress" aria-valuemin={0} aria-valuemax={p.steps_total} aria-valuenow={p.steps_completed}>
              <div className={`h-full ${p.status === "failed" ? "bg-red-600" : p.status === "succeeded" ? "bg-emerald-600" : "bg-accent"}`} style={{ width: `${(p.steps_completed / Math.max(1, p.steps_total)) * 100}%` }} />
            </div>
            <ol className="mt-2 grid md:grid-cols-2 gap-x-4">
              {p.steps.map((s: any) => (
                <li key={s.step} className="flex items-center justify-between gap-2 py-0.5 border-b border-line/40">
                  <span className="text-slate-400 truncate" title={s.error || s.label}>{s.label}</span><Badge value={s.status} />
                </li>))}
            </ol>
          </div>
        )}
        {fin && (
          <>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
              <Stat label="Analysed" value={fin.coverage.analyzed.length} t="green" sub={`of ${fin.coverage.total} items`} />
              <Stat label="Failed" value={fin.coverage.failed.length} t={fin.coverage.failed.length ? "red" : undefined} />
              <Stat label="Excluded" value={fin.coverage.excluded.length} sub="quarantined or duplicate" />
              <Stat label="Contradictions" value={steps.contradictions?.conflicts ?? "–"} t={steps.contradictions?.conflicts ? "amber" : undefined} />
              <Stat label="Need review" value={fin.findings_requiring_review} t={fin.findings_requiring_review ? "amber" : "green"} />
            </div>
            <div className="grid md:grid-cols-2 gap-3">
              <div>
                <div className="label">Findings by category</div>
                {Object.entries(fin.findings_by_category).map(([k, v]) => <div key={k} className="flex justify-between border-b border-line/40 py-0.5"><span>{k.replace(/_/g, " ")}</span><span className="tabular-nums">{String(v)}</span></div>)}
                <div className="label mt-3">Timeline</div>
                <div className="text-slate-400">{steps.timeline?.events} events · {steps.timeline?.conflicts} conflicting time records · {steps.timeline?.unaccounted_intervals} unaccounted intervals · {steps.timeline?.unplaced_expressions} time expressions not placed · zone assumed: {steps.timeline?.timezone_assumed}</div>
                <div className="label mt-3">Verification</div>
                <div className="text-slate-400">{steps.findings?.created_or_kept} findings passed citation verification · {steps.findings?.rejected_by_verification} rejected as unsupported · {steps.findings?.superseded} superseded</div>
              </div>
              <div>
                <div className="label">Evidence not covered</div>
                {[...fin.coverage.failed, ...fin.coverage.excluded, ...fin.coverage.not_yet_processed].length === 0 ? <div className="text-slate-500">All items were analysed.</div> :
                  [...fin.coverage.failed, ...fin.coverage.excluded, ...fin.coverage.not_yet_processed].map((e: any) => (
                    <div key={e.evidence_id} className="border-b border-line/40 py-0.5"><span className="mono text-sky-300">{e.evidence_number}</span> {e.filename} <Badge value={e.status} /> <span className="text-slate-500">{e.detail}</span></div>))}
                <div className="label mt-3">Processing limitations</div>
                {fin.processing_limitations.length ? <ul className="list-disc pl-5 text-slate-400">{fin.processing_limitations.slice(0, 8).map((l: string, i: number) => <li key={i}>{l}</li>)}</ul> : <div className="text-slate-500">None recorded.</div>}
              </div>
            </div>
            <p className="text-[12px] text-slate-500">{fin.note}</p>
          </>
        )}
      </div>
    </Panel>
  );
}

export default function CaseOverview() {
  const { caseId } = useParams<{ caseId: string }>();
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const c = useQuery({ queryKey: ["case", caseId], queryFn: () => api(`/cases/${caseId}`) });
  const notes = useQuery({ queryKey: ["notes", caseId], queryFn: () => api(`/cases/${caseId}/notes`) });
  const users = useQuery({ queryKey: ["users"], queryFn: () => api("/users") });
  const [note, setNote] = useState("");
  const [kind, setKind] = useState("note");
  const [member, setMember] = useState({ user_id: "", access: "investigator" });
  const [edit, setEdit] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  if (c.isLoading) return <Loading />;
  if (c.error) return <div className="p-4"><ErrorNote error={c.error} /></div>;
  const d = c.data;
  const lead = d.my_access === "lead";
  async function run(fn: () => Promise<unknown>, keys: string[]) {
    setError(null);
    try { await fn(); keys.forEach((k) => qc.invalidateQueries({ queryKey: [k, caseId] })); } catch (e) { setError(e); }
  }
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="mono text-sky-300">{d.case_number}</div>
          <h1 className="text-[22px] leading-7 font-semibold text-slate-100">{d.title}</h1>
          <div className="flex gap-1.5 mt-1"><Badge value={d.status} t="slate" /><Badge value={d.category} t="slate" />{d.is_synthetic && <Badge value="x" label="FICTIONAL DEMONSTRATION CASE" t="amber" />}<Badge value="a" label={`your access: ${d.my_access}`} t="slate" /></div>
        </div>
        {can(user, "case.update") && <button className="btn" onClick={() => setEdit({ title: d.title, description: d.description, context: d.context, status: d.status, category: d.category })}>Edit case</button>}
      </div>
      <ErrorNote error={error} />
      {edit && (
        <Panel title="Edit case">
          <form className="p-3 space-y-2" onSubmit={(e) => { e.preventDefault(); run(() => api(`/cases/${caseId}`, { method: "PATCH", body: edit }).then(() => setEdit(null)), ["case"]); }}>
            <Field label="Title"><input className="input" value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} /></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Status"><select className="input" value={edit.status} onChange={(e) => setEdit({ ...edit, status: e.target.value })}>{["open", "active", "suspended", "closed", "archived"].map((s) => <option key={s}>{s}</option>)}</select></Field>
              <Field label="Category"><input className="input" value={edit.category} onChange={(e) => setEdit({ ...edit, category: e.target.value })} /></Field>
            </div>
            <Field label="Description"><textarea className="input" rows={2} value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })} /></Field>
            <Field label="Case context"><textarea className="input" rows={2} value={edit.context} onChange={(e) => setEdit({ ...edit, context: e.target.value })} /></Field>
            <div className="flex gap-2"><button className="btn-primary">Save</button><button type="button" className="btn" onClick={() => setEdit(null)}>Cancel</button></div>
          </form>
        </Panel>
      )}
      {(d.description || d.context) && <Panel title="Description and context"><div className="p-3 space-y-1"><p className="text-slate-300 whitespace-pre-wrap">{d.description}</p>{d.context && <p className="text-slate-400 whitespace-pre-wrap">{d.context}</p>}</div></Panel>}
      <NextSteps caseId={caseId} />
      <Analysis caseId={caseId} />
      <div className="grid lg:grid-cols-2 gap-3">
        <Panel title="Investigator notes and case questions">
          <form className="p-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(() => api(`/cases/${caseId}/notes`, { body: { text: note, kind } }).then(() => setNote("")), ["notes"]); }}>
            <select className="input w-28" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Entry type"><option value="note">Note</option><option value="question">Question</option></select>
            <input className="input" placeholder="Add a note or an open question" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note text" />
            <button className="btn-primary" disabled={!note.trim() || !can(user, "evidence.annotate")}>Add</button>
          </form>
          {notes.data?.items.length ? notes.data.items.map((n: any) => (
            <div key={n.id} className="px-3 py-2 border-t border-line/60"><Badge value={n.kind} t={n.kind === "question" ? "amber" : "slate"} /> <span className="text-slate-200">{n.text}</span><div className="text-[12px] text-slate-500">{n.author} · {fmtTime(n.created_at)}</div></div>)) : <Empty>No notes yet.</Empty>}
        </Panel>
        <Panel title="Assigned investigators and collaborators">
          <table className="w-full"><tbody>{d.members.map((m: any) => (
            <tr key={m.user_id}><td className="td text-slate-200">{m.full_name}<div className="text-[12px] text-slate-500">{m.email}</div></td><td className="td">{m.role}</td><td className="td"><Badge value={m.access} t="slate" /></td>
              <td className="td text-right">{lead && m.user_id !== user?.id && <button className="btn" onClick={() => run(() => api(`/cases/${caseId}/members/${m.user_id}`, { method: "DELETE" }), ["case"])}>Remove</button>}</td></tr>))}</tbody></table>
          {lead && (
            <form className="p-3 flex gap-2 border-t border-line" onSubmit={(e) => { e.preventDefault(); run(() => api(`/cases/${caseId}/members`, { body: member }), ["case"]); }}>
              <select className="input" value={member.user_id} onChange={(e) => setMember({ ...member, user_id: e.target.value })} aria-label="User to add" required>
                <option value="">Add a member…</option>{users.data?.items.filter((u: any) => !d.members.some((m: any) => m.user_id === u.id)).map((u: any) => <option key={u.id} value={u.id}>{u.full_name} ({u.role})</option>)}
              </select>
              <select className="input w-36" value={member.access} onChange={(e) => setMember({ ...member, access: e.target.value })} aria-label="Case access level">{["lead", "investigator", "collaborator", "viewer"].map((a) => <option key={a}>{a}</option>)}</select>
              <button className="btn-primary">Add</button>
            </form>
          )}
          <div className="px-3 py-2 text-[12px] text-slate-500">Only members can see anything in this case. Organization administrators have no implicit access.</div>
        </Panel>
      </div>
      <Quality caseId={caseId} />
    </div>
  );
}

/** Analysis quality for this case, from its own records. Shows "—" where nothing has been measured; never an estimate. */
function Quality({ caseId }: { caseId: string }) {
  const q = useQuery({ queryKey: ["metrics", caseId], queryFn: () => api(`/metrics?case_id=${caseId}`) });
  if (q.isLoading) return <Loading what="Loading quality metrics" />;
  if (q.error || !q.data) return <ErrorNote error={q.error} />;
  const m = q.data;
  const pct = (v: number | null) => (v === null || v === undefined ? "—" : `${Math.round(v * 1000) / 10}%`);
  const dur = (s: number | null) => (s === null || s === undefined ? "—" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 360) / 10} h`);
  const cov = m.evidence_review_coverage, acc = m.investigator_acceptance_rate, t = m.time_to_verified_finding;
  return (
    <Panel title="Analysis quality — measured from this case">
      <div className="p-3 grid grid-cols-2 md:grid-cols-4 gap-2" data-testid="quality-metrics">
        <Stat label="Evidence review coverage" value={pct(cov.value)} sub={`${cov.analysed} of ${cov.items} items analysed`} t={cov.value === 1 ? "green" : "amber"} />
        <Stat label="Citation accuracy" value={pct(m.citation_accuracy.value)} sub={`${m.citation_accuracy.valid} of ${m.citation_accuracy.citations} citations resolve on re-check`} t={m.citation_accuracy.value === 1 ? "green" : m.citation_accuracy.value === null ? undefined : "red"} />
        <Stat label="Unsupported claim rate" value={pct(m.unsupported_claim_rate.value)} sub={`${m.unsupported_claim_rate.findings_without_citation} of ${m.unsupported_claim_rate.findings} findings lack a source`} t={m.unsupported_claim_rate.value ? "red" : undefined} />
        <Stat label="Independent sources" value={m.source_independence.independent_document_sources} sub={`${m.source_independence.dependency_groups} dependency group(s), ${m.source_independence.items_in_groups} items repeat another`} t={m.source_independence.dependency_groups ? "amber" : undefined} />
        <Stat label="Investigator acceptance rate" value={pct(acc.value)} sub={`${acc.accepted} accepted of ${acc.reviewed} reviewed · ${acc.awaiting_review} awaiting review`} />
        <Stat label="Time to verified finding" value={dur(t.median_seconds_from_finding_to_verification)} sub={`median, ${t.verified_findings} verified finding(s)`} />
        <Stat label="Connection precision (reviewed)" value={pct(m.connection_precision_reviewed.value)} sub={`${m.connection_precision_reviewed.accepted} of ${m.connection_precision_reviewed.reviewed} reviewed links accepted`} />
        <Stat label="False association rate (reviewed)" value={pct(m.false_association_rate_reviewed.value)} sub={`${m.false_association_rate_reviewed.rejected} of ${m.false_association_rate_reviewed.reviewed} reviewed links rejected`} t={m.false_association_rate_reviewed.value ? "red" : undefined} />
      </div>
      <div className="px-3 pb-3 text-[12px] text-slate-500">
        “—” means not yet measured: the four review-based figures need findings that a person has reviewed. Recall of links and contradictions
        and source-dependency accuracy need a case with known answers and are reported by the benchmark, not here.
        No figure on this page concerns a person, and arrests, charges or convictions are never measured.
      </div>
    </Panel>
  );
}

/** Where the case stands and what to do next, from real counts. The same four stages for every case. */
function NextSteps({ caseId }: { caseId: string }) {
  const m = useQuery({ queryKey: ["metrics", caseId], queryFn: () => api(`/metrics?case_id=${caseId}`) });
  const a = useQuery({ queryKey: ["comprehensive", caseId], queryFn: () => api("/analysis/comprehensive", { params: { case_id: caseId } }) });
  const r = useQuery({ queryKey: ["reports", caseId], queryFn: () => api("/reports", { params: { case_id: caseId } }) });
  if (!m.data) return null;
  const cov = m.data.evidence_review_coverage, acc = m.data.investigator_acceptance_rate;
  const items = cov.items, findings = m.data.unsupported_claim_rate.findings, waiting = acc.awaiting_review;
  const analysed = a.data?.status === "succeeded", reports = r.data?.items?.length || 0;
  const problems = (cov.by_status.failed || 0) + (cov.by_status.quarantined || 0), notes = cov.by_status.requires_review || 0;
  const base = `/cases/${caseId}`;
  const steps = [
    { n: 1, title: "Add evidence", done: items > 0, text: items ? `${items} items in the vault` : "Nothing uploaded yet", href: `${base}/evidence`, cta: "Open the Evidence Vault" },
    { n: 2, title: "Run the analysis", done: analysed, text: analysed ? "Every analysed item has been examined" : items ? "Not run yet, or evidence was added since" : "Needs evidence first", href: "#analysis", cta: "Go to the analysis" },
    { n: 3, title: "Review findings", done: findings > 0 && waiting === 0, text: findings ? `${acc.reviewed} of ${findings} reviewed` : "No findings yet", href: `${base}/findings`, cta: "Review findings" },
    { n: 4, title: "Report", done: reports > 0, text: reports ? `${reports} report(s) generated` : "No report yet", href: `${base}/reports`, cta: "Create a report" },
  ];
  const next = steps.find((s) => !s.done);
  const attention = [
    waiting > 0 && { href: `${base}/findings`, text: `${waiting} finding${waiting === 1 ? "" : "s"} waiting for your review`, why: "Each one is a lead to check, with its evidence attached." },
    problems > 0 && { href: `${base}/evidence`, text: `${problems} item${problems === 1 ? "" : "s"} could not be analysed`, why: "Failed or quarantined items are not covered by any finding." },
    notes > 0 && { href: `${base}/evidence`, text: `${notes} item${notes === 1 ? "" : "s"} analysed with a note to read`, why: "For example a machine transcript or text read from a scan." },
    m.data.source_independence.dependency_groups > 0 && { href: `${base}/anomalies`, text: `${m.data.source_independence.items_in_groups} documents repeat one another`, why: "Agreement between them is repetition, not independent confirmation." },
  ].filter(Boolean) as { href: string; text: string; why: string }[];
  return (
    <section className="panel" data-testid="next-steps" aria-label="Case progress">
      <ol className="grid md:grid-cols-4">
        {steps.map((s) => {
          const current = next?.n === s.n;
          return (
            <li key={s.n} className={`flex gap-3 px-4 py-3 border-b md:border-b-0 md:border-r last:border-0 border-line ${current ? "bg-sky-950/60" : ""}`}>
              <span aria-hidden className={`mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[13px] font-semibold ${s.done ? "bg-emerald-950 text-emerald-300 border border-emerald-800" : current ? "text-white" : "bg-ink-800 text-slate-500 border border-line"}`}
                style={current && !s.done ? { background: "rgb(var(--accent-dim))" } : undefined}>{s.done ? "✓" : s.n}</span>
              <span className="min-w-0">
                <span className="block font-semibold text-slate-100">{s.title}{current && <span className="ml-2 text-[12px] font-semibold text-sky-300 uppercase tracking-wide">Next</span>}</span>
                <span className="block text-[13px] text-slate-500">{s.text}</span>
                {current && (s.href.startsWith("#") ? <a href={s.href} className="link text-[13px] font-medium">{s.cta} →</a> : <Link href={s.href} className="link text-[13px] font-medium">{s.cta} →</Link>)}
              </span>
            </li>
          );
        })}
      </ol>
      <div className="border-t border-line px-4 py-3">
        <div className="font-semibold text-slate-200 mb-1.5">Needs your attention</div>
        {!attention.length ? <div className="text-[13px] text-slate-500">{next ? "Nothing is waiting on you beyond the next step above." : "Nothing outstanding. All four stages are complete."}</div> : (
          <ul className="grid md:grid-cols-2 gap-x-6 gap-y-1.5">
            {attention.map((x) => (
              <li key={x.text} className="flex gap-2 text-[13px]"><span aria-hidden className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                <span><Link href={x.href} className="link font-medium">{x.text}</Link><span className="text-slate-500"> — {x.why}</span></span></li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
