"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiBlob } from "@/lib/api";
import { can, useAuth } from "@/lib/store";
import { ErrorNote } from "./ui";

type Box = { x: number; y: number; w: number; h: number };
type ServerOp = "none" | "channel:r" | "channel:g" | "channel:b" | "edges" | "equalize";

function Histogram({ evidenceId }: { evidenceId: string }) {
  const h = useQuery({ queryKey: ["hist", evidenceId], queryFn: () => api(`/evidence/${evidenceId}/histogram`) });
  if (!h.data) return <div className="text-slate-600 text-[12px] px-3 py-2">Computing histogram…</div>;
  const max = Math.max(...h.data.r.slice(1, 255), ...h.data.g.slice(1, 255), ...h.data.b.slice(1, 255), 1);
  const path = (v: number[]) => v.map((n, i) => `${i === 0 ? "M" : "L"}${i},${60 - Math.min(60, (n / max) * 60)}`).join(" ");
  return (
    <svg viewBox="0 0 255 60" className="w-full h-16" role="img" aria-label="RGB histogram of the original image" preserveAspectRatio="none">
      <path d={path(h.data.r)} fill="none" stroke="#f87171" strokeWidth="0.8" />
      <path d={path(h.data.g)} fill="none" stroke="#4ade80" strokeWidth="0.8" />
      <path d={path(h.data.b)} fill="none" stroke="#60a5fa" strokeWidth="0.8" />
    </svg>
  );
}

