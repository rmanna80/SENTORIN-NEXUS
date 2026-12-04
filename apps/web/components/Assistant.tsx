"use client";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Badge, Cite, ClassBadge, ErrorNote } from "./ui";

const SUGGESTIONS = [
  "What information is missing from this case?", "Which reports contain conflicting timestamps?", "What objects appear in these photographs?",
  "Which photographs appear to show the same scene?", "What evidence contradicts my current theory?", "Which findings remain unverified?",
  "What alternative explanations fit the documented observations?",
];

export function Answer({ p }: { p: any }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 flex-wrap">
        <Badge value={p.mode} t="slate" label={`${p.mode} answer`} />
        {p.insufficient && <Badge value="insufficient" label="Insufficient evidence" t="amber" />}
      </div>
      <p className="text-slate-200">{p.answer}</p>
      {p.statements?.map((s: any, i: number) => (
        <div key={i} className="border-l-2 border-line pl-2">
          <div className="mb-0.5"><ClassBadge value={s.classification} /></div>
          <p className="text-slate-300 whitespace-pre-wrap">{s.text}</p>
          <div className="flex flex-wrap gap-1 mt-1">{s.citations.map((c: any) => <Cite key={c.n} c={c} />)}</div>
        </div>
      ))}
      {p.unsupported_assumptions?.length > 0 && (
        <div><div className="label">Not supported by anything in the case</div><ul className="list-disc pl-5 text-amber-200/90">{p.unsupported_assumptions.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul></div>
      )}
      {p.skeptic?.length > 0 && <ul className="list-disc pl-5 text-slate-400">{p.skeptic.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul>}
      {p.closest?.length > 0 && (
        <div className="text-[11px] text-slate-500">Closest material (does not answer the question): {p.closest.map((c: any) => `${c.evidence_number}: “${c.text.slice(0, 80)}…”`).join(" · ")}</div>
      )}
      {p.limitations?.map((l: string, i: number) => <p key={i} className="text-[11px] text-slate-500">{l}</p>)}
    </div>
  );
}

export default function Assistant({ caseId }: { caseId: string }) {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const hist = useQuery({ queryKey: ["chat", caseId], queryFn: () => api("/chat", { params: { case_id: caseId } }) });
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [hist.data]);

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api("/chat", { body: { case_id: caseId, question } });
      setQ("");
      await qc.invalidateQueries({ queryKey: ["chat", caseId] });
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const items = hist.data?.items || [];
  return (
    <div className="flex flex-col h-full">
      <div className="flex-1 overflow-auto p-3 space-y-3" aria-live="polite">
        {items.length === 0 && (
          <div className="space-y-2">
            <p className="text-slate-500">Answers are drawn only from this case’s evidence and always cite it. If the evidence does not support an answer, the assistant says so.</p>
            <div className="flex flex-col gap-1">{SUGGESTIONS.map((s) => <button key={s} className="btn justify-start text-left" onClick={() => ask(s)}>{s}</button>)}</div>
          </div>
        )}
        {items.map((m: any) => m.role === "user"
          ? <div key={m.id} className="ml-8 rounded bg-ink-700 px-2.5 py-1.5 text-slate-100">{m.content}</div>
          : <div key={m.id} className="mr-2 rounded border border-line bg-ink-900 px-2.5 py-2"><Answer p={m.payload} /></div>)}
        {busy && <div className="text-slate-500">Searching the case evidence…</div>}
        <div ref={end} />
      </div>
      <form className="p-2 border-t border-line flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input className="input" aria-label="Ask about this case" placeholder="Ask about this case’s evidence…" value={q} onChange={(e) => setQ(e.target.value)} maxLength={4000} />
        <button className="btn-primary" disabled={busy || q.trim().length < 2}>Ask</button>
      </form>
      {!!error && <div className="p-2"><ErrorNote error={error} /></div>}
    </div>
  );
}
