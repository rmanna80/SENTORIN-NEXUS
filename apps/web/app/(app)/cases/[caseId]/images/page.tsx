"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import FindingsList from "@/components/Findings";
import { RegionImage } from "@/components/SourcePreview";
import { AuthImage, Badge, Empty, ErrorNote, Loading, Panel } from "@/components/ui";

export default function Images() {
  const { caseId } = useParams<{ caseId: string }>();
  const list = useQuery({ queryKey: ["evidence-list", caseId, "image"], queryFn: () => api("/evidence", { params: { case_id: caseId, kind: "image", limit: 500 } }) });
  const [pick, setPick] = useState<string[]>([]);
  const [cmp, setCmp] = useState<any>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (id: string) => { setCmp(null); setPick((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p.slice(-1), id])); };
  async function compare() {
    setBusy(true); setError(null);
    try { setCmp(await api("/evidence/compare", { body: { a: pick[0], b: pick[1] } })); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  if (list.isLoading) return <Loading />;
  const items = (list.data?.items || []).filter((e: any) => e.status !== "quarantined");
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Image Intelligence</h1>
        <div className="flex items-center gap-2"><span className="text-slate-500">Select two photographs to compare</span><button className="btn-primary" disabled={pick.length !== 2 || busy} onClick={compare}>{busy ? "Comparing…" : "Compare side by side"}</button></div>
      </div>
      <ErrorNote error={error} />
      {cmp && (
        <Panel title={`Comparison: ${cmp.a} vs ${cmp.b}`} actions={<Badge value={cmp.relation === "none" ? "slate" : "possible_connection"} label={cmp.relation.replace(/_/g, " ")} />}>
          <div className="p-3 grid md:grid-cols-2 gap-3">
            <div><div className="label">{cmp.a} — regions that differ after alignment</div><RegionImage path={`/evidence/${pick[0]}/view`} natural={{ w: cmp.sizes.a[0], h: cmp.sizes.a[1] }} boxes={cmp.changed_regions} label={cmp.a} /></div>
            <div><div className="label">{cmp.b}</div><AuthImage path={`/evidence/${pick[1]}/view`} alt={cmp.b} className="max-w-full" /></div>
          </div>
          <div className="px-3 pb-3 text-slate-400">Perceptual-hash distance {cmp.phash_distance} · descriptor cosine {cmp.descriptor_cosine} · {cmp.orb_inliers} geometrically consistent feature matches · {cmp.changed_regions.length} differing region(s).
            {cmp.notes.map((n: string, i: number) => <div key={i} className="text-[12px] text-slate-500">{n}</div>)}
            <div className="text-[12px] text-slate-500">Visual similarity is a candidate relationship, not proof that the same object or place is shown.</div></div>
        </Panel>)}
      {items.length ? (
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">
          {items.map((e: any) => (
            <div key={e.id} className={`panel overflow-hidden ${pick.includes(e.id) ? "ring-2 ring-accent" : ""}`}>
              <button className="block w-full aspect-[4/3] bg-black overflow-hidden" onClick={() => toggle(e.id)} aria-pressed={pick.includes(e.id)} aria-label={`Select ${e.evidence_number} for comparison`}>
                {["completed", "requires_review"].includes(e.status) ? <AuthImage path={`/evidence/${e.id}/view`} alt={e.original_filename} className="w-full h-full object-cover" /> : <div className="p-3 text-slate-500">{e.status}</div>}
              </button>
              <div className="px-2 py-1.5 flex items-center justify-between gap-1">
                <Link href={`/cases/${caseId}/evidence/${e.id}`} className="mono text-sky-300 hover:underline">{e.evidence_number}</Link>
                <Badge value={e.status} />
              </div>
              <div className="px-2 pb-1.5 text-[12px] text-slate-500 truncate" title={e.original_filename}>{e.original_filename}</div>
            </div>))}
        </div>) : <Empty>No photographs in this case.</Empty>}
      <Panel title="Cross-image candidate relationships (from the last case analysis)"><FindingsList caseId={caseId} category="cross_image" compact /></Panel>
    </div>
  );
}
