"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, apiBlob } from "@/lib/api";
import { fmtSeconds } from "@/lib/format";
import { useUi, type Citation } from "@/lib/store";
import { AuthImage, Badge, describeLocator, ErrorNote, Loading } from "./ui";

type Box = { x: number; y: number; w: number; h: number };

/** Draws the cited image with its cited region(s) outlined, in original pixel coordinates. */
export function RegionImage({ path, natural, boxes, label }: { path: string; natural?: { w: number; h: number }; boxes: Box[]; label: string }) {
  const [shown, setShown] = useState<{ w: number; h: number }>();
  const nat = natural || shown;
  return (
    <div className="relative inline-block max-w-full">
      <AuthImage path={path} alt={label} className="max-w-full h-auto block" onLoadSize={(w, h) => setShown({ w, h })} />
      {nat && boxes.map((b, i) => (
        <div key={i} aria-hidden className="absolute border-2 border-amber-400 bg-amber-400/10 pointer-events-none"
          style={{ left: `${(b.x / nat.w) * 100}%`, top: `${(b.y / nat.h) * 100}%`, width: `${(b.w / nat.w) * 100}%`, height: `${(b.h / nat.h) * 100}%` }} />
      ))}
    </div>
  );
}

function highlight(text: string, quote?: string) {
  if (!quote) return text;
  const norm = (s: string) => s.replace(/\s+/g, " ").trim();
  const i = norm(text).toLowerCase().indexOf(norm(quote).toLowerCase());
  if (i < 0) return text;
  const t = norm(text);
  return (<>{t.slice(0, i)}<mark>{t.slice(i, i + norm(quote).length)}</mark>{t.slice(i + norm(quote).length)}</>);
}

export default function SourcePreview({ caseId }: { caseId: string }) {
  const { source: c, closeSource } = useUi();
  if (!c) return <div className="p-4 text-slate-500">Select a citation to open the exact page, image region, transcript segment or video frame it refers to.</div>;
  return <Inner key={`${c.evidence_id}:${c.passage_id}:${JSON.stringify(c.locator)}`} c={c} caseId={caseId} onClose={closeSource} />;
}

function Inner({ c, caseId, onClose }: { c: Citation; caseId: string; onClose: () => void }) {
  const ev = useQuery({ queryKey: ["evidence", c.evidence_id], queryFn: () => api(`/evidence/${c.evidence_id}`) });
  const loc = c.locator || {};
  if (ev.isLoading) return <Loading what="Opening source" />;
  if (ev.error) return <div className="p-3"><ErrorNote error={ev.error} /></div>;
  const e = ev.data;
  const exif = e.metadata.find((m: any) => m.source === "exif")?.data;
  const boxes: Box[] = [...(loc.bbox ? [loc.bbox] : []), ...(loc.regions || [])];
  return (
    <div className="flex flex-col h-full">
      <div className="px-3 py-2 border-b border-line flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="mono text-sky-300">{e.evidence_number} <span className="text-slate-400">{e.original_filename}</span></div>
          <div className="text-[12px] text-slate-500">{describeLocator(c) || "whole item"}{c.extraction_method ? ` · ${c.extraction_method}` : ""}</div>
          <div className="tech mono text-[11.5px] text-slate-600 truncate" title={e.sha256}>SHA-256 {e.sha256}</div>
        </div>
        <div className="flex gap-1 shrink-0">
          <Link className="btn" href={`/cases/${caseId}/evidence/${e.id}`}>Open item</Link>
          <button className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
      <div className="flex-1 overflow-auto p-3 space-y-3">
        {c.quote && <blockquote className="border-l-2 border-amber-500/70 pl-2 text-slate-200">“{c.quote}”</blockquote>}
        {e.status === "quarantined" && <Badge value="quarantined" />}
        {e.kind === "image" && <RegionImage path={`/evidence/${e.id}/view`} natural={exif ? { w: exif.width, h: exif.height } : undefined} boxes={boxes} label={`${e.evidence_number} with cited region`} />}
        {(e.kind === "document" || e.kind === "data") && <DocSource evidenceId={e.id} c={c} />}
        {e.kind === "video" && loc.frame_id && <RegionImage path={`/evidence/${e.id}/frames/${loc.frame_id}/image`} boxes={boxes} label="cited video frame" />}
        {(e.kind === "audio" || e.kind === "video") && loc.t_start != null && <MediaAt evidenceId={e.id} kind={e.kind} t={Number(loc.t_start)} />}
        {loc.metadata && <pre className="mono text-[12px] bg-ink-900 border border-line rounded p-2 overflow-auto">{JSON.stringify(e.metadata, null, 1)}</pre>}
      </div>
    </div>
  );
}

function DocSource({ evidenceId, c }: { evidenceId: string; c: Citation }) {
  const pages = useQuery({ queryKey: ["pages", evidenceId], queryFn: () => api(`/evidence/${evidenceId}/pages`) });
  const ref = useRef<HTMLDivElement>(null);
  const page = c.locator?.page;
  useEffect(() => { ref.current?.querySelector("[data-cited=true]")?.scrollIntoView({ block: "center" }); }, [pages.data]);
  if (pages.isLoading) return <Loading />;
  const pg = pages.data?.items.find((p: any) => p.page_number === page) || pages.data?.items[0];
  if (!pg) return <div className="text-slate-500">No extracted text for this item.</div>;
  return (
    <div ref={ref}>
      <div className="text-[12px] text-slate-500 mb-1">Page {pg.page_number} · {pg.extraction_method}</div>
      <div className="bg-ink-900 border border-line rounded p-2 space-y-2">
        {pg.passages.map((p: any) => {
          const cited = p.id === c.passage_id || (!c.passage_id && c.quote && p.text.includes(c.quote));
          return <p key={p.id} data-cited={cited} className={cited ? "bg-amber-500/10 outline outline-1 outline-amber-500/40 rounded px-1" : "text-slate-400"}>{cited ? highlight(p.text, c.quote) : p.text}</p>;
        })}
      </div>
    </div>
  );
}

function MediaAt({ evidenceId, kind, t }: { evidenceId: string; kind: string; t: number }) {
  const [src, setSrc] = useState<string>();
  const ref = useRef<HTMLMediaElement>(null);
  useEffect(() => {
    let u: string | undefined;
    apiBlob(`/evidence/${evidenceId}/view`).then((r) => { u = r.url; setSrc(r.url); }).catch(() => undefined);
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [evidenceId]);
  useEffect(() => { if (src && ref.current) ref.current.currentTime = t; }, [src, t]);
  if (!src) return <div className="text-slate-500">Loading media…</div>;
  return (
    <div>
      <div className="text-[12px] text-slate-500 mb-1">Positioned at {fmtSeconds(t)}</div>
      {kind === "video" ? <video ref={ref as any} src={src} controls className="max-w-full" /> : <audio ref={ref as any} src={src} controls className="w-full" />}
    </div>
  );
}
