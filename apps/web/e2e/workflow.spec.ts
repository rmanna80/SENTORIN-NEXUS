import { expect, test, type Page } from "@playwright/test";
import { navTo } from "./nav";
import path from "node:path";

const EMAIL = process.env.E2E_EMAIL || "investigator@e2e.local";
const PASSWORD = process.env.E2E_PASSWORD || "E2e-Investigator-Pass-1";
const FIX = process.env.E2E_FIXTURES || "/tmp/nexus-e2e/fixtures";
const files = ["dock_overview.jpg", "dock_overview_later.jpg", "incident_report.txt", "witness_statement.txt", "guard_log.pdf"].map((f) => path.join(FIX, f));

function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(`console: ${m.text()}`); });
  page.on("requestfailed", (r) => { if (!r.url().startsWith("blob:") && !/ERR_ABORTED/.test(r.failure()?.errorText || "")) errors.push(`requestfailed: ${r.url()}`); });
  return errors;
}

test("investigator workflow: sign in, create case, upload, analyse, review, ask, cite", async ({ page }) => {
  const errors = watchErrors(page);
  const external: string[] = [];
  page.on("request", (r) => { const u = new URL(r.url()); if (!["localhost", "127.0.0.1"].includes(u.hostname) && u.protocol !== "blob:" && u.protocol !== "data:") external.push(r.url()); });

  // unauthenticated users are sent to sign-in; wrong password is refused
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill("definitely-wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/invalid credentials/i)).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();

  // create a case
  const caseNo = `E2E-${Date.now()}`;
  await navTo(page, "Cases", { exact: true });
  await page.getByRole("button", { name: "New case" }).click();
  await page.getByLabel("Case number").fill(caseNo);
  await page.getByLabel("Title").fill("Harbor Road warehouse (fictional)");
  await page.getByRole("button", { name: "Create case" }).click();
  await expect(page.getByRole("heading", { name: "Harbor Road warehouse (fictional)" })).toBeVisible();

  // upload evidence; wait for local processing to finish
  await navTo(page, "Evidence Vault");
  await page.getByLabel("Acquired by").fill("Ofc. E2E");
  await page.locator("input[type=file]").setInputFiles(files);
  await expect(page.getByTestId("upload-progress")).toContainText("5 accepted, 0 rejected");
  await expect(page.locator("tbody tr")).toHaveCount(5);
  await expect.poll(async () => page.locator("tbody tr").filter({ hasText: /Completed|Requires Review/ }).count(), { timeout: 180_000, intervals: [1500] }).toBe(5);

  // image examination: OCR text found in original pixel coordinates, overlays rendered
  await page.getByRole("link", { name: "EV-0001" }).click();
  await expect(page.getByText("coordinates are original pixels")).toBeVisible();
  await expect(page.getByText(/WAREHOUSE 14 DOCK B/).first()).toBeVisible();
  await page.getByRole("tab", { name: /Observations/ }).click();
  await expect(page.getByText(/EXIF DateTimeOriginal = 2026:03:14 21:47:10/)).toBeVisible();
  await page.getByRole("button", { name: "Verify integrity" }).click();
  await expect(page.getByText("Stored original matches its recorded SHA-256.")).toBeVisible();

  // run comprehensive analysis and watch real progress
  await navTo(page, "Case Overview");
  // every screen explains itself; the case overview shows the next step from real counts
  await expect(page.getByTestId("page-guide")).toContainText("The home page of this case");
  await page.getByRole("button", { name: "How to use this page" }).click();
  await expect(page.getByTestId("page-guide")).toContainText("What you should get from it");
  await page.getByRole("button", { name: "Hide help" }).click();
  await expect(page.getByTestId("next-steps")).toContainText("Run the analysis");
  // appearance and technical detail are per-user switches; light is the default
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await page.getByRole("switch", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.getByRole("switch", { name: "Dark" }).click();
  await page.getByRole("button", { name: "Run comprehensive case analysis" }).click();
  await expect(page.getByText("10 of 10 analysis steps completed")).toBeVisible({ timeout: 180_000 });
  await expect(page.getByText(/findings passed citation verification/)).toBeVisible();

  // findings: the planted colour conflict (white van / blue van) is found; reject requires notes; review is recorded.
  // The 21:12 / 21:55 door times are worded differently in the two sources and are deliberately NOT asserted:
  // the detector requires near-identical wording (docs/KNOWN_LIMITATIONS.md).
  await navTo(page, "Investigative Findings");
  const conflict = page.getByRole("article").filter({ hasText: /Conflicting statements \(color\)/ }).first();
  await expect(conflict).toBeVisible();
  await conflict.getByRole("button", { name: /Conflicting statements \(color\)/ }).click();   // findings are collapsed until opened
  await expect(conflict.getByRole("button", { name: "Reject" })).toBeDisabled();
  await conflict.getByLabel("Reviewer notes").fill("Checked both passages against the originals.");
  await conflict.getByRole("button", { name: "Verify", exact: true }).click();
  await expect(conflict.getByText("Investigator-verified")).toBeVisible();

  // document comparison shows both passages side by side
  await navTo(page, "Document Intelligence");
  await expect(page.getByText(/white van was parked beside the loading dock gate/).first()).toBeVisible();
  await expect(page.getByText(/blue van was parked beside the loading dock gate/).first()).toBeVisible();
  await expect(page.getByText(/blue ≠ white|white ≠ blue/)).toBeVisible();

  // assistant: cited answer, and an honest refusal when evidence is insufficient
  await navTo(page, "AI Case Assistant");
  // wait for the page itself: the context panel has an identical input that is present before navigation finishes
  await expect(page.getByRole("heading", { name: "AI Case Assistant", level: 1 })).toBeVisible();
  const box = page.getByRole("main").getByLabel("Ask about this case").first();
  await box.fill("What information is missing from this case?");
  await box.press("Enter");
  await expect(page.getByText(/IMG_0042\.jpg/).first()).toBeVisible();
  await box.fill("Who manufactured the getaway helicopter?");
  await box.press("Enter");
  await expect(page.getByText("Insufficient evidence").first()).toBeVisible();
  await box.fill("When did the alarm panel show the rear door opened?");
  await box.press("Enter");
  await expect(page.getByText(/states: "On 2026-03-14 at 21:40/).first()).toBeVisible();
  await page.getByRole("button", { name: /\[1\] EV-0003/ }).last().click();
  // citation opens the exact passage in the source preview, highlighted
  await expect(page.locator("mark").filter({ hasText: "21:12" }).first()).toBeVisible();

  // every other workspace renders without runtime errors
  for (const [link, heading] of [["Image Intelligence", "Image Intelligence"], ["Case Timeline", "Case Timeline"], ["Evidence Graph", "Evidence Graph"], ["Evidence Map", "Evidence Map"],
    ["Anomalies", "Anomalies"], ["Hypothesis Review", "Hypothesis Review"], ["Reports", "Reports"], ["Chain of Custody", "Chain of Custody"], ["Video Intelligence", "Video Intelligence"], ["Audio Intelligence", "Audio Intelligence"]] as const) {
    await navTo(page, link);
    await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
  }
  await navTo(page, "Evidence Map");
  await expect(page.getByText(/Documented positions \(2\)/)).toBeVisible();
  await navTo(page, "Hypothesis Review");
  await page.getByLabel("Theory statement").fill("The rear door opened at 21:12. A blue van was parked beside the loading dock gate.");
  await page.getByRole("button", { name: "Add and review" }).click();
  await expect(page.getByText("Skeptic Analyst")).toBeVisible();
  await expect(page.getByText(/Passages with different values/).first()).toBeVisible();

  // competing explanations: one theory prompts for an alternative; a second one shows which evidence tells them apart
  await expect(page.getByTestId("hypothesis-matrix")).toContainText("Only one theory is recorded");
  await page.getByLabel("Theory statement").fill("A white van was parked beside the loading dock gate.");
  await page.getByRole("button", { name: "Add and review" }).click();
  await expect(page.getByTestId("hypothesis-matrix")).toContainText("Yes — relates differently");
  await expect(page.getByTestId("hypothesis-matrix")).not.toContainText(/score|probab|likel/i);

  // case model: what-if (exclude one item) and replay (jump to the first history entry = before most findings existed)
  await navTo(page, "Case Model & Replay");
  await expect(page.getByRole("heading", { name: "Case Model & Replay", level: 1 })).toBeVisible();
  await expect(page.getByTestId("case-model")).toBeVisible();
  await page.getByRole("row", { name: /witness_statement\.txt/ }).getByRole("checkbox", { name: /^Exclude/ }).check();
  await page.getByRole("button", { name: "Recalculate" }).click();
  await expect(page.getByTestId("what-if-result")).toContainText("No longer supported");
  await expect(page.getByTestId("what-if-result")).toContainText("Nothing was changed in the case");
  await page.getByTestId("case-history").getByRole("button").last().click();
  await expect(page.getByText(/^AS OF/)).toBeVisible();
  await expect(page.getByText("No findings existed yet.")).toBeVisible();
  await page.getByRole("button", { name: "Return to now" }).click();
  await expect(page.getByText("No findings existed yet.")).toHaveCount(0);

  // reports: generated as DRAFT, then approved
  await navTo(page, "Reports");
  await page.getByRole("button", { name: "Generate draft" }).click();
  await expect(page.getByText("DRAFT — not approved")).toBeVisible();
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(/^approved /)).toBeVisible();

  // global search (Ctrl+K)
  await page.keyboard.press("Control+k");
  await page.getByLabel("Search query").fill("KX-4471-B");
  await expect(page.getByRole("dialog").getByText(/KX-4471-B/).first()).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  expect(external, "the UI must not contact any external host").toEqual([]);
  expect(errors, "no runtime errors in the browser").toEqual([]);
});

test("administrator has no implicit access to case evidence", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("admin@e2e.local");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await expect(page.getByText("You are not a member of any active case.")).toBeVisible();
  await navTo(page, "System Administration");
  await expect(page.getByText("Model management")).toBeVisible();
  await expect(page.getByText("yolox-tiny-coco")).toBeVisible();
  await navTo(page, "Audit Logs");
  await page.getByRole("button", { name: "Verify hash chain" }).click();
  await expect(page.getByRole("status")).toContainText(/Audit chain intact/);
});

test("records: ledger patterns, identifier index and a filterable timeline", async ({ page }) => {
  const errors = watchErrors(page);
  const rec = ["ledger.csv", "vendors.csv", "staff_directory.csv", "calls.csv", "policy.txt", "invoice_elm.txt", "mail_1.txt", "mail_2.txt", "chats.csv"].map((f) => path.join(FIX, "records", f));
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await navTo(page, "Cases", { exact: true });
  await page.getByRole("button", { name: "New case" }).click();
  await page.getByLabel("Case number").fill(`REC-${Date.now()}`);
  await page.getByLabel("Title").fill("Elm Services payments (fictional)");
  await page.getByRole("button", { name: "Create case" }).click();
  await expect(page.getByRole("heading", { name: "Elm Services payments (fictional)" })).toBeVisible();
  // The case menu is five sections; only the one holding the current screen is open, the others open on a click.
  const side = page.getByRole("navigation", { name: "Primary" });
  for (const s of ["Case", "Evidence", "Analysis", "Reasoning", "Records"]) await expect(side.getByRole("button", { name: s, exact: true })).toBeVisible();
  await expect(side.getByRole("button", { name: "Case", exact: true })).toHaveAttribute("aria-expanded", "true");
  await expect(side.getByRole("link", { name: "Case Overview" })).toBeVisible();
  await expect(side.getByRole("link", { name: "Identifier Index" })).toHaveCount(0);
  await side.getByRole("button", { name: "Analysis", exact: true }).click();
  await expect(side.getByRole("link", { name: "Identifier Index" })).toBeVisible();
  await side.getByRole("button", { name: "Analysis", exact: true }).click();
  await expect(side.getByRole("link", { name: "Identifier Index" })).toHaveCount(0);
  await navTo(page, "Evidence Vault");
  await expect(side.getByRole("button", { name: "Evidence", exact: true })).toHaveAttribute("aria-expanded", "true");
  await page.getByLabel("Acquired by").fill("Ofc. E2E");
  await page.locator("input[type=file]").setInputFiles(rec);
  await expect(page.getByTestId("upload-progress")).toContainText("9 accepted, 0 rejected");
  await expect.poll(async () => page.locator("tbody tr").filter({ hasText: /Completed|Requires Review/ }).count(), { timeout: 180_000, intervals: [1500] }).toBe(9);
  await navTo(page, "Case Overview");
  await page.getByRole("button", { name: "Run comprehensive case analysis" }).click();
  await expect(page.getByText("10 of 10 analysis steps completed")).toBeVisible({ timeout: 180_000 });

  // Records & Ledgers: how columns were read, totals, and the patterns found in the rows
  await navTo(page, "Records & Ledgers");
  await expect(page.getByRole("heading", { name: "Records & Ledgers" })).toBeVisible();
  await expect(page.getByText("read as approved by").first()).toBeVisible();
  const patterns = page.getByTestId("record-patterns");
  await expect(patterns).toContainText("6 of 6 amounts for 'Elm Services'");
  await expect(patterns).toContainText("'555-0002' is recorded for 2 different parties: Elm Services, Sam Roe");
  await expect(patterns).toContainText("calls between 555-0002 and 555-0777");

  // Identifier Index: a number, every passage that mentions it, and what appears alongside it. No names of people by default.
  await navTo(page, "Identifier Index");
  await expect(page.getByRole("heading", { name: "Identifier Index" })).toBeVisible();
  await expect(page.getByRole("tab", { name: /People/ })).toBeVisible();                 // names are listed by default
  await page.getByRole("tab", { name: /Telephone numbers/ }).click();
  await page.getByLabel("Filter this list").fill("555-0002");
  await page.getByRole("button", { name: "Show mentions of 555-0002" }).click();
  await expect(page.getByTestId("entity-mentions")).toContainText("Elm Services");
  await expect(page.getByTitle("Telephone numbers: appears in 6 of the same passage(s)")).toContainText("555-0777");

  // Timeline: e-mails appear once each by default; record rows are one tick away and can be filtered
  await navTo(page, "Case Timeline");
  await expect(page.getByText("E-mail from Kim Yu to Ann Lee: Elm contract")).toBeVisible();
  await expect(page.getByText(/^Payment P9000/)).toHaveCount(0);
  await page.getByLabel(/Record entries/).check();
  await page.getByLabel("Filter events").fill("Elm Services");
  await expect(page.getByText("Payment P9000: Elm Services, 4900.00 (approved by Sam Roe)")).toBeVisible();
  await expect(page.getByText(/Unaccounted interval/)).toHaveCount(0);

  // Leads & Tasks: raised by a person from a finding, and not closed without a written outcome
  await navTo(page, "Investigative Findings");
  await page.getByRole("button", { name: /Finding 2: show details/ }).click();
  await page.getByRole("link", { name: "Add a task for this finding" }).click();
  await expect(page.getByRole("heading", { name: "Leads & Tasks" })).toBeVisible();
  await expect(page.getByLabel("What needs doing")).toHaveValue("Follow up F-2");
  await page.getByLabel("What needs doing").fill("Pull the six Elm Services invoices");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const tasks = page.getByTestId("task-list");
  await expect(tasks).toContainText("Pull the six Elm Services invoices");
  await expect(tasks).toContainText("F-2");

  // Case Briefing: where to start, assembled from what is recorded
  await navTo(page, "Case Briefing");
  await expect(page.getByRole("heading", { name: "Case Briefing" })).toBeVisible();
  await expect(page.getByTestId("read-first").locator("li").first()).toContainText("ledger.csv");
  await expect(page.getByText("Pull the six Elm Services invoices")).toBeVisible();

  // back to the task: closing needs an outcome
  await navTo(page, "Leads & Tasks");
  await page.getByRole("button", { name: "Done", exact: true }).click();
  await page.getByLabel("Outcome").fill("All six obtained; each is for a site visit at 4,9xx.");
  await page.getByRole("main").getByRole("button", { name: "Record", exact: true }).click();
  await expect(page.getByText("Nothing open.")).toBeVisible();

  // Unit Workspace: pick a kind of investigation, see the tools in order and what the case holds, set it for the case
  await navTo(page, "Unit Workspace");
  await page.getByLabel("Kind of investigation").selectOption("financial");
  await expect(page.getByTestId("workspace-tools").getByRole("listitem").first()).toContainText("Records & Ledgers");
  await expect(page.getByTestId("workspace-evidence")).toContainText(/Ledgers, bank statements or other payment records\s*\d+ in this case/);
  await expect(page.getByText("Give a vendor or person a fraud score")).toBeVisible();
  await page.getByRole("button", { name: "Use this for the case" }).click();
  await expect(page.getByText("This case is now set as:")).toContainText("This case is now set as: Financial crime and fraud.");

  // Messages & Contacts: the call log in this case gives a who-contacts-whom table
  await navTo(page, "Messages & Contacts");
  await expect(page.getByRole("heading", { name: "Messages & Contacts" })).toBeVisible();
  await expect(page.getByTestId("contact-table").filter({ hasText: "555-0777" })).toHaveCount(1);   // the call log's table
  await page.getByRole("list", { name: "Conversations" }).getByRole("button").first().click();
  const thread = page.getByTestId("thread");
  await expect(thread.getByRole("listitem")).toHaveCount(4);
  await expect(thread.getByRole("listitem").first()).toContainText("bring the Elm contract tomorrow");      // earliest by time, though third in the file
  await expect(thread.getByRole("listitem").first()).toContainText("marked deleted in the export");
  await page.getByLabel("Find words in this conversation").fill("parcel");
  await expect(thread).toContainText("0 of 4 message(s) contain those words");

  // Disclosure package: one download, recorded
  await navTo(page, "Reports");
  const dl = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download full package" }).click();
  expect((await dl).suggestedFilename()).toMatch(/^disclosure_REC-\d+_\d{4}-\d{2}-\d{2}\.zip$/);
  await expect(page.getByTestId("disclosure").getByRole("status")).toContainText("recorded in the custody log");

  // Redacted copy: protect a detail, see what would happen to each item, download the copy
  const red = page.getByTestId("redaction");
  await expect(red.getByText("Nothing is protected in this case yet")).toBeVisible();
  await red.getByLabel("Detail to protect").fill("Sam Roe");
  await red.getByRole("button", { name: "Protect" }).click();
  await expect(red.getByRole("list", { name: "Protected details" })).toContainText("Sam Roe");
  await expect(red.getByText("What a redacted copy would do:")).toBeVisible();
  await red.getByText("Item by item").click();
  await expect(red.getByRole("table")).toContainText("Redacted in place");
  const dl2 = page.waitForEvent("download");
  await red.getByRole("button", { name: "Download redacted copy" }).click();
  expect((await dl2).suggestedFilename()).toMatch(/^disclosure_REDACTED_REC-\d+_\d{4}-\d{2}-\d{2}\.zip$/);
  await expect(red.getByRole("status")).toContainText("Read it before it is released");
  await red.getByRole("button", { name: "Stop protecting Sam Roe" }).click();
  await expect(red.getByText("Nothing is protected in this case yet")).toBeVisible();
  expect(errors, errors.join("\n")).toEqual([]);
});

test("uploads carry on in the background while other screens are used", async ({ page }) => {
  const errors = watchErrors(page);
  const rec = ["ledger.csv", "vendors.csv", "staff_directory.csv", "calls.csv", "policy.txt", "invoice_elm.txt", "mail_1.txt", "mail_2.txt"].map((f) => path.join(FIX, "records", f));
  // slow each upload request down so the test can move around while files are still being sent
  await page.route("**/api/v1/evidence/upload", async (route) => { await new Promise((r) => setTimeout(r, 1500)); await route.continue(); });
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await navTo(page, "Cases", { exact: true });
  await page.getByRole("button", { name: "New case" }).click();
  const number = `BG-${Date.now()}`;
  await page.getByLabel("Case number").fill(number);
  await page.getByLabel("Title").fill("Background upload (fictional)");
  await page.getByRole("button", { name: "Create case" }).click();
  await expect(page.getByRole("heading", { name: "Background upload (fictional)" })).toBeVisible();
  await navTo(page, "Evidence Vault");
  await page.locator("input[type=file]").setInputFiles(rec);
  await expect(page.getByTestId("upload-progress")).toContainText("Uploading: 0 of 8 sent");

  // leave the screen at once: a different screen of the case, then out of the case altogether
  await navTo(page, "Case Timeline");
  await expect(page.getByRole("heading", { name: "Case Timeline" })).toBeVisible();
  const tray = page.getByTestId("upload-tray");
  await expect(tray).toContainText(/Uploading \d of 8/);
  await navTo(page, "Command Center");
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await expect(tray).toContainText("Uploading 5 of 8");                 // still progressing while elsewhere
  await expect(tray).toContainText("Upload finished", { timeout: 20_000 });

  // the tray says what happened and leads back to the case, where all eight files are
  await tray.click();
  const panel = page.getByRole("dialog", { name: "Uploads" });
  await expect(panel).toContainText("8 accepted, 0 rejected");
  await panel.getByRole("link", { name: number }).click();
  await expect(page.getByRole("heading", { name: "Evidence Vault" })).toBeVisible();
  await expect(page.getByTestId("upload-progress")).toContainText("8 accepted, 0 rejected");
  await expect(page.locator("tbody tr")).toHaveCount(8);
  expect(errors, errors.join("\n")).toEqual([]);
});
