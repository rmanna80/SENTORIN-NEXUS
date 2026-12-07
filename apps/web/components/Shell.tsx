"use client";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { can, useAuth, useUi } from "@/lib/store";
import { Badge, Modal } from "./ui";

const CASE_NAV: [string, string][] = [
  ["", "Case Overview"], ["evidence", "Evidence Vault"], ["images", "Image Intelligence"], ["documents", "Document Intelligence"],
  ["media?kind=video", "Video Intelligence"], ["media?kind=audio", "Audio Intelligence"], ["timeline", "Case Timeline"], ["graph", "Evidence Graph"],
  ["map", "Evidence Map"], ["anomalies", "Anomalies"], ["hypotheses", "Hypothesis Review"], ["model", "Case Model & Replay"], ["assistant", "AI Case Assistant"],
  ["findings", "Investigative Findings"], ["reports", "Reports"], ["custody", "Chain of Custody"],
];

function NavLink({ href, label, active }: { href: string; label: string; active: boolean }) {
  return (
    <Link href={href} aria-current={active ? "page" : undefined}
      className={`block rounded px-2.5 py-1.5 ${active ? "bg-ink-700 text-sky-200 border-l-2 border-accent" : "text-slate-400 hover:text-slate-200 hover:bg-ink-800 border-l-2 border-transparent"}`}>
      {label}
    </Link>
  );
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const { token, user, ready, clear } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const params = useParams<{ caseId?: string }>();
  const [search, setSearch] = useState(false);

  useEffect(() => { if (ready && !token) router.replace("/login"); }, [ready, token, router]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setSearch(true); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  const caseQ = useQuery({ queryKey: ["case", params.caseId], queryFn: () => api(`/cases/${params.caseId}`), enabled: !!token && !!params.caseId });

  if (!ready || !token || !user) return <div className="p-6 text-slate-500">Loading session…</div>;
  const base = params.caseId ? `/cases/${params.caseId}` : "";
  async function logout() {
    try { await api("/auth/logout", { method: "POST" }); } catch { /* token may already be invalid */ }
    clear();
    router.replace("/login");
  }

  return (
    <div className="h-screen flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-ink-700 focus:p-2">Skip to content</a>
      <nav aria-label="Primary" className="w-56 shrink-0 border-r border-line bg-ink-900 flex flex-col overflow-y-auto">
        <div className="px-4 py-3 border-b border-line">
          <div className="text-[10px] tracking-[0.3em] text-accent">SENTORIN</div>
          <div className="text-base font-semibold tracking-widest text-slate-100">NEXUS</div>
        </div>
        <div className="p-2 space-y-0.5">
          <NavLink href="/" label="Command Center" active={path === "/"} />
          <NavLink href="/cases" label="Cases" active={path === "/cases"} />
        </div>
        {params.caseId && (
          <div className="p-2 border-t border-line">
            <div className="px-2.5 pb-1.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">Open case</div>
              <div className="text-slate-200 truncate" title={caseQ.data?.title}>{caseQ.data?.case_number || "…"}</div>
              {caseQ.data?.is_synthetic && <Badge value="fictional" label="FICTIONAL DEMO DATA" t="amber" />}
            </div>
            <div className="space-y-0.5">
              {CASE_NAV.map(([seg, label]) => {
                const href = seg ? `${base}/${seg}` : base;
                const clean = seg.split("?")[0];
                const active = clean ? path.startsWith(`${base}/${clean}`) && (!seg.includes("?") || (typeof window !== "undefined" && window.location.search.includes(seg.split("?")[1]))) : path === base;
                return <NavLink key={seg} href={href} label={label} active={active} />;
              })}
            </div>
          </div>
        )}
        <div className="p-2 border-t border-line mt-auto space-y-0.5">
          {can(user, "user.manage") && <NavLink href="/team" label="Team Management" active={path === "/team"} />}
          {can(user, "audit.read") && <NavLink href="/audit" label="Audit Logs" active={path === "/audit"} />}
          {can(user, "system.admin") && <NavLink href="/admin" label="System Administration" active={path === "/admin"} />}
          <NavLink href="/settings" label="Settings" active={path === "/settings"} />
        </div>
      </nav>
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-11 shrink-0 border-b border-line bg-ink-900 flex items-center gap-3 px-3">
          <button className="input max-w-md text-left text-slate-500 flex justify-between" onClick={() => setSearch(true)} aria-label="Open search">
            <span>Search evidence, findings, cases…</span>
            <kbd className="mono text-[10px] border border-line rounded px-1">Ctrl K</kbd>
          </button>
          <div className="ml-auto flex items-center gap-3">
            <span className="text-slate-400">{user.full_name}</span>
            <Badge value={user.role} t="slate" />
            <button className="btn" onClick={logout}>Sign out</button>
          </div>
        </header>
        <main id="main" className="flex-1 min-h-0 overflow-auto">{children}</main>
      </div>
      {search && <SearchDialog caseId={params.caseId} onClose={() => setSearch(false)} />}
    </div>
  );
}

function SearchDialog({ caseId, onClose }: { caseId?: string; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [scope, setScope] = useState<"case" | "all">(caseId ? "case" : "all");
  const [kind, setKind] = useState("");
  const [term, setTerm] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  const openSource = useUi((s) => s.openSource);
  const router = useRouter();
  useEffect(() => ref.current?.focus(), []);
  useEffect(() => { const t = setTimeout(() => setTerm(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const res = useQuery({
    queryKey: ["search", term, scope, kind, caseId],
    queryFn: () => api("/search", { params: { q: term, case_id: scope === "case" ? caseId : undefined, kinds: kind } }),
    enabled: term.length >= 2,
  });
  const d = res.data;
  return (
    <Modal title="Authorized search" onClose={onClose} wide>
      <div className="flex gap-2 mb-3">
        <input ref={ref} className="input" placeholder="Evidence ID, file content, image text, dates, findings…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search query" />
        <select className="input w-40" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Evidence kind filter">
          <option value="">All kinds</option><option value="image">Images</option><option value="document">Documents</option>
          <option value="data">Data</option><option value="video">Video</option><option value="audio">Audio</option>
        </select>
        {caseId && (
          <select className="input w-44" value={scope} onChange={(e) => setScope(e.target.value as any)} aria-label="Search scope">
            <option value="case">This case</option><option value="all">All my cases</option>
          </select>
        )}
      </div>
      {res.isFetching && <div className="text-slate-500">Searching…</div>}
      {d && (
        <div className="space-y-4 max-h-[60vh] overflow-auto">
          <div className="text-[11px] text-slate-500">Searched {d.searched_cases} case(s) you are a member of. Each case is searched separately.</div>
          {d.cases.length > 0 && <Group title="Cases">{d.cases.map((c: any) => (
            <button key={c.case_id} className="block w-full text-left hover:bg-ink-800 px-2 py-1 rounded" onClick={() => { router.push(`/cases/${c.case_id}`); onClose(); }}>{c.case_number} — {c.title}</button>))}</Group>}
          {d.evidence.length > 0 && <Group title="Evidence items">{d.evidence.map((e: any) => (
            <button key={e.evidence_id} className="block w-full text-left hover:bg-ink-800 px-2 py-1 rounded" onClick={() => { router.push(`/cases/${e.case_id}/evidence/${e.evidence_id}`); onClose(); }}>
              <span className="mono text-sky-300">{e.case_number} / {e.evidence_number}</span> {e.filename} <Badge value={e.status} /></button>))}</Group>}
          {d.findings.length > 0 && <Group title="Findings">{d.findings.map((f: any) => (
            <button key={f.finding_id} className="block w-full text-left hover:bg-ink-800 px-2 py-1 rounded" onClick={() => { router.push(`/cases/${f.case_id}/findings?open=${f.finding_id}`); onClose(); }}>
              <span className="mono text-sky-300">{f.case_number} #{f.number}</span> {f.title} <Badge value={f.review_status} /></button>))}</Group>}
          {d.passages.length > 0 && <Group title="Evidence content">{d.passages.map((p: any) => (
            <button key={p.passage_id} className="block w-full text-left hover:bg-ink-800 px-2 py-1.5 rounded"
              onClick={() => { if (!caseId || caseId !== p.case_id) router.push(`/cases/${p.case_id}/evidence/${p.evidence_id}`); else openSource({ evidence_id: p.evidence_id, evidence_number: p.evidence_number, filename: p.filename, passage_id: p.passage_id, quote: p.text, locator: { page: p.page, ...p.locator }, source_kind: p.source_kind }); onClose(); }}>
              <div><span className="mono text-sky-300">{p.case_number} / {p.evidence_number}</span> <span className="text-slate-500">{p.filename}{p.page ? ` · p.${p.page}` : ""} · {p.source_kind}</span></div>
              <div className="text-slate-300 line-clamp-2">{p.text}</div></button>))}</Group>}
          {!d.cases.length && !d.evidence.length && !d.findings.length && !d.passages.length && <div className="text-slate-500">No results in the cases you can access.</div>}
        </div>
      )}
    </Modal>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return <div><div className="label">{title}</div>{children}</div>;
}
