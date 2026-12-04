import { describe, expect, it } from "vitest";
import { CLASS_LABEL, fmtBytes, fmtSeconds, fmtTime, short, titleize, tone } from "./format";

describe("format helpers", () => {
  it("formats byte sizes", () => {
    expect(fmtBytes(0)).toBe("0 B");
    expect(fmtBytes(1536)).toBe("1.5 KB");
    expect(fmtBytes(20 * 1024 * 1024)).toBe("20 MB");
    expect(fmtBytes(null)).toBe("-");
  });
  it("renders timestamps in UTC regardless of the viewer's locale", () => {
    expect(fmtTime("2026-03-14T21:12:00+00:00")).toBe("2026-03-14 21:12:00Z");
    expect(fmtTime("2026-03-14T17:12:00-04:00")).toBe("2026-03-14 21:12:00Z");
    expect(fmtTime(null)).toBe("-");
  });
  it("formats media positions and labels", () => {
    expect(fmtSeconds(75.4)).toBe("1:15");
    expect(short("abcdefghijklmnop", 6)).toBe("abcdef…");
    expect(titleize("requires_review")).toBe("Requires Review");
  });
});

describe("colour semantics", () => {
  it("green only for verified / completed processing states", () => {
    for (const v of ["completed", "verified", "succeeded", "approved", "investigator_verified"]) expect(tone(v)).toBe("green");
  });
  it("amber for unresolved discrepancies and anything unverified", () => {
    for (const v of ["requires_review", "new", "under_review", "contradicted_claim", "possible_connection", "ai_hypothesis", "draft", "unverified"]) expect(tone(v)).toBe("amber");
  });
  it("red for security failures and system errors", () => {
    for (const v of ["failed", "quarantined", "rejected", "broken", "critical"]) expect(tone(v)).toBe("red");
  });
  it("never presents an inference with the verified colour", () => {
    for (const v of ["possible_connection", "ai_hypothesis", "computed_result", "reported_statement", "unknown"]) expect(tone(v)).not.toBe("green");
  });
  it("labels every classification in the fact/inference vocabulary", () => {
    expect(Object.keys(CLASS_LABEL).sort()).toEqual(["ai_hypothesis", "computed_result", "contradicted_claim", "extracted_metadata", "investigator_verified",
      "possible_connection", "reported_statement", "unknown", "verified_observation"]);
  });
});
