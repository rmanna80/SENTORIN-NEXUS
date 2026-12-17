"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { Badge, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

/** One sentence on the signed checkpoints: what was checked, or why it could not be. */
function checkpointLine(c: any): string {
  if (!c) return "";
  if (!c.ok) return `SIGNED CHECKPOINTS DO NOT MATCH: ${c.problem}. The log was changed after it was signed.`;
  if (c.checkpoints === 0) return c.checked ? "No signed checkpoint yet; the worker signs one every few minutes." : "Signed checkpoints are off (no signing key is configured).";
  if (!c.checked) return `${c.checkpoints} signed checkpoints exist but were not checked: ${c.problem}.`;
  return `${c.verified} signed checkpoints verified; the newest was signed ${fmtTime(c.latest.signed_at)} (UTC). Changes after that are covered by the chain only.`;
}

export default function Audit() {
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);
  const [verify, setVerify] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  const q = useQuery({ queryKey: ["audit", action, offset], queryFn: () => api("/audit", { params: { action, limit: 100, offset } }) });
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Audit Logs</h1>
        <button className="btn" onClick={async () => { setError(null); try { setVerify(await api("/audit/verify")); } catch (e) { setError(e); } }}>Verify hash chain</button>
      </div>
      <ErrorNote error={error || q.error} />
      {verify && <div role="status" className={`rounded border px-3 py-2 ${verify.ok ? "border-emerald-800 bg-emerald-950/40 text-emerald-200" : "border-red-800 bg-red-950/40 text-red-200"}`}>
        {verify.chain_ok ? `Audit chain intact: ${verify.checked} events verified.` : `AUDIT CHAIN BROKEN at sequence ${verify.broken_at_seq}.`} Head hash <span className="mono">{verify.head}</span>
        <div>{checkpointLine(verify.checkpoints)}</div>
        <div className="text-[12px] opacity-80">{verify.note}</div></div>}
      <div className="flex gap-2"><input className="input max-w-xs" placeholder="Filter by action prefix, e.g. evidence." value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }} aria-label="Action filter" /></div>
      <Panel title={`Events${q.data ? ` (${q.data.total})` : ""}`} actions={<><button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Newer</button><button className="btn" disabled={!q.data || offset + 100 >= q.data.total} onClick={() => setOffset(offset + 100)}>Older</button></>}>
        {q.isLoading ? <Loading /> : !q.data?.items.length ? <Empty>No audit events.</Empty> : (
          <table className="w-full"><thead><tr><th className="th">#</th><th className="th">Time (UTC)</th><th className="th">Actor</th><th className="th">Action</th><th className="th">Target</th><th className="th">Detail</th><th className="th">IP</th><th className="th">Hash</th></tr></thead>
            <tbody>{q.data.items.map((e: any) => (
              <tr key={e.seq}><td className="td mono text-slate-500">{e.seq}</td><td className="td mono whitespace-nowrap">{fmtTime(e.at)}</td><td className="td">{e.actor_email}</td><td className="td"><Badge value={e.action} t="slate" /></td>
                <td className="td mono text-[12px] text-slate-500">{e.target_type} {e.target_id?.slice(0, 8)}</td><td className="td mono text-[12px] text-slate-400 break-all">{JSON.stringify(e.detail)}</td><td className="td mono text-slate-500">{e.ip}</td><td className="td mono text-slate-600">{e.hash.slice(0, 10)}…</td></tr>))}</tbody></table>)}
      </Panel>
    </div>
  );
}
