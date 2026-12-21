/**
 * The case menu: five sections, each opening to its screens. Kept apart from the component so that the browser
 * tests open the right section from the same list the sidebar is drawn from.
 */
export type NavItem = [segment: string, label: string];
export type NavSection = { title: string; items: NavItem[] };

export const CASE_NAV: NavSection[] = [
  { title: "Case", items: [["", "Case Overview"], ["workspace", "Unit Workspace"], ["briefing", "Case Briefing"], ["findings", "Investigative Findings"], ["tasks", "Leads & Tasks"]] },
  { title: "Evidence", items: [["evidence", "Evidence Vault"], ["images", "Image Intelligence"], ["documents", "Document Intelligence"],
                               ["media?kind=video", "Video Intelligence"], ["media?kind=audio", "Audio Intelligence"],
                               ["records", "Records & Ledgers"], ["messages", "Messages & Contacts"]] },
  { title: "Analysis", items: [["timeline", "Case Timeline"], ["people", "Identifier Index"], ["graph", "Evidence Graph"],
                               ["map", "Evidence Map"], ["anomalies", "Anomalies"]] },
  { title: "Reasoning", items: [["hypotheses", "Hypothesis Review"], ["model", "Case Model & Replay"], ["assistant", "AI Case Assistant"]] },
  { title: "Records", items: [["reports", "Reports"], ["custody", "Chain of Custody"]] },
];

/** The section a case-menu link belongs to, or undefined for links that are always shown. */
export function sectionOf(label: string): string | undefined {
  return CASE_NAV.find((s) => s.items.some(([, l]) => l === label))?.title;
}
