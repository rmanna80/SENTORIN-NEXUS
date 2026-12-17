"use client";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useUi } from "@/lib/store";
import { Empty, ErrorNote, Loading, Panel } from "@/components/ui";

const KIND: Record<string, string> = {
  person: "People", organization: "Organisations", phone: "Telephone numbers", email_address: "E-mail addresses",
  account: "Accounts", identifier: "Reference numbers", location: "Addresses",
};
type Sel = { kind: string; key: string };

export default function PeoplePage() {
  const { caseId } = useParams<{ caseId: string }>();
  const open = useUi((s) => s.openSource);
  const [picked, setKind] = useState("");
  const [term, setTerm] = useState("");
  const [sel, setSel] = useState<Sel | null>(null);
  const q = useQuery({ queryKey: ["entities", caseId], queryFn: () => api("/entities", { params: { case_id: caseId } }) });
  const d = useQuery({ queryKey: ["entity", caseId, sel?.kind, sel?.key], enabled: !!sel,
    queryFn: () => api("/entities/detail", { params: { case_id: caseId, kind: sel!.kind, key: sel!.key } }) });
  const kind = picked || Object.keys(KIND).find((k) => q.data?.counts?.[k]) || "phone";
  const items = useMemo(() => (q.data?.items || []).filter((i: any) => i.kind === kind && (!term || i.label.toLowerCase().includes(term.toLowerCase()))), [q.data, kind, term]);
  if (q.isLoading) return <Loading />;
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Identifier Index</h1>
      <ErrorNote error={q.error} />
      <p className="text-[12px] text-slate-500 max-w-4xl">{q.data?.note}</p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Kind">
        {Object.entries(KIND).filter(([k]) => q.data?.counts?.[k]).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={kind === k} className={`btn ${kind === k ? "btn-primary" : ""}`} onClick={() => { setKind(k); setSel(null); }}>
            {label} <span className="opacity-70">{q.data.counts[k]}</span></button>))}
        </div>
        <input className="input w-56 ml-auto" placeholder="Filter this list" aria-label="Filter this list" value={term} onChange={(e) => setTerm(e.target.value)} />
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-5 gap-4">
        <div className="xl:col-span-2">
          <Panel title={`${KIND[kind]} (${items.length}) — alphabetical`}>
            {!items.length ? <Empty>Nothing of this kind was found in the evidence.</Empty> : (
              <div className="max-h-[70vh] overflow-y-auto" data-testid="entity-list">
                <table className="w-full"><thead><tr><th className="th">Name or value</th><th className="th text-right">Passages</th><th className="th text-right">Items</th></tr></thead>
                  <tbody>{items.slice(0, 600).map((i: any) => (
                    <tr key={i.kind + i.key} className={`cursor-pointer hover:bg-ink-800 ${sel?.key === i.key && sel?.kind === i.kind ? "bg-ink-800" : ""}`} onClick={() => setSel({ kind: i.kind, key: i.key })}>
                      <td className="td"><button className="link text-left" aria-label={`Show mentions of ${i.label}`}>{i.label}</button></td>
                      <td className="td text-right mono">{i.mentions}</td><td className="td text-right mono">{i.evidence_count}</td></tr>))}</tbody></table>
                {items.length > 600 && <div className="px-3 py-2 text-[12px] text-slate-500">Showing the first 600. Use the filter to narrow the list.</div>}
              </div>)}
          </Panel>
        </div>
        <div className="xl:col-span-3 space-y-4">
          {!sel ? <Panel title="Mentions"><Empty>Choose an entry to see every passage that mentions it and what is mentioned alongside it.</Empty></Panel>
            : d.isLoading ? <Loading /> : d.data && (
              <>
                <Panel title={`Mentioned together with “${d.data.label}”`}>
                  <p className="px-3 pt-2 text-[12px] text-slate-500">{d.data.mentioned_with_note}</p>
                  {!d.data.mentioned_with.length ? <Empty>Nothing else is mentioned in the same passages.</Empty> : (
                    <div className="p-3 flex flex-wrap gap-1.5">{d.data.mentioned_with.map((w: any) => (
                      <button key={w.kind + w.key} className="btn !py-0.5" title={`${KIND[w.kind] || w.kind}: appears in ${w.passages} of the same passage(s)`}
                        onClick={() => { setKind(w.kind); setSel({ kind: w.kind, key: w.key }); }}>{w.label} <span className="opacity-60 mono">{w.passages}</span></button>))}</div>)}
                </Panel>
                <Panel title={`Passages mentioning “${d.data.label}” (${d.data.mentions}${d.data.shown < d.data.mentions ? `, first ${d.data.shown} shown` : ""})`}>
                  <div className="max-h-[52vh] overflow-y-auto" data-testid="entity-mentions">
                    {d.data.citations.map((c: any) => (
                      <button key={c.passage_id} className="block w-full text-left px-3 py-2 border-b border-line/60 hover:bg-ink-800"
                        onClick={() => open({ evidence_id: c.evidence_id, evidence_number: c.evidence_number, passage_id: c.passage_id, quote: c.quote, locator: { page: c.page } } as any)}>
                        <span className="mono text-sky-300">{c.evidence_number}</span> <span className="text-[12px] text-slate-500">{c.filename}{c.page ? ` · page ${c.page}` : ""}</span>
                        <div className="text-slate-200 text-[13px]">{c.quote}</div></button>))}
                  </div>
                </Panel>
              </>)}
        </div>
      </div>
    </div>
  );
}
