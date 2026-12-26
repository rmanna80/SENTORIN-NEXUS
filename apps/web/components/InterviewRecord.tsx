"use client";
import { Badge, KV, Panel } from "@/components/ui";

/** An ARGUS interview record: what was asked, answered and noted. Shown as it arrived; nothing here is scored. */
function offset(s: number | null | undefined) {
  if (typeof s !== "number") return "not recorded";
  const t = Math.max(0, Math.floor(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

export default function InterviewRecord({ data }: { data: any }) {
  const s = data.session || {}, c = data.consent || {};
  return (
    <div className="p-3 space-y-3" data-testid="interview-record">
      <div className="rounded border border-line bg-ink-900 px-3 py-2 text-[13px] text-slate-300">
        <strong className="text-slate-100">What this is.</strong> A record of an interview run with ARGUS: when it happened, what was asked and answered, the consent that was recorded and the interviewer&apos;s notes.
        It holds no pulse, face or voice measurement, and NEXUS does not score, rank or interpret it. Read it as you would read interview notes.
      </div>
      <Panel title="Session">
        <KV rows={[
          ["Participant reference", s.pseudonym || "not given"],
          ["Protocol", `${s.protocol || "not named"}${s.protocol_version ? ` (version ${s.protocol_version})` : ""}`],
          ["Began (interviewing computer's clock, UTC)", s.began_utc || "not recorded"],
          ["Ended", s.ended_utc || "not recorded"],
          ["Kind of session", s.source === "simulated" ? "Practice session with generated signals" : "Interview with a participant"],
          ["Case reference on the record", data.case_reference ? data.case_reference.case_number : "none: confirm it belongs to this case"],
          ["Consent recorded", <span key="c">{c.agreed ? <Badge value="ok" label="yes" t="green" /> : <Badge value="x" label="not shown on the record" t="amber" />}{c.at_utc ? ` at ${c.at_utc}` : ""}</span>],
          ["Inputs the participant agreed to", (c.inputs_agreed || []).join(", ") || "none listed"],
          ["Agreed to this record being filed with a case", c.record_for_case_agreed ? "yes" : "not shown on the record"],
          ["Raw recording made", c.raw_recording ? "yes" : "no"],
          ["Unchanged since ARGUS wrote it", data.sealed ? <Badge key="s" value="ok" label="digest matches" t="green" /> : <Badge key="s" value="x" label="digest does not match: changed or incomplete" t="red" />],
        ]} />
      </Panel>
      <Panel title={`Prompts (${(data.prompts || []).length})`}>
        <table className="w-full">
          <thead><tr><th className="th">From start</th><th className="th">Prompt</th><th className="th">Shown to the participant</th><th className="th">Answer given</th><th className="th">Note</th></tr></thead>
          <tbody>{(data.prompts || []).map((p: any, i: number) => (
            <tr key={i}>
              <td className="td mono">{offset(p.start_s)}</td>
              <td className="td">{p.name}</td>
              <td className="td text-slate-200">{p.prompt || <span className="text-slate-500">no prompt text</span>}</td>
              <td className="td">{"answer" in p ? (p.answer ?? <span className="text-slate-500">none</span>) : <span className="text-slate-500">{p.answered_aloud ? "spoken (not transcribed)" : "no answer asked for"}</span>}</td>
              <td className="td text-slate-400">{[p.paused_s ? `paused ${Math.round(p.paused_s)} s` : "", p.status && p.status !== "finished" ? p.status : ""].filter(Boolean).join("; ")}</td>
            </tr>))}</tbody>
        </table>
      </Panel>
      <Panel title={`Interviewer's notes (${(data.notes || []).length})`}>
        {(data.notes || []).length === 0 ? <p className="px-3 py-3 text-slate-500">No notes were written during this session.</p> : (
          <ul className="px-3 py-2 space-y-1">{data.notes.map((n: any, i: number) => (
            <li key={i} className="text-slate-200"><span className="mono text-slate-400">{offset(n.t_s)}</span>{n.prompt_name ? <span className="text-slate-400"> during {n.prompt_name}</span> : null}: {n.text}</li>))}</ul>)}
      </Panel>
    </div>
  );
}
