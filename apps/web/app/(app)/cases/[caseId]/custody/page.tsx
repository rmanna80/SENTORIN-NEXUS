"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { Badge, Empty, Loading, Panel } from "@/components/ui";

export default function Custody() {
  const { caseId } = useParams<{ caseId: string }>();
  const [offset, setOffset] = useState(0);
  const q = useQuery({ queryKey: ["custody-case", caseId, offset], queryFn: () => api("/chain-of-custody", { params: { case_id: caseId, limit: 100, offset } }) });
  const evs = useQuery({ queryKey: ["evidence-list", caseId, "all"], queryFn: () => api("/evidence", { params: { case_id: caseId, limit: 500 } }) });
  const num: Record<string, string> = Object.fromEntries((evs.data?.items || []).map((e: any) => [e.id, e.evidence_number]));
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Chain of Custody</h1>
      <p className="text-[12px] text-slate-500 max-w-3xl">Every acquisition, upload, access, download, export, examination, derived artifact, hash verification, annotation and processing step is recorded per evidence item in an append-only, hash-chained log. Open an evidence item to verify its chain.</p>
      <Panel title={`Custody events${q.data ? ` (${q.data.total})` : ""}`} actions={<><button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Newer</button><button className="btn" disabled={!q.data || offset + 100 >= q.data.total} onClick={() => setOffset(offset + 100)}>Older</button></>}>
        {q.isLoading ? <Loading /> : !q.data?.items.length ? <Empty>No custody events.</Empty> : (
          <table className="w-full"><thead><tr><th className="th">Time (UTC)</th><th className="th">Evidence</th><th className="th">Action</th><th className="th">Actor</th><th className="th">Evidence SHA-256</th><th className="th">Context</th></tr></thead>
            <tbody>{q.data.items.map((c: any) => (
              <tr key={c.id}><td className="td mono whitespace-nowrap">{fmtTime(c.at)}</td><td className="td mono"><Link className="text-sky-300 hover:underline" href={`/cases/${caseId}/evidence/${c.evidence_id}`}>{num[c.evidence_id] || "item"}</Link></td>
                <td className="td"><Badge value={c.action} t="slate" /></td><td className="td">{c.actor_label}</td><td className="td mono text-slate-500">{c.evidence_sha256.slice(0, 12)}…</td><td className="td mono text-[12px] text-slate-400 break-all">{JSON.stringify(c.context).slice(0, 220)}</td></tr>))}</tbody></table>)}
      </Panel>
    </div>
  );
}