export default function ImageExaminer({ ev, compareWith }: { ev: any; compareWith?: string }) {
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const exif = ev.metadata.find((m: any) => m.source === "exif")?.data;
  const nat = { w: exif?.width || 1, h: exif?.height || 1 };
  const wrap = useRef<HTMLDivElement>(null);
  const [orig, setOrig] = useState<string>();
  const [derived, setDerived] = useState<string>();
  const [view, setView] = useState({ s: 1, x: 0, y: 0 });
  const [brightness, setBrightness] = useState(100);
  const [contrast, setContrast] = useState(100);
  const [gray, setGray] = useState(false);
  const [invert, setInvert] = useState(false);
  const [op, setOp] = useState<ServerOp>("none");
  const [show, setShow] = useState({ objects: true, ocr: true, manual: true });
  const [split, setSplit] = useState(false);
  const [sel, setSel] = useState<Box | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState<unknown>(null);
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; start?: { x: number; y: number } } | null>(null);

  useEffect(() => {
    let u: string | undefined;
    apiBlob(`/evidence/${ev.id}/full`).then((r) => { u = r.url; setOrig(r.url); }).catch(setError);
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [ev.id]);

  const fit = useCallback(() => {
    const el = wrap.current;
    if (!el) return;
    const s = Math.min(el.clientWidth / nat.w, el.clientHeight / nat.h);
    setView({ s, x: (el.clientWidth - nat.w * s) / 2, y: (el.clientHeight - nat.h * s) / 2 });
  }, [nat.w, nat.h]);
  useEffect(() => { fit(); }, [fit, orig]);

  const serverParams = (o: ServerOp) => (o.startsWith("channel:") ? { op: "channel", params: { channel: o.split(":")[1] } } : { op: o, params: {} });
  useEffect(() => {
    let u: string | undefined;
    setDerived(undefined);
    if (op !== "none") apiBlob(`/evidence/${ev.id}/enhance`, { body: { ...serverParams(op), save: false } }).then((r) => { u = r.url; setDerived(r.url); }).catch(setError);
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [op, ev.id]);

  function zoom(factor: number, cx?: number, cy?: number) {
    const el = wrap.current!;
    const px = cx ?? el.clientWidth / 2;
    const py = cy ?? el.clientHeight / 2;
    setView((v) => {
      const s = Math.max(0.05, Math.min(32, v.s * factor));
      return { s, x: px - ((px - v.x) / v.s) * s, y: py - ((py - v.y) / v.s) * s };
    });
  }
  const toImage = (clientX: number, clientY: number) => {
    const r = wrap.current!.getBoundingClientRect();
    return { x: Math.round((clientX - r.left - view.x) / view.s), y: Math.round((clientY - r.top - view.y) / view.s) };
  };
  function onDown(e: React.PointerEvent) {
    (e.target as Element).setPointerCapture?.(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, start: selecting ? toImage(e.clientX, e.clientY) : undefined };
  }
  function onMove(e: React.PointerEvent) {
    const d = drag.current;
    if (!d) return;
    if (d.start) {
      const p = toImage(e.clientX, e.clientY);
      const x = Math.max(0, Math.min(d.start.x, p.x)), y = Math.max(0, Math.min(d.start.y, p.y));
      setSel({ x, y, w: Math.min(nat.w - x, Math.abs(p.x - d.start.x)), h: Math.min(nat.h - y, Math.abs(p.y - d.start.y)) });
    } else setView((v) => ({ ...v, x: d.vx + e.clientX - d.x, y: d.vy + e.clientY - d.y }));
  }

  async function saveDerived(body: any, what: string) {
    setError(null);
    try {
      const r = await apiBlob(`/evidence/${ev.id}/enhance`, { body: { ...body, save: true } });
      setMsg(`${what} saved as a derived artifact (SHA-256 ${r.headers.get("x-derived-sha256")?.slice(0, 16)}…). The original is unchanged.`);
      qc.invalidateQueries({ queryKey: ["evidence", ev.id] });
    } catch (e) { setError(e); }
  }
  async function annotate() {
    if (!sel) return;
    setError(null);
    try {
      await api(`/evidence/${ev.id}/regions`, { body: { ...sel, text: note } });
      setNote(""); setSel(null); setSelecting(false);
      qc.invalidateQueries({ queryKey: ["evidence", ev.id] });
    } catch (e) { setError(e); }
  }

  const css = `brightness(${brightness}%) contrast(${contrast}%) grayscale(${gray ? 1 : 0}) invert(${invert ? 1 : 0})`;
  const modified = brightness !== 100 || contrast !== 100 || gray || invert || op !== "none";
  const boxes: { b: Box; label: string; cls: string }[] = [
    ...(show.objects ? ev.objects.filter((o: any) => !o.frame_id).map((o: any) => ({ b: o, label: `${o.label} ${o.score.toFixed(2)}`, cls: "border-cyan-400 text-cyan-200" })) : []),
    ...(show.ocr ? ev.regions.filter((r: any) => r.kind === "ocr" && !r.frame_id).map((r: any) => ({ b: r, label: r.text, cls: "border-emerald-400 text-emerald-200" })) : []),
    ...(show.manual ? ev.regions.filter((r: any) => r.kind === "manual").map((r: any) => ({ b: r, label: r.text || "annotation", cls: "border-amber-400 text-amber-200" })) : []),
  ];

  const layer = (src: string | undefined, filtered: boolean, label: string) => (
    <div key={label + String(filtered)} className="relative flex-1 min-w-0 overflow-hidden bg-black border border-line rounded">
      <div className="absolute left-1 top-1 z-10 text-[11px] bg-black/70 px-1.5 py-0.5 rounded text-slate-300">{label}</div>
      <div style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.s})`, transformOrigin: "0 0", width: nat.w, height: nat.h, position: "absolute" }}>
        {src && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={src} alt={label} draggable={false} width={nat.w} height={nat.h} style={{ filter: filtered ? css : undefined, imageRendering: view.s > 3 ? "pixelated" : "auto", maxWidth: "none" }} />
        )}
        {boxes.map((o, i) => (
          <div key={i} className={`absolute border ${o.cls}`} style={{ left: o.b.x, top: o.b.y, width: o.b.w, height: o.b.h, borderWidth: Math.max(1, 1.5 / view.s) }}>
            <span className="absolute left-0 bg-black/75 whitespace-nowrap px-0.5" style={{ fontSize: 11 / view.s, top: -15 / view.s, lineHeight: `${14 / view.s}px` }}>{o.label}</span>
          </div>
        ))}
        {sel && <div className="absolute border-amber-300 bg-amber-300/10" style={{ left: sel.x, top: sel.y, width: sel.w, height: sel.h, borderWidth: 2 / view.s, borderStyle: "dashed" }} />}
      </div>
    </div>
  );

  return (
    <div className="flex h-full min-h-[540px]">
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="flex flex-wrap items-center gap-1.5 px-2 py-1.5 border-b border-line">
          <button className="btn" onClick={() => zoom(1.25)} aria-label="Zoom in">Zoom +</button>
          <button className="btn" onClick={() => zoom(0.8)} aria-label="Zoom out">Zoom −</button>
          <button className="btn" onClick={fit}>Fit</button>
          <button className="btn" onClick={() => { const el = wrap.current!; setView({ s: 1, x: (el.clientWidth - nat.w) / 2, y: (el.clientHeight - nat.h) / 2 }); }}>1:1</button>
          <span className="mono text-slate-500 w-14">{(view.s * 100).toFixed(0)}%</span>
          <button className={selecting ? "btn-primary" : "btn"} aria-pressed={selecting} onClick={() => { setSelecting(!selecting); setSel(null); }}>Select region</button>
          <button className={split ? "btn-primary" : "btn"} aria-pressed={split} onClick={() => setSplit(!split)}>Original vs derived</button>
          <span className="ml-auto text-[12px] text-slate-500">{nat.w}×{nat.h}px · coordinates are original pixels</span>
        </div>
        <div ref={wrap} className={`flex-1 flex gap-1 p-1 touch-none ${selecting ? "cursor-crosshair" : "cursor-grab"}`}
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={() => (drag.current = null)} onPointerLeave={() => (drag.current = null)}
          onWheel={(e) => { const r = wrap.current!.getBoundingClientRect(); zoom(e.deltaY < 0 ? 1.15 : 0.87, e.clientX - r.left, e.clientY - r.top); }}>
          {split && layer(orig, false, "Original (unmodified pixels)")}
          {layer(op !== "none" ? derived : orig, true, modified ? "Derived view (adjustments applied)" : "Original (unmodified pixels) ")}
        </div>
        {sel && sel.w > 2 && (
          <div className="flex flex-wrap items-center gap-2 px-2 py-1.5 border-t border-line">
            <span className="mono text-amber-200">region {sel.x},{sel.y} {sel.w}×{sel.h}</span>
            {can(user, "evidence.annotate") && <>
              <input className="input max-w-xs" placeholder="Annotation text" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Annotation text" />
              <button className="btn-primary" onClick={annotate}>Save annotation</button>
              <button className="btn" onClick={() => saveDerived({ op: "crop", params: sel }, "Crop")}>Save crop as derived</button>
            </>}
            <button className="btn" onClick={() => setSel(null)}>Clear</button>
          </div>
        )}
        {(msg || !!error) && <div className="px-2 py-1.5 border-t border-line">{msg && <div className="text-emerald-300">{msg}</div>}<ErrorNote error={error} /></div>}
      </div>
      <aside className="w-64 shrink-0 border-l border-line overflow-auto" aria-label="Examination controls">
        <div className="panel-h">Adjustments (non-destructive)</div>
        <div className="p-3 space-y-2.5">
          <label className="block"><span className="label">Brightness {brightness}%</span><input type="range" min={20} max={300} value={brightness} onChange={(e) => setBrightness(+e.target.value)} className="w-full" /></label>
          <label className="block"><span className="label">Contrast {contrast}%</span><input type="range" min={20} max={300} value={contrast} onChange={(e) => setContrast(+e.target.value)} className="w-full" /></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={gray} onChange={(e) => setGray(e.target.checked)} /> Grayscale</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={invert} onChange={(e) => setInvert(e.target.checked)} /> Invert</label>
          <label className="block"><span className="label">Server-computed view</span>
            <select className="input" value={op} onChange={(e) => setOp(e.target.value as ServerOp)}>
              <option value="none">None</option><option value="channel:r">Red channel</option><option value="channel:g">Green channel</option>
              <option value="channel:b">Blue channel</option><option value="edges">Edge visualization (Canny)</option><option value="equalize">Local contrast (CLAHE)</option>
            </select>
          </label>
          <div className="flex flex-wrap gap-1.5">
            <button className="btn" onClick={() => { setBrightness(100); setContrast(100); setGray(false); setInvert(false); setOp("none"); }}>Reset</button>
            {can(user, "evidence.annotate") && (
              <button className="btn" disabled={!modified} onClick={() => op !== "none" ? saveDerived(serverParams(op), "Server view")
                : gray ? saveDerived({ op: "grayscale", params: {} }, "Grayscale") : invert ? saveDerived({ op: "invert", params: {} }, "Inverted view")
                : saveDerived({ op: "brightness_contrast", params: { contrast: contrast / 100, brightness: Math.round((brightness - 100) * 1.275) } }, "Brightness/contrast")}>
                Save as derived
              </button>
            )}
          </div>
          <p className="text-[12px] text-slate-500">Adjustments change the view only. Saved results are separate derived artifacts with recorded parameters. No generative enhancement is available.</p>
        </div>
        <div className="panel-h">Overlays</div>
        <div className="p-3 space-y-1">
          <label className="flex items-center gap-2"><input type="checkbox" checked={show.objects} onChange={(e) => setShow({ ...show, objects: e.target.checked })} /><span className="text-cyan-300">Detected objects</span> ({ev.objects.filter((o: any) => !o.frame_id).length})</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={show.ocr} onChange={(e) => setShow({ ...show, ocr: e.target.checked })} /><span className="text-emerald-300">Text read (OCR)</span> ({ev.regions.filter((r: any) => r.kind === "ocr").length})</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={show.manual} onChange={(e) => setShow({ ...show, manual: e.target.checked })} /><span className="text-amber-300">Annotations</span> ({ev.regions.filter((r: any) => r.kind === "manual").length})</label>
          <p className="text-[12px] text-slate-500">Scores are raw engine scores, not probabilities.</p>
        </div>
        <div className="panel-h">Histogram (original)</div>
        <Histogram evidenceId={ev.id} />
      </aside>
    </div>
  );
}
