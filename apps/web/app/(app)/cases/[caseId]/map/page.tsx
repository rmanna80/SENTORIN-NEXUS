"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useUi } from "@/lib/store";
import { Badge, ClassBadge, Empty, Loading, Panel } from "@/components/ui";

/** Offline map workspace. No basemap tiles are bundled and nothing is fetched from the internet,
    so points are plotted on a plain latitude/longitude grid with a scale bar. */
export default function MapPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const open = useUi((s) => s.openSource);
  const [source, setSource] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const q = useQuery({ queryKey: ["geo", caseId], queryFn: () => api("/geo", { params: { case_id: caseId } }) });
  if (q.isLoading) return <Loading />;
  const pts = (q.data?.points || []).filter((p: any) => !source || p.source === source);
  const W = 800, H = 480, pad = 40;
  let view: any = null;
  if (pts.length) {
    const lats = pts.map((p: any) => p.lat), lons = pts.map((p: any) => p.lon);
    const midLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const k = Math.cos((midLat * Math.PI) / 180);
    const spanLat = Math.max(0.002, Math.max(...lats) - Math.min(...lats)) * 1.3, spanLon = Math.max(0.002 / k, Math.max(...lons) - Math.min(...lons)) * 1.3;
    const scale = Math.min((W - 2 * pad) / (spanLon * k), (H - 2 * pad) / spanLat);
    const cLat = midLat, cLon = (Math.min(...lons) + Math.max(...lons)) / 2;
    const metersPerPx = 111320 / scale;
    const bar = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 50000, 100000].find((m) => m / metersPerPx > 60) || 100000;
    view = { x: (lon: number) => W / 2 + (lon - cLon) * k * scale, y: (lat: number) => H / 2 - (lat - cLat) * scale, bar, barPx: bar / metersPerPx, cLat, cLon, scale, k };
  }
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Evidence Map</h1>
        <select className="input w-56" value={source} onChange={(e) => setSource(e.target.value)} aria-label="Location source filter"><option value="">All documented locations</option><option value="exif-gps">Photo GPS metadata</option><option value="document-text">Coordinates written in documents</option></select>
      </div>
      <p className="text-[12px] text-slate-500 max-w-3xl">Only locations already documented in this case’s evidence are shown. Addresses are listed as written and are not geocoded. No movement, route or private address is inferred. No basemap is shown because no map tiles are stored locally.</p>
      <Panel title={`Documented positions (${pts.length})`}>
        {!pts.length ? <Empty>No coordinates are documented in this case’s evidence.</Empty> : (
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full bg-ink-950" role="img" aria-label="Plot of documented coordinates; see the table below for the same data">
            {[0.25, 0.5, 0.75].map((f) => <g key={f}><line x1={W * f} y1={0} x2={W * f} y2={H} style={{ stroke: "rgb(var(--line))" }} /><line x1={0} y1={H * f} x2={W} y2={H * f} style={{ stroke: "rgb(var(--line))" }} />
              <text x={W * f + 3} y={H - 4} fontSize="9" fill="#475569">{(view.cLon + ((W * f - W / 2) / (view.k * view.scale))).toFixed(4)}°</text>
              <text x={3} y={H * f - 3} fontSize="9" fill="#475569">{(view.cLat - ((H * f - H / 2) / view.scale)).toFixed(4)}°</text></g>)}
            {pts.map((p: any, i: number) => (
              <g key={i} onClick={() => setSel(i)} className="cursor-pointer">
                <circle cx={view.x(p.lon)} cy={view.y(p.lat)} r={sel === i ? 14 : 10} fill={p.source === "exif-gps" ? "#38bdf8" : "#a78bfa"} fillOpacity="0.15" stroke={p.source === "exif-gps" ? "#38bdf8" : "#a78bfa"} strokeDasharray="3 2" />
                <circle cx={view.x(p.lon)} cy={view.y(p.lat)} r="3" fill={p.source === "exif-gps" ? "#38bdf8" : "#a78bfa"} />
                <text x={view.x(p.lon) + 8} y={view.y(p.lat) - 8} fontSize="10" fill="#cbd5e1">{p.evidence_number}</text>
              </g>))}
            <line x1={W - 20 - view.barPx} y1={20} x2={W - 20} y2={20} stroke="#94a3b8" strokeWidth="2" /><text x={W - 20} y={34} fontSize="10" textAnchor="end" fill="#94a3b8">{view.bar >= 1000 ? `${view.bar / 1000} km` : `${view.bar} m`}</text>
            <text x={8} y={14} fontSize="10" fill="#64748b">dashed ring = position uncertainty not recorded (not to scale)</text>
          </svg>)}
        {pts.length > 0 && <table className="w-full"><thead><tr><th className="th">Evidence</th><th className="th">Latitude</th><th className="th">Longitude</th><th className="th">Source</th><th className="th">Classification</th><th className="th">Uncertainty</th></tr></thead>
          <tbody>{pts.map((p: any, i: number) => (
            <tr key={i} className={`hover:bg-ink-800 cursor-pointer ${sel === i ? "bg-ink-700" : ""}`} onClick={() => { setSel(i); open({ evidence_id: p.evidence_id, evidence_number: p.evidence_number, filename: p.filename, passage_id: p.passage_id, quote: p.text, locator: p.passage_id ? {} : { metadata: "exif.gps" } }); }}>
              <td className="td mono text-sky-300">{p.evidence_number}</td><td className="td mono">{p.lat.toFixed(6)}</td><td className="td mono">{p.lon.toFixed(6)}</td><td className="td"><Badge value={p.source} t="slate" /></td><td className="td"><ClassBadge value={p.classification} /></td><td className="td text-slate-500">{p.uncertainty}</td></tr>))}</tbody></table>}
      </Panel>
      <Panel title={`Addresses as written in documents (${q.data.addresses.length})`}>
        {!q.data.addresses.length ? <Empty>No street addresses were found in document text.</Empty> : q.data.addresses.map((a: any, i: number) => (
          <button key={i} className="flex w-full justify-between gap-3 text-left px-3 py-1.5 border-b border-line/60 hover:bg-ink-800" onClick={() => open({ evidence_id: a.evidence_id, evidence_number: a.evidence_number, passage_id: a.passage_id, quote: a.text })}>
            <span><span className="mono text-sky-300">{a.evidence_number}</span> <span className="text-slate-200">{a.text}</span></span><span className="text-[12px] text-slate-500">{a.uncertainty}</span></button>))}
      </Panel>
    </div>
  );
}
