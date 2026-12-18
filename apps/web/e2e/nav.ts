import type { Page } from "@playwright/test";
import { sectionOf } from "../lib/nav";

/** Click a sidebar link the way a person does: open its section first when it is closed. */
export async function navTo(page: Page, label: string, opts: { exact?: boolean } = {}) {
  const nav = page.getByRole("navigation", { name: "Primary" });
  const section = sectionOf(label);
  if (section) {
    const button = nav.getByRole("button", { name: section, exact: true });
    if ((await button.getAttribute("aria-expanded")) === "false") await button.click();
  }
  await nav.getByRole("link", { name: label, exact: opts.exact }).click();
}
