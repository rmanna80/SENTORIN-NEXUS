"use client";
import { useEffect, useState, type ReactNode } from "react";
import { apiBlob, ApiError } from "@/lib/api";
import { CLASS_LABEL, tone, titleize } from "@/lib/format";
import { useUi, type Citation } from "@/lib/store";

const TONES = {
  green: "border-emerald-800 bg-emerald-950/50 text-emerald-300",
  amber: "border-amber-800 bg-amber-950/40 text-amber-300",
  red: "border-red-800 bg-red-950/50 text-red-300",
  cyan: "border-cyan-800 bg-cyan-950/40 text-cyan-300",
  slate: "border-line bg-ink-800 text-slate-400",
};

export function Badge({ value, label, t }: { value: string; label?: string; t?: keyof typeof TONES }) {
  return <span className={`inline-block rounded border px-1.5 py-px text-[10.5px] font-medium whitespace-nowrap ${TONES[t || tone(value)]}`}>{label || titleize(value)}</span>;
}

export function ClassBadge({ value }: { value: string }) {
  return <Badge value={value} label={CLASS_LABEL[value] || titleize(value)} />;
}

export function Panel({ title, actions, children, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      {title !== undefined && (
        <header className="panel-h">
          <span>{title}</span>
          <span className="flex items-center gap-1.5 normal-case tracking-normal">{actions}</span>
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, t }: { label: string; value: ReactNode; sub?: ReactNode; t?: keyof typeof TONES }) {
  const color = t === "amber" ? "text-amber-300" : t === "green" ? "text-emerald-300" : t === "red" ? "text-red-300" : "text-slate-100";
  return (
    <div className="panel px-3 py-2.5">
      <div className="text-[10.5px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`text-2xl font-semibold tabular-nums ${color}`}>{value}</div>
      {sub && <div className="text-[11px] text-slate-500">{sub}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-3 py-8 text-center text-slate-500">{children}</div>;
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as ApiError;
  return (
    <div role="alert" className="rounded border border-red-900 bg-red-950/40 px-3 py-2 text-red-200">
      {e.status === 403 ? "You do not have permission for this. " : ""}
      {e.message || "Request failed"}
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <div className="px-3 py-6 text-slate-500" aria-busy="true">{what}…</div>;
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 p-6 overflow-auto" role="dialog" aria-modal="true" aria-label={title} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`panel w-full ${wide ? "max-w-5xl" : "max-w-xl"} mt-10 shadow-2xl`}>
        <header className="panel-h">
          <span>{title}</span>
          <button className="btn" onClick={onClose} aria-label="Close dialog">Close</button>
        </header>
        <div className="p-4">{children}</div>
      </div>
    </div>
  );
}

/** Image fetched with the session token (no credentials in URLs). */
export function AuthImage({ path, alt, className, onLoadSize }: { path: string; alt: string; className?: string; onLoadSize?: (w: number, h: number) => void }) {
  const [src, setSrc] = useState<string>();
  const [err, setErr] = useState<string>();
  useEffect(() => {
    let revoke: string | undefined;
    let alive = true;
    setSrc(undefined);
    setErr(undefined);
    apiBlob(path)
      .then(({ url }) => { revoke = url; if (alive) setSrc(url); })
      .catch((e) => alive && setErr(e.message));
    return () => { alive = false; if (revoke) URL.revokeObjectURL(revoke); };
  }, [path]);
  if (err) return <div className="text-slate-500 text-xs p-2">Not available: {err}</div>;
  if (!src) return <div className="text-slate-600 text-xs p-2">Loading image…</div>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} className={className} onLoad={(e) => onLoadSize?.(e.currentTarget.naturalWidth, e.currentTarget.naturalHeight)} />;
}

export function describeLocator(c: Citation): string {
  const l = c.locator || {};
  const parts: string[] = [];
  if (l.page != null) parts.push(`p.${l.page}`);
  if (l.row != null) parts.push(`row ${l.row}`);
  if (l.bbox) parts.push(`region ${l.bbox.x},${l.bbox.y} ${l.bbox.w}×${l.bbox.h}`);
  if (l.regions?.length) parts.push(`${l.regions.length} region(s)`);
  if (l.frame_index != null) parts.push(`frame ${l.frame_index}`);
  if (l.t_start != null) parts.push(`${Number(l.t_start).toFixed(1)}s`);
  if (l.metadata) parts.push(String(l.metadata));
  if (l.record) parts.push("record");
  return parts.join(" · ");
}

/** A citation chip. Clicking opens the exact page / image region / transcript segment in the source preview. */
export function Cite({ c }: { c: Citation }) {
  const open = useUi((s) => s.openSource);
  const loc = describeLocator(c);
  return (
    <button onClick={() => open(c)} title={c.quote || c.filename || "Open source"}
      className="inline-flex items-center gap-1 rounded border border-accent-dim/60 bg-accent-dim/15 px-1.5 py-px text-[11px] text-sky-200 hover:bg-accent-dim/35 mono">
      {c.n != null && <span className="text-sky-400">[{c.n}]</span>}
      <span>{c.evidence_number || "source"}</span>
      {loc && <span className="text-sky-300/70">{loc}</span>}
    </button>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
    </label>
  );
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 px-3 py-2">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500 whitespace-nowrap">{k}</dt>
          <dd className="text-slate-200 break-all">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: [T, string][] }) {
  return (
    <div role="tablist" className="flex gap-1 border-b border-line px-2">
      {items.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)}
          className={`px-2.5 py-1.5 text-xs border-b-2 -mb-px ${value === k ? "border-accent text-sky-200" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
          {label}
        </button>
      ))}
    </div>
  );
}
