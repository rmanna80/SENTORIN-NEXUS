"use client";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtBytes } from "@/lib/format";
import { Badge, Empty, Loading, Panel } from "@/components/ui";

function Inner() {
  const { caseId } = useParams<{ caseId: string }>();
  const kind = useSearchParams().get("kind") === "audio" ? "audio" : "video";
  const list = useQuery({ queryKey: ["evidence-list", caseId, kind], queryFn: () => api("/evidence", { params: { case_id: caseId, kind, limit: 500 } }) });
  const obs = useQuery({ queryKey: ["observations", caseId, kind], queryFn: () => api("/observations", { params: { case_id: caseId, kind: kind === "video" ? "video_profile" : "audio_quality", limit: 500 } }) });
  const by: Record<string, any> = Object.fromEntries((obs.data?.items || []).map((o: any) => [o.evidence_id, o]));
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">{kind === "video" ? "Video" : "Audio"} Intelligence</h1>
      <p className="text-slate-500 max-w-3xl">{kind === "video"
        ? "Video is sampled into frames locally; scene changes select keyframes, which are run through the same object detection and OCR as photographs. Frames are analysed independently: nothing is tracked from frame to frame and no one is identified."
        : "Recordings are transcribed locally. Machine transcripts are unverified until an investigator corrects them against the audio. Tone, emotion and hesitation are never analysed."}</p>
      <Panel title={`${kind} evidence`}>
        {list.isLoading ? <Loading /> : !list.data?.items.length ? <Empty>No {kind} evidence in this case.</Empty> : (
          <table className="w-full"><thead><tr><th className="th">Evidence</th><th className="th">File</th><th className="th">Size</th><th className="th">Analysis summary</th><th className="th">Status</th></tr></thead>
            <tbody>{list.data.items.map((e: any) => (
              <tr key={e.id} className="hover:bg-ink-800"><td className="td mono"><Link className="text-sky-300 hover:underline" href={`/cases/${caseId}/evidence/${e.id}`}>{e.evidence_number}</Link></td>
                <td className="td text-slate-200">{e.original_filename}</td><td className="td tabular-nums">{fmtBytes(e.size_bytes)}</td>
                <td className="td text-slate-400">{by[e.id]?.text || "-"}{e.status_detail && <div className="text-amber-300/80">{e.status_detail}</div>}</td><td className="td"><Badge value={e.status} /></td></tr>))}</tbody></table>)}
      </Panel>
    </div>
  );
}

export default function Media() {
  return <Suspense fallback={<Loading />}><Inner /></Suspense>;
}
