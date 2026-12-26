"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiBlob, download } from "@/lib/api";
import { fmtBytes, fmtSeconds, fmtTime } from "@/lib/format";
import { can, useAuth, useUi } from "@/lib/store";
import ImageExaminer from "@/components/ImageExaminer";
import InterviewRecord from "@/components/InterviewRecord";
import { RegionImage } from "@/components/SourcePreview";
import { AuthImage, Badge, ClassBadge, Empty, ErrorNote, KV, Loading, Panel, Tabs } from "@/components/ui";

function DocumentViewer({ ev }: { ev: any }) {
  const pages = useQuery({ queryKey: ["pages", ev.id], queryFn: () => api(`/evidence/${ev.id}/pages`) });
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<"text" | "image">("text");
  const src = useUi((s) => s.source);
  useEffect(() => { if (src && src.evidence_id === ev.id && src.locator?.page) setPage(src.locator.page); }, [src, ev.id]);
  if (pages.isLoading) return <Loading />;
  const items = pages.data?.items || [];
  if (!items.length) return <Empty>No text was extracted from this item.</Empty>;
  const pg = items.find((p: any) => p.page_number === page) || items[0];
  return (
    <div>
      <div className="flex items-center gap-2 px-3 py-2 border-b border-line">
        <button className="btn" disabled={pg.page_number <= 1} onClick={() => setPage(pg.page_number - 1)}>Previous</button>
        <span className="mono">page {pg.page_number} / {items.length}</span>
        <button className="btn" disabled={pg.page_number >= items.length} onClick={() => setPage(pg.page_number + 1)}>Next</button>
        <span className="tech text-[12px] text-slate-500">extracted by {pg.extraction_method}</span>
        {pages.data.renderable && <div className="ml-auto flex gap-1"><button className={mode === "text" ? "btn-primary" : "btn"} onClick={() => setMode("text")}>Extracted text</button><button className={mode === "image" ? "btn-primary" : "btn"} onClick={() => setMode("image")}>Page image</button></div>}
      </div>
      {mode === "image" ? <div className="p-3 bg-ink-900"><AuthImage path={`/evidence/${ev.id}/pages/${pg.page_number}/image`} alt={`Page ${pg.page_number} rendered as an image`} className="max-w-full border border-line" /><p className="text-[12px] text-slate-500 mt-1">Rendered on the server; the original file is never opened by the browser.</p></div> : (
        <div className="p-3 space-y-2">
          {pg.passages.map((p: any) => (
            <p key={p.id} id={p.id} className={`whitespace-pre-wrap ${src?.passage_id === p.id ? "bg-amber-500/10 outline outline-1 outline-amber-500/40 rounded px-1" : "text-slate-300"}`}>
              {p.locator?.instruction_like_text && <Badge value="x" label="instruction-like text: treated as data" t="amber" />} {p.text}
            </p>))}
          {pg.tables.map((t: any, i: number) => (
            <div key={i} className="overflow-auto border border-line rounded">
              <table className="w-full"><thead><tr>{t.columns.map((c: string, j: number) => <th key={j} className="th">{c}</th>)}</tr></thead>
                <tbody>{t.rows.slice(0, 200).map((r: string[], j: number) => <tr key={j}>{r.map((c, k) => <td key={k} className="td mono">{c}</td>)}</tr>)}</tbody></table>
            </div>))}
        </div>)}
    </div>
  );
}

