"use client";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { can, useAuth, useUi } from "@/lib/store";
import UploadTray from "@/components/UploadTray";
import { usePrefs } from "@/lib/prefs";
import { CASE_NAV } from "@/lib/nav";
import Guide from "./Guide";
import { Badge, Modal } from "./ui";

function NavLink({ href, label, active }: { href: string; label: string; active: boolean }) {
  return (
    <Link href={href} aria-current={active ? "page" : undefined}
      className={`block rounded-md px-3 py-1.5 text-[13.5px] ${active ? "bg-sky-950 text-sky-200 font-semibold" : "text-slate-400 hover:text-slate-100 hover:bg-ink-800"}`}>
      {label}
    </Link>
  );
}

function NavGroup({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="pt-3 first:pt-1">
      <div className="px-3 pb-1 text-[12px] font-semibold uppercase tracking-wide text-slate-600">{title}</div>
      <div className="space-y-0.5">{children}</div>
    </div>
  );
}

/** A section heading that opens and closes its list of screens. The section holding the current screen is marked
 *  even when closed, so the sidebar always shows where you are with only the section names in view. */
function NavSection({ title, open, current, onToggle, children }: { title: string; open: boolean; current: boolean; onToggle: () => void; children: React.ReactNode }) {
  const id = `nav-${title.toLowerCase()}`;
  return (
    <div className="mt-1">
      <button type="button" aria-expanded={open} aria-controls={id} onClick={onToggle}
        className={`w-full flex items-center gap-2 rounded-md px-3 py-2 text-left text-[14.5px] font-semibold transition-colors
          ${current ? "text-slate-100 bg-ink-800" : "text-slate-300 hover:text-slate-100 hover:bg-ink-800"}`}>
        <span aria-hidden className={`h-4 w-1 rounded-full ${current ? "bg-accent" : "bg-transparent"}`} />
        <span className="flex-1">{title}</span>
        <svg aria-hidden viewBox="0 0 20 20" className={`h-4 w-4 text-slate-500 transition-transform ${open ? "rotate-90" : ""}`}>
          <path d="M7 5l6 5-6 5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open && <div id={id} className="ml-4 mt-0.5 mb-1 pl-2 border-l border-line space-y-0.5">{children}</div>}
    </div>
  );
}

