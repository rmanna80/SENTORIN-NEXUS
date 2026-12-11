"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Badge, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

const KIND: Record<string, string> = { payments: "Payments or amounts", calls: "Call records", messages: "Messages", register: "Register or list", generic: "Table" };
const ROLE: Record<string, string> = {
  datetime: "date or time", amount: "amount", party: "named party", party_from: "from", party_to: "to", account: "account", phone: "telephone",
  identifier: "reference number", approver: "approved by", creator: "created by", duration: "duration", text: "free text",
};
const money = (n: number) => n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function RecordsPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const q = useQuery({ queryKey: ["records", caseId], queryFn: () => api("/records", { params: { case_id: caseId } }) });
  const an = useQuery({ queryKey: ["findings-records", caseId], queryFn: () => api("/findings", { params: { case_id: caseId, category: "record_pattern" } }) });
  if (q.isLoading) return <Loading />;
  const tables = q.data?.tables || [];
  const patterns = (an.data?.items || an.data || []).filter((f: any) => f.category === "record_pattern");
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Records &amp; Ledgers</h1>
      <ErrorNote error={q.error} />
      <p className="text-[12px] text-slate-500 max-w-4xl">Spreadsheets and exports in this case, and how each column was understood. {q.data?.note}</p>
      {patterns.length > 0 && (
        <Panel title={`Patterns found in these records (${patterns.length})`} actions={<Link className="link text-[13px]" href={`/cases/${caseId}/findings`}>Review in Investigative Findings</Link>}>
          <ul data-testid="record-patterns">{patterns.map((f: any) => (
            <li key={f.id} className="px-3 py-2 border-b border-line/60 text-[13px] text-slate-200"><span className="mono text-slate-500">F-{f.number}</span> {(f.description || f.title).split(" Reason flagged:")[0]}</li>))}</ul>
          <p className="px-3 py-2 text-[12px] text-slate-500">Each pattern has ordinary explanations, listed with the finding. A pattern in records is a reason to look, not a conclusion about anyone.</p>
        </Panel>)}
      {!tables.length ? <Empty>No spreadsheets or tabular exports have been processed in this case.</Empty> : tables.map((t: any) => (
        <Panel key={t.evidence_id + t.filename} title={`${t.evidence_number} · ${t.filename}`} actions={<Badge value="x" label={KIND[t.kind] || t.kind} t="slate" />}>
          <div className="p-3 space-y-3">
            <div className="text-[13px] text-slate-300">{t.rows.toLocaleString()} rows{t.from ? <> · {t.from} to {t.to}</> : null}</div>
            <div className="flex flex-wrap gap-1.5">{t.columns.map((c: string) => (
              <span key={c} className="text-[12px] rounded border border-line px-1.5 py-0.5"><span className="mono text-slate-300">{c}</span>
                <span className="text-slate-500"> {t.roles[c] ? `read as ${ROLE[t.roles[c]] || t.roles[c]}` : "not interpreted"}</span></span>))}</div>
            {t.by_party && (
              <table className="w-full"><thead><tr><th className="th">Party</th><th className="th text-right">Entries</th><th className="th text-right">Total</th><th className="th text-right">Largest</th></tr></thead>
                <tbody>{t.by_party.map((p: any) => <tr key={p.party}><td className="td">{p.party}</td><td className="td text-right mono">{p.entries}</td><td className="td text-right mono">{money(p.total)}</td><td className="td text-right mono">{money(p.largest)}</td></tr>)}</tbody></table>)}
            {t.by_pair && (
              <table className="w-full"><thead><tr><th className="th">Between</th><th className="th">And</th><th className="th text-right">Records</th></tr></thead>
                <tbody>{t.by_pair.map((p: any) => <tr key={p.a + p.b}><td className="td mono">{p.a}</td><td className="td mono">{p.b}</td><td className="td text-right mono">{p.count}</td></tr>)}</tbody></table>)}
            {t.by_party && <p className="text-[12px] text-slate-500">Sorted by total so the table can be read against the ledger. The order says nothing about any party.</p>}
          </div>
        </Panel>))}
    </div>
  );
}
