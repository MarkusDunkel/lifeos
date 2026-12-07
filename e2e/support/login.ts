import type { Page } from "@playwright/test";

/**
 * Logs in when the app shows a login form. Previews run with login disabled,
 * so this is a no-op there. Credentials come from FACTORY_TEST_EMAIL / FACTORY_TEST_PASSWORD.
 */
export async function login(page: Page, path = "/"): Promise<void> {
  await page.goto(path);
  await page.waitForLoadState("networkidle");
  const password = page.locator('input[type="password"]');
  if ((await password.count()) === 0) return;
  const email = process.env.FACTORY_TEST_EMAIL;
  const secret = process.env.FACTORY_TEST_PASSWORD;
  if (!email || !secret) throw new Error("Login form shown but FACTORY_TEST_EMAIL/PASSWORD not set");
  await page.locator('input[type="email"], input[name="email"], input[name="username"]').first().fill(email);
  await password.fill(secret);
  await password.press("Enter");
  await page.waitForLoadState("networkidle");
}