function Switch({ on, onChange, label, hint }: { on: boolean; onChange: (v: boolean) => void; label: string; hint: string }) {
  return (
    <button role="switch" aria-checked={on} title={hint} onClick={() => onChange(!on)} className="flex items-center gap-2 text-[13px] text-slate-400 hover:text-slate-200">
      <span className={`relative inline-block h-[18px] w-8 rounded-full transition-colors ${on ? "bg-accent" : "bg-ink-500"}`}>
        <span className={`absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white shadow transition-all ${on ? "left-4" : "left-0.5"}`} />
      </span>
      {label}
    </button>
  );
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const { user, ready, clear } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();
  const path = usePathname();
  const params = useParams<{ caseId?: string }>();
  const [search, setSearch] = useState(false);
  const prefs = usePrefs();

  useEffect(() => { if (ready && !user) { queryClient.clear(); router.replace("/login"); } }, [ready, user, router, queryClient]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setSearch(true); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  // Sections start closed except the one holding the current screen; moving to a screen in a closed section (from
  // search, a link or a citation) opens it. Sections opened by hand stay open until closed by hand.
  const [openSections, setOpenSections] = useState<Set<string>>(new Set());
  const currentSection = currentSectionOf(path, params.caseId);
  useEffect(() => {
    if (currentSection) setOpenSections((s) => (s.has(currentSection) ? s : new Set(s).add(currentSection)));
  }, [currentSection]);
  const toggle = (t: string) => setOpenSections((s) => { const n = new Set(s); if (n.has(t)) n.delete(t); else n.add(t); return n; });

  const caseQ = useQuery({ queryKey: ["case", params.caseId], queryFn: () => api(`/cases/${params.caseId}`), enabled: !!user && !!params.caseId });

  if (!ready || !user) return <div className="p-6 text-slate-500">Loading session…</div>;
  const base = params.caseId ? `/cases/${params.caseId}` : "";
  async function logout() {
    try { await api("/auth/logout", { method: "POST" }); } catch { /* session may already have ended */ }
    queryClient.clear(); // shared workstations: nothing from this session stays in memory for the next person
    clear();
    router.replace("/login");
  }

  return (
    <div className="h-screen flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-ink-700 focus:p-2">Skip to content</a>
      <nav aria-label="Primary" className="w-60 shrink-0 border-r border-line bg-ink-900 flex flex-col overflow-y-auto">
        <Link href="/" className="flex items-center gap-2.5 px-4 h-14 border-b border-line shrink-0">
          <span aria-hidden className="inline-flex h-8 w-8 items-center justify-center rounded-md text-[13px] font-bold" style={{ background: "rgb(var(--accent-dim))", color: "rgb(var(--on-accent))" }}>SN</span>
          <span>
            <span className="block text-[11px] font-semibold tracking-[0.22em] text-slate-500 leading-none">SENTORIN</span>
            <span className="block text-[15px] font-semibold tracking-wide text-slate-100 leading-tight">NEXUS</span>
          </span>
        </Link>
        <div className="px-2 py-2">
          <NavGroup title="Workspace">
            <NavLink href="/" label="Command Center" active={path === "/"} />
            <NavLink href="/cases" label="Cases" active={path === "/cases"} />
          </NavGroup>
        </div>
        {params.caseId && (
          <div className="px-2 pb-2 border-t border-line">
            <div className="mx-1 mt-3 mb-1 rounded-md border border-line bg-ink-800 px-3 py-2">
              <div className="text-[12px] font-medium text-slate-500">Open case</div>
              <div className="font-semibold text-slate-100 truncate" title={caseQ.data?.title}>{caseQ.data?.case_number || "…"}</div>
              <div className="text-[13px] text-slate-500 line-clamp-2">{caseQ.data?.title}</div>
              {caseQ.data?.is_synthetic && <div className="mt-1"><Badge value="fictional" label="FICTIONAL DEMO DATA" t="amber" /></div>}
            </div>
            <div className="pt-1">
              {CASE_NAV.map(({ title, items }) => (
                <NavSection key={title} title={title} open={openSections.has(title)} current={currentSection === title} onToggle={() => toggle(title)}>
                  {items.map(([seg, label]) => {
                    const href = seg ? `${base}/${seg}` : base;
                    const clean = seg.split("?")[0];
                    const active = clean ? path.startsWith(`${base}/${clean}`) && (!seg.includes("?") || (typeof window !== "undefined" && window.location.search.includes(seg.split("?")[1]))) : path === base;
                    return <NavLink key={seg} href={href} label={label} active={active} />;
                  })}
                </NavSection>
              ))}
            </div>
          </div>
        )}
        <div className="px-2 py-2 border-t border-line mt-auto">
          <NavGroup title="Administration">
            {can(user, "user.manage") && <NavLink href="/team" label="Team Management" active={path === "/team"} />}
            {can(user, "audit.read") && <NavLink href="/audit" label="Audit Logs" active={path === "/audit"} />}
            {can(user, "system.admin") && <NavLink href="/admin" label="System Administration" active={path === "/admin"} />}
            <NavLink href="/settings" label="Settings" active={path === "/settings"} />
          </NavGroup>
        </div>
      </nav>
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-14 shrink-0 border-b border-line bg-ink-900 flex items-center gap-4 px-5">
          <button className="input max-w-md text-left !text-slate-500 flex justify-between items-center" onClick={() => setSearch(true)} aria-keyshortcuts="Control+K">
            <span>Search evidence, findings, cases…</span>
            <kbd className="mono text-[12px] border border-line rounded px-1.5">Ctrl K</kbd>
          </button>
          <div className="ml-auto flex items-center gap-4">
            <UploadTray />
            <Switch on={prefs.technical} onChange={prefs.setTechnical} label="Technical detail" hint="Show file fingerprints, analysis methods and model versions" />
            <Switch on={prefs.theme === "dark"} onChange={(v) => prefs.setTheme(v ? "dark" : "light")} label="Dark" hint="Switch between light and dark appearance" />
            <span className="h-6 w-px bg-line" aria-hidden />
            <span className="text-right leading-tight">
              <span className="block text-[13px] font-medium text-slate-200">{user.full_name}</span>
              <span className="block text-[12px] text-slate-500 capitalize">{user.role}</span>
            </span>
            <button className="btn" onClick={logout}>Sign out</button>
          </div>
        </header>
        <Guide />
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
          <div className="text-[12px] text-slate-500">Searched {d.searched_cases} case(s) you are a member of. Each case is searched separately.</div>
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

/** The sidebar section that holds the screen at `path`. */
function currentSectionOf(path: string, caseId?: string): string | undefined {
  if (!caseId) return undefined;
  const base = `/cases/${caseId}`;
  if (path === base) return CASE_NAV[0].title;
  const seg = path.slice(base.length + 1).split("/")[0];
  return CASE_NAV.find((s) => s.items.some(([item]) => item.split("?")[0] === seg))?.title;
}
