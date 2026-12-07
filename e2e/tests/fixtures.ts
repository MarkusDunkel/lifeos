import { test as base, expect, type Page } from "@playwright/test";

/**
 * Collects problems a user would call "an error": uncaught page errors and
 * failed API responses (4xx/5xx). Tests assert the list is empty.
 */
export const test = base.extend<{ problems: string[] }>({
  problems: async ({ page }, use) => {
    const problems: string[] = [];
    page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
    page.on("response", (r) => {
      if (r.url().includes("/api/") && r.status() >= 400) {
        problems.push(`${r.status()} ${r.request().method()} ${r.url()}`);
      }
    });
    await use(problems);
  },
});

export { expect };

/** Words that would mean the page shows an error instead of content. */
export const ERROR_TEXT = /\b(error|exception|failed|traceback|internal server)\b/i;

/**
 * Logs in with FACTORY_TEST_EMAIL / FACTORY_TEST_PASSWORD when the app shows a
 * login form; does nothing when login is disabled (previews).
 */
export async function loginIfNeeded(page: Page) {
  const password = page.locator('input[type="password"]');
  if (!(await password.isVisible().catch(() => false))) return;
  const email = process.env.FACTORY_TEST_EMAIL;
  const pass = process.env.FACTORY_TEST_PASSWORD;
  if (!email || !pass) throw new Error("login form shown but no test login configured");
  await page.locator('input[type="email"], input[name="email"]').first().fill(email);
  await password.fill(pass);
  await page.locator('button[type="submit"]').first().click();
  await password.waitFor({ state: "hidden" });
}

/** One screenshot per acceptance example, taken in the mobile project only. */
export async function evidence(page: Page, name: string) {
  if (test.info().project.name !== "mobile") return;
  await page.screenshot({ path: `screenshots/${name}.png`, fullPage: false });
}
