import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import path from "node:path";

/* Automated accessibility scan (axe-core, WCAG 2.0/2.1 A and AA rules) of every main screen, in light and dark.
   It catches what a machine can: contrast, missing labels, roles, landmark and heading structure. It does not
   replace testing with a screen reader or keyboard by a person. */
const EMAIL = process.env.E2E_EMAIL || "investigator@e2e.local";
const PASSWORD = process.env.E2E_PASSWORD || "E2e-Investigator-Pass-1";
const FIX = process.env.E2E_FIXTURES || "/tmp/nexus-e2e/fixtures";
const SCREENS: [string, string][] = [
  ["Case Overview", "overview"], ["Case Briefing", "briefing"], ["Investigative Findings", "findings"], ["Leads & Tasks", "tasks"],
  ["Evidence Vault", "vault"], ["Records & Ledgers", "records"], ["Messages & Contacts", "messages"], ["Case Timeline", "timeline"], ["Identifier Index", "index"],
  ["Hypothesis Review", "hypotheses"], ["Reports", "reports"],
];

test("no serious accessibility violations on the main screens", async ({ page }) => {
  test.setTimeout(240_000);
  const nav = page.getByRole("navigation", { name: "Primary" });
  await page.goto("/login");
  const found: string[] = [];
  const scan = async (label: string) => {
    await expect(page).toHaveTitle(/\S/);       // the title element is briefly re-attached during client-side navigation
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    for (const v of r.violations.filter((x) => x.impact === "serious" || x.impact === "critical"))
      found.push(`${label}: ${v.id} (${v.impact}) x${v.nodes.length} e.g. ${v.nodes[0].target.join(" ")} :: ${v.nodes[0].failureSummary?.split("\n")[1]?.trim().slice(0, 140)}`);
  };
  await scan("login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await scan("command center");
  await nav.getByRole("link", { name: "Cases", exact: true }).click();
  await page.getByRole("button", { name: "New case" }).click();
  await page.getByLabel("Case number").fill(`A11Y-${Date.now()}`);
  await page.getByLabel("Title").fill("Accessibility scan (fictional)");
  await page.getByRole("button", { name: "Create case" }).click();
  await expect(page.getByRole("heading", { name: "Accessibility scan (fictional)" })).toBeVisible();
  await nav.getByRole("link", { name: "Evidence Vault" }).click();
  const rec = ["ledger.csv", "vendors.csv", "staff_directory.csv", "calls.csv", "policy.txt", "invoice_elm.txt", "mail_1.txt", "mail_2.txt", "chats.csv"].map((f) => path.join(FIX, "records", f));
  await page.locator("input[type=file]").setInputFiles(rec);
  await expect.poll(async () => page.locator("tbody tr").filter({ hasText: /Completed|Requires Review/ }).count(), { timeout: 180_000, intervals: [1500] }).toBe(9);
  await nav.getByRole("link", { name: "Case Overview" }).click();
  await page.getByRole("button", { name: "Run comprehensive case analysis" }).click();
  await expect(page.getByText("10 of 10 analysis steps completed")).toBeVisible({ timeout: 180_000 });
  for (const dark of [false, true]) {
    if (dark) await page.getByRole("switch", { name: /Dark/ }).click();
    for (const [link, label] of SCREENS) {
      await nav.getByRole("link", { name: link, exact: true }).click();
      await page.waitForLoadState("networkidle");
      await scan(`${label}${dark ? " (dark)" : ""}`);
    }
  }
  expect(found, found.join("\n")).toEqual([]);
});
