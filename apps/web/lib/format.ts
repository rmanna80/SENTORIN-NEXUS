export const fmtBytes = (n?: number | null) => {
  if (n == null) return "-";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${u[i]}`;
};
export const fmtTime = (iso?: string | null) => (iso ? new Date(iso).toISOString().replace("T", " ").slice(0, 19) + "Z" : "-");
export const fmtSeconds = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
export const short = (s: string | undefined | null, n = 12) => (s ? (s.length > n ? s.slice(0, n) + "…" : s) : "-");
export const titleize = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

export const CLASS_LABEL: Record<string, string> = {
  verified_observation: "Verified observation", reported_statement: "Reported statement", extracted_metadata: "Extracted metadata",
  computed_result: "Computed result", possible_connection: "Possible connection", ai_hypothesis: "AI-generated hypothesis",
  contradicted_claim: "Contradicted claim", unknown: "Unknown", investigator_verified: "Investigator-verified",
};

/** Colour semantics: green = verified / healthy processing, amber = unresolved discrepancy, red = security or system failure. */
export function tone(value: string): "green" | "amber" | "red" | "cyan" | "slate" {
  if (["completed", "verified", "succeeded", "approved", "investigator_verified", "ok", "intact", "clean", "lexically_supported"].includes(value)) return "green";
  if (["requires_review", "new", "under_review", "partially_verified", "inconclusive", "contradicted_claim", "paused", "draft", "mixed",
       "conflicting_evidence", "unsupported", "medium", "possible_connection", "ai_hypothesis", "unverified"].includes(value)) return "amber";
  if (["failed", "quarantined", "rejected", "critical", "high", "broken", "canceled"].includes(value)) return "red";
  if (["processing", "analyzing", "running", "queued", "uploaded", "validating"].includes(value)) return "cyan";
  return "slate";
}
