"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import FindingsList from "@/components/Findings";
import { Panel } from "@/components/ui";

const STATUSES = ["", "new", "under_review", "verified", "partially_verified", "rejected", "inconclusive", "superseded"];
const CATS = ["", "contradiction", "missing_evidence", "data_quality_anomaly", "source_dependency", "record_pattern", "timeline_discrepancy", "cross_image", "investigator_finding"];

export default function Findings() {
  const { caseId } = useParams<{ caseId: string }>();
  const [status, setStatus] = useState("");
  const [cat, setCat] = useState("");
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Investigative Findings</h1>
      <p className="text-[12px] text-slate-500 max-w-3xl">Every finding passed citation verification before it was recorded and remains unverified until an authorized investigator reviews it. No confidence percentages are shown: none of the engines produce calibrated probabilities.</p>
      <div className="flex gap-2">
        <select className="input w-52" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Review status">{STATUSES.map((s) => <option key={s} value={s}>{s ? s.replace(/_/g, " ") : "All current findings"}</option>)}</select>
        <select className="input w-56" value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">{CATS.map((s) => <option key={s} value={s}>{s ? s.replace(/_/g, " ") : "All categories"}</option>)}</select>
      </div>
      <Panel><FindingsList caseId={caseId} status={status || undefined} category={cat || undefined} /></Panel>
    </div>
  );
}
