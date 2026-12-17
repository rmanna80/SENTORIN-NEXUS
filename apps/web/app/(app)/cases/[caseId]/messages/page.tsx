"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Badge, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

type Sel = { table: string; key: string } | null;

export default function MessagesPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const ov = useQuery({ queryKey: ["conversations", caseId], queryFn: () => api("/conversations", { params: { case_id: caseId } }) });
  const [sel, setSel] = useState<Sel>(null);
  const [q, setQ] = useState("");
  const threads: any[] = ov.data?.threads || [];
  const cur = sel ?? (threads[0] ? { table: threads[0].table_ref, key: threads[0].key } : null);
  const th = useQuery({
    queryKey: ["conversation", caseId, cur?.table, cur?.key, q], enabled: !!cur,
    queryFn: () => api("/conversations/thread", { params: { case_id: caseId, table: cur!.table, key: cur!.key, q } }),
  });
  if (ov.isLoading) return <Loading />;
  const contacts: any[] = ov.data?.contact_tables || [];
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Messages &amp; Contacts</h1>
      <ErrorNote error={ov.error} />
      <p className="text-[12px] text-slate-500 max-w-4xl">{ov.data?.note}</p>
      {threads.length === 0 && contacts.length === 0 && (
        <Empty>No message export or call log has been read in this case. Upload a spreadsheet or CSV of messages (columns such as From, To and Body, or Number,
          Direction and Message) or a call log, and it will appear here once processed.</Empty>)}
      {threads.length > 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Panel title={`Conversations (${threads.length})`}>
            <ul aria-label="Conversations" className="max-h-[70vh] overflow-auto">
              {threads.map((t) => {
                const on = cur?.table === t.table_ref && cur?.key === t.key;
                return (
                  <li key={t.table_ref + t.key} className="border-b border-line/60">
                    <button className={`w-full text-left px-3 py-2 text-[13px] ${on ? "bg-panel-2" : ""}`} aria-current={on ? "true" : undefined}
                      onClick={() => { setSel({ table: t.table_ref, key: t.key }); setQ(""); }}>
                      <span className="block text-slate-100 break-words">{t.participants.join(" · ")}</span>
                      <span className="block text-[12px] text-slate-500">{t.messages} message(s){t.first ? `, ${t.first} to ${t.last}` : ""}{t.marked_deleted ? `, ${t.marked_deleted} marked deleted in the export` : ""}</span>
                      <span className="block text-[12px] text-slate-500">{t.evidence_number} {t.filename}</span>
                    </button>
                  </li>);
              })}
            </ul>
          </Panel>
          <div className="lg:col-span-2">
            <Panel title={cur ? `${cur.key}` : "Conversation"} actions={
              <input className="input text-[13px]" placeholder="Find words in this conversation" aria-label="Find words in this conversation" value={q} onChange={(e) => setQ(e.target.value)} />}>
              <ErrorNote error={th.error} />
              {th.isLoading ? <Loading /> : th.data && (
                <div data-testid="thread">
                  <p className="px-3 pt-2 text-[12px] text-slate-500">
                    {q ? `${th.data.matching} of ${th.data.messages} message(s) contain those words. ` : `${th.data.messages} message(s) in time order. `}
                    {th.data.by_sender.map((s: any) => `${s.sender}: ${s.messages}`).join("; ")}.
                    {th.data.undated ? ` ${th.data.undated} without a readable time are at the end.` : ""}
                  </p>
                  <ol className="p-3 space-y-2 max-h-[64vh] overflow-auto">
                    {th.data.items.map((m: any) => (
                      <li key={`${m.page}-${m.row}`} className="border border-edge rounded px-3 py-2">
                        <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
                          <span className="text-slate-200 font-medium">{m.sender}</span><span>to {m.recipient}</span>
                          <span className="mono">{m.when_written || "no time in the file"}</span>
                          {m.app && <Badge value="slate" label={m.app} />}
                          {m.marked_deleted && <Badge value="amber" label="marked deleted in the export" t="amber" />}
                          <Link className="link ml-auto" href={`/cases/${caseId}/evidence/${m.evidence_id}`}>{m.evidence_number}, row {m.row}</Link>
                        </div>
                        <p className="text-[13px] text-slate-100 whitespace-pre-wrap break-words mt-1">{m.text || <span className="text-slate-500">(no text in this row)</span>}</p>
                      </li>))}
                  </ol>
                  {th.data.matching > th.data.items.length && <p className="px-3 pb-3 text-[12px] text-slate-500">Showing the first {th.data.items.length}. Use the search box to narrow it down.</p>}
                </div>)}
            </Panel>
          </div>
        </div>)}
      {contacts.map((c) => (
        <Panel key={c.table_ref} title={`Who contacts whom: ${c.evidence_number} ${c.filename} (${c.kind === "calls" ? "calls" : "messages"}, ${c.rows} rows)`}>
          <div className="overflow-auto">
            <table className="w-full text-[13px]" data-testid="contact-table">
              <thead><tr className="text-left text-slate-500 text-[12px]"><th className="px-3 py-1">Between</th><th>And</th><th>Total</th><th>First to second</th><th>Second to first</th>
                {c.kind === "calls" && <th>Seconds</th>}<th>First</th><th>Last</th><th className="pr-3">Busiest hour of day</th></tr></thead>
              <tbody>{c.pairs.map((p: any) => {
                const peak = Math.max(...p.by_hour); const hour = p.by_hour.indexOf(peak);
                return (
                  <tr key={p.a + p.b} className="border-t border-line/60 text-slate-200"><td className="px-3 py-1">{p.a}</td><td>{p.b}</td><td>{p.count}</td><td>{p.a_to_b}</td><td>{p.b_to_a}</td>
                    {c.kind === "calls" && <td>{p.seconds ?? ""}</td>}<td className="mono text-[12px]">{p.first}</td><td className="mono text-[12px]">{p.last}</td>
                    <td className="pr-3">{peak > 0 ? `${String(hour).padStart(2, "0")}:00 (${peak})` : "no times of day"}</td></tr>);
              })}</tbody>
            </table>
          </div>
          {c.pairs_total > c.pairs.length && <p className="px-3 py-2 text-[12px] text-slate-500">Showing {c.pairs.length} of {c.pairs_total} pairs.</p>}
        </Panel>))}
      {(threads.length > 0 || contacts.length > 0) && <p className="text-[12px] text-slate-500 max-w-4xl">{ov.data?.order}</p>}
    </div>
  );
}
