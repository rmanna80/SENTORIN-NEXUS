import { defineConfig } from "@playwright/test";

/* End-to-end tests drive the real UI against a real API + worker (no mocks).
   Start the stack first: scripts/e2e_stack.sh (see docs/deployment/testing.md). */
export default defineConfig({
  testDir: "./e2e",
  timeout: 240_000,
  expect: { timeout: 20_000 },
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://localhost:3000",
    channel: process.env.E2E_BROWSER_CHANNEL || "chrome",
    headless: true,
    screenshot: "only-on-failure",
    viewport: { width: 1600, height: 950 },
    launchOptions: { args: ["--no-sandbox"] },
  },
});