function MediaViewer({ ev }: { ev: any }) {
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [src, setSrc] = useState<string>();
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [frame, setFrame] = useState<any>(null);
  const [bookmarks, setBookmarks] = useState<number[]>([]);
  const media = useRef<HTMLMediaElement>(null);
  const tr = useQuery({ queryKey: ["transcript", ev.id], queryFn: () => api(`/evidence/${ev.id}/transcript`) });
  const frames = useQuery({ queryKey: ["frames", ev.id], queryFn: () => api(`/evidence/${ev.id}/frames`), enabled: ev.kind === "video" });
  useEffect(() => {
    let u: string | undefined;
    apiBlob(`/evidence/${ev.id}/view`).then((r) => { u = r.url; setSrc(r.url); }).catch(() => undefined);
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [ev.id]);
  const seek = (t: number) => { if (media.current) { media.current.currentTime = t; } };
  const all = frames.data?.items || [];
  const step = (d: number) => {
    if (!all.length || !media.current) return;
    const cur = media.current.currentTime;
    const idx = all.reduce((best: number, f: any, i: number) => (Math.abs(f.timestamp_s - cur) < Math.abs(all[best].timestamp_s - cur) ? i : best), 0);
    const next = all[Math.max(0, Math.min(all.length - 1, idx + d))];
    seek(next.timestamp_s); setFrame(next);
  };
  async function save(id: string) {
    await api(`/evidence/${ev.id}/transcript/${id}`, { method: "PATCH", body: { corrected_text: text } });
    setEditing(null);
    qc.invalidateQueries({ queryKey: ["transcript", ev.id] });
  }
  const segs = (tr.data?.items || []).filter((s: any) => !q || (s.corrected_text || s.machine_text).toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="p-3 space-y-3">
      {!src ? <Loading what="Loading media" /> : ev.kind === "video"
        ? <video ref={media as any} src={src} controls className="w-full max-h-[420px] bg-black" />
        : <audio ref={media as any} src={src} controls className="w-full" />}
      {ev.kind === "video" && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn" onClick={() => step(-1)}>◀ Previous sampled frame</button>
            <button className="btn" onClick={() => step(1)}>Next sampled frame ▶</button>
            <button className="btn" onClick={() => media.current && setBookmarks([...new Set([...bookmarks, Math.round(media.current.currentTime * 10) / 10])].sort((a, b) => a - b))}>Bookmark current time</button>
            {bookmarks.map((b) => <button key={b} className="btn mono" onClick={() => seek(b)}>{fmtSeconds(b)}</button>)}
            <span className="text-[12px] text-slate-500">Bookmarks are local to this view.</span>
          </div>
          <div>
            <div className="label">Extracted keyframes (scene changes and periodic samples)</div>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {all.filter((f: any) => f.is_keyframe).map((f: any) => (
                <button key={f.id} className={`shrink-0 w-40 border ${frame?.id === f.id ? "border-accent" : "border-line"} rounded overflow-hidden`} onClick={() => { seek(f.timestamp_s); setFrame(f); }}>
                  <AuthImage path={`/evidence/${ev.id}/frames/${f.id}/image`} alt={`Frame at ${f.timestamp_s}s`} className="w-full" />
                  <div className="mono text-[11.5px] px-1 py-0.5 text-slate-400">{fmtSeconds(f.timestamp_s)} · frame {f.frame_index} · scene {f.scene_index + 1}</div>
                </button>))}
            </div>
          </div>
          {frame && (
            <Panel title={`Frame ${frame.frame_index} at ${frame.timestamp_s}s — detections and text`}>
              <div className="p-2"><RegionImage path={`/evidence/${ev.id}/frames/${frame.id}/image`} label="selected frame"
                boxes={[...ev.objects.filter((o: any) => o.frame_id === frame.id), ...ev.regions.filter((r: any) => r.frame_id === frame.id)]} />
                <div className="text-slate-400 mt-1">{ev.objects.filter((o: any) => o.frame_id === frame.id).map((o: any) => `${o.label} (${o.score.toFixed(2)})`).join(", ") || "No detections stored for this frame (only keyframes are analysed)."}</div></div>
            </Panel>)}
        </>
      )}
      <Panel title="Transcript" actions={<input className="input !py-1 w-48" placeholder="Search transcript" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search transcript" />}>
        {tr.data?.items.length ? (
          <>
            <div className="px-3 py-1.5 text-[12px] text-amber-300/90 border-b border-line">{tr.data.note}</div>
            {segs.map((s: any) => (
              <div key={s.id} className="px-3 py-2 border-b border-line/60 flex gap-3">
                <button className="mono text-sky-300 shrink-0" onClick={() => seek(s.t_start)} aria-label={`Play from ${fmtSeconds(s.t_start)}`}>{fmtSeconds(s.t_start)}–{fmtSeconds(s.t_end)}</button>
                <div className="flex-1 min-w-0">
                  {editing === s.id ? (
                    <div className="flex gap-2"><textarea className="input" rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="Corrected transcript text" /><button className="btn-primary" onClick={() => save(s.id)}>Save</button><button className="btn" onClick={() => setEditing(null)}>Cancel</button></div>
                  ) : (
                    <>
                      {s.corrected_text != null ? <><div className="text-slate-100">{s.corrected_text} <Badge value="verified" label="investigator-corrected" t="green" /></div><div className="text-[12px] text-slate-500 line-through">{s.machine_text}</div></>
                        : <div className="text-slate-300">{s.machine_text} <Badge value="unverified" label="machine transcript" t="amber" /></div>}
                      <div className="tech text-[12px] text-slate-600">{s.method}{s.engine_confidence != null ? ` · engine score ${s.engine_confidence}` : ""}</div>
                    </>)}
                </div>
                {can(user, "evidence.annotate") && editing !== s.id && <button className="btn shrink-0" onClick={() => { setEditing(s.id); setText(s.corrected_text ?? s.machine_text); }}>Correct</button>}
              </div>))}
          </>) : <Empty>No transcript. See the observations tab for the reason (no speech, or no local speech-to-text engine).</Empty>}
      </Panel>
    </div>
  );
}

export default function EvidenceDetail() {
  const { caseId, evidenceId } = useParams<{ caseId: string; evidenceId: string }>();
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();
  const [tab, setTab] = useState<"view" | "observations" | "metadata" | "derived" | "custody">("view");
  const [verify, setVerify] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  const q = useQuery({ queryKey: ["evidence", evidenceId], queryFn: () => api(`/evidence/${evidenceId}`),
    refetchInterval: (r) => (["uploaded", "validating", "processing", "analyzing"].includes(r.state.data?.status) ? 2000 : false) });
  const custody = useQuery({ queryKey: ["custody", evidenceId], queryFn: () => api("/chain-of-custody", { params: { evidence_id: evidenceId } }), enabled: tab === "custody" });
  if (q.isLoading) return <Loading />;
  if (q.error) return <div className="p-4"><ErrorNote error={q.error} /></div>;
  const ev = q.data;
  const act = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); } catch (e) { setError(e); } qc.invalidateQueries({ queryKey: ["evidence", evidenceId] }); };
  return (
    <div className="flex flex-col h-full">
      <div className="px-4 py-3 border-b border-line flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/cases/${caseId}/evidence`} className="text-[12px] text-slate-500 hover:text-slate-300">← Evidence Vault</Link>
          <h1 className="text-base font-semibold text-slate-100"><span className="mono text-sky-300">{ev.evidence_number}</span> {ev.original_filename}</h1>
          <div className="flex flex-wrap items-center gap-1.5 mt-1">
            <Badge value={ev.status} /><Badge value={ev.kind} t="slate" />{ev.is_synthetic && <Badge value="x" label="FICTIONAL" t="amber" />}
            <Badge value={ev.custody_chain.ok ? "intact" : "broken"} label={`custody chain ${ev.custody_chain.ok ? "intact" : "BROKEN"}`} />
            <span className="tech mono text-[12px] text-slate-500" title="SHA-256 fingerprint of the original file">{ev.sha256}</span>
          </div>
          {ev.status_detail && <div className="text-amber-300/90 mt-1">{ev.status_detail}</div>}
          {ev.analysis_source && <div className="text-slate-400 mt-1">Analysis shown is that of the identical original, {ev.analysis_source.evidence_number}.</div>}
        </div>
        <div className="flex gap-1.5">
          <button className="btn" onClick={() => act(async () => setVerify(await api("/evidence/verify", { body: { evidence_id: ev.id } })))}>Verify integrity</button>
          {can(user, "analysis.run") && !ev.duplicate_of_id && ev.status !== "quarantined" && <button className="btn" onClick={() => act(() => api(`/evidence/${ev.id}/reprocess`, { method: "POST" }))}>Reprocess</button>}
          {can(user, "evidence.download") && ev.status !== "quarantined" && <button className="btn" onClick={() => act(() => download(`/evidence/${ev.id}/file`, ev.original_filename))}>Download original</button>}
        </div>
      </div>
      {(verify || !!error) && (
        <div className="px-4 py-2 border-b border-line">
          <ErrorNote error={error} />
          {verify && <div className={verify.match ? "text-emerald-300" : "text-red-300"} role="status">
            {verify.match ? "Stored original matches its recorded SHA-256." : `HASH MISMATCH: computed ${verify.computed_sha256}`} Custody chain {verify.custody_chain.ok ? "intact" : "BROKEN"} ({verify.custody_chain.checked} events). Verified {fmtTime(verify.verified_at)}.
          </div>}
        </div>)}
      <Tabs value={tab} onChange={setTab} items={[["view", ev.kind === "image" ? "Image examination" : ev.kind === "video" || ev.kind === "audio" ? "Playback and transcript" : ev.metadata.some((m: any) => m.source === "argus_interview_record") ? "Interview record" : "Document"], ["observations", `Observations (${ev.observations.length})`], ["metadata", "Metadata"], ["derived", `Derived artifacts (${ev.versions.length})`], ["custody", "Chain of custody"]]} />
      <div className="flex-1 min-h-0 overflow-auto">
        {tab === "view" && (ev.status === "quarantined" ? <Empty>This item is quarantined. Its content is not served.</Empty>
          : ["uploaded", "validating", "processing", "analyzing"].includes(ev.status) ? <Loading what="Processing this item locally" />
          : ev.kind === "image" ? (ev.metadata.some((m: any) => m.source === "exif") ? <ImageExaminer ev={ev} /> : <Empty>The image could not be decoded; no visual examination is available.</Empty>)
          : ev.kind === "video" || ev.kind === "audio" ? <MediaViewer ev={ev} />
          : ev.metadata.some((m: any) => m.source === "argus_interview_record") ? <InterviewRecord data={ev.metadata.find((m: any) => m.source === "argus_interview_record").data} />
          : <DocumentViewer ev={ev} />)}
        {tab === "observations" && (ev.observations.length ? (
          <table className="w-full"><thead><tr><th className="th">Kind</th><th className="th">Classification</th><th className="th">Observation</th><th className="th">Method</th></tr></thead>
            <tbody>{ev.observations.map((o: any) => <tr key={o.id}><td className="td mono">{o.kind}</td><td className="td"><ClassBadge value={o.classification} /></td><td className="td text-slate-200">{o.text}</td><td className="td mono text-slate-500">{o.method}</td></tr>)}</tbody></table>
        ) : <Empty>No observations recorded.</Empty>)}
        {tab === "metadata" && (
          <div className="p-3 space-y-3">
            <Panel title="Record"><KV rows={[["Evidence number", ev.evidence_number], ["Original filename", ev.original_filename], ["Detected type", ev.detected_type], ["Size", fmtBytes(ev.size_bytes)], ["Uploaded", fmtTime(ev.uploaded_at)], ["Processed", fmtTime(ev.processed_at)],
              ["Acquisition (as reported)", Object.keys(ev.acquisition).length ? JSON.stringify(ev.acquisition) : "not recorded"], ...ev.hashes.map((h: any) => [h.algorithm, <span key={h.algorithm} className="mono">{h.value}</span>] as [string, any])]} /></Panel>
            {ev.document && <Panel title="Document profile"><KV rows={[["Title", ev.document.title], ["Type (rule-based)", ev.document.doc_type], ["Pages", ev.document.page_count], [`Summary (${ev.document.summary_method})`, ev.document.summary || "-"]]} /></Panel>}
            {ev.metadata.map((m: any) => <Panel key={m.source} title={`Extracted metadata: ${m.source}`}><pre className="mono text-[12px] p-3 overflow-auto max-h-96">{JSON.stringify(m.data, null, 1)}</pre></Panel>)}
            {ev.entities.length > 0 && <Panel title={`Extracted entities (${ev.entities.length})`}><div className="p-3 flex flex-wrap gap-1">{ev.entities.slice(0, 200).map((e: any, i: number) => <span key={i} className="mono rounded border border-line px-1.5 py-px"><span className="text-slate-500">{e.type}</span> {e.value}</span>)}</div></Panel>}
          </div>)}
        {tab === "derived" && (ev.versions.length ? (
          <div className="p-3 grid md:grid-cols-2 xl:grid-cols-3 gap-3">{ev.versions.map((v: any) => (
            <Panel key={v.id} title={v.kind}>
              {v.media_type.startsWith("image/") && <AuthImage path={`/evidence/${ev.id}/versions/${v.id}`} alt={`Derived artifact: ${v.kind}`} className="w-full" />}
              <KV rows={[["Parameters", <span key="p" className="mono">{JSON.stringify(v.params)}</span>], ["SHA-256", <span key="s" className="mono">{v.sha256.slice(0, 24)}…</span>], ["Created by", v.created_by], ["Created", fmtTime(v.created_at)]]} />
            </Panel>))}</div>) : <Empty>No derived artifacts.</Empty>)}
        {tab === "custody" && (custody.isLoading ? <Loading /> : custody.data && (
          <>
            <div className="px-3 py-2"><Badge value={custody.data.chain.ok ? "intact" : "broken"} label={`hash chain ${custody.data.chain.ok ? "verified" : "BROKEN"} · ${custody.data.chain.checked} events`} /></div>
            <table className="w-full"><thead><tr><th className="th">Time (UTC)</th><th className="th">Action</th><th className="th">Actor</th><th className="th">Context</th><th className="th">Event hash</th></tr></thead>
              <tbody>{custody.data.items.map((c: any) => <tr key={c.id}><td className="td mono whitespace-nowrap">{fmtTime(c.at)}</td><td className="td"><Badge value={c.action} t="slate" /></td><td className="td">{c.actor_label}</td><td className="td mono text-[12px] text-slate-400 break-all">{JSON.stringify(c.context)}</td><td className="td mono text-slate-500">{c.hash.slice(0, 12)}…</td></tr>)}</tbody></table>
          </>))}
      </div>
    </div>
  );
}
