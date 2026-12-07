import { test, expect, ERROR_TEXT, evidence } from "./fixtures";

const NAV = ["Plan", "Knowledge", "Notes", "Study", "Control", "Settings"];

test("#24 AK-1: start page opens without login and without an error", async ({ page, problems }) => {
  await page.goto("/");
  // No login form: the interface itself is shown.
  await expect(page.getByRole("link", { name: "Knowledge", exact: true }).first()).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  for (const item of NAV) {
    await expect(page.getByRole("link", { name: item, exact: true }).first()).toBeAttached();
  }
  await page.waitForLoadState("networkidle");
  await expect(page.locator("body")).not.toHaveText(ERROR_TEXT);
  expect(problems).toEqual([]);
  await evidence(page, "AK-1");
});

test("#24 AK-2: knowledge shows the invented pages from seed/vault", async ({ page, problems }) => {
  await page.goto("/knowledge");
  for (const entry of ["Projekte", "Rezepte", "Willkommen"]) {
    await expect(page.getByText(entry, { exact: true }).locator("visible=true").first()).toBeVisible();
  }
  await page.goto("/knowledge/Projekte/Hochbeet.md");
  await expect(page.getByRole("heading", { name: "Hochbeet" }).first()).toBeVisible();
  await expect(page.getByText("Lärchenbretter")).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(problems).toEqual([]);
  await evidence(page, "AK-2");
});

test("#24 AK-3: study page shows the small question bank from seed/vault", async ({ page, problems }) => {
  await page.goto("/study");
  await expect(page.getByText("Astronomie für Einsteiger").first()).toBeVisible();
  await expect(page.getByText("Sonnensystem").first()).toBeVisible();
  await expect(page.getByText("Sterne", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/0\/5/).first()).toBeVisible();

  await page.getByText("Astronomie für Einsteiger").first().click();
  await expect(page).toHaveURL(/\/study\/Astronomie/);
  await page.getByRole("button", { name: /^Questions/ }).first().click();
  await expect(page).toHaveURL(/tab=questions/);
  await expect(page.getByText("All 5").first()).toBeVisible();
  for (const card of ["Größter Planet", "Astronomische Einheit", "Energiequelle eines Sterns"]) {
    await expect(page.getByText(card, { exact: true }).first()).toBeVisible();
  }
  await page.getByText("Größter Planet", { exact: true }).first().scrollIntoViewIfNeeded();
  await page.waitForLoadState("networkidle");
  expect(problems).toEqual([]);
  await evidence(page, "AK-3");
});

test("#24 AK-4: pages that need outside services say not connected / not set up instead of an error", async ({
  page,
  problems,
}) => {
  const notConnected = /not connected|not set up/i;

  // Calendar: planner and the Calendars tab.
  await page.goto("/plan");
  await expect(page.getByText(/Not connected: the planner/).first()).toBeVisible();
  await expect(page.getByText(/Daily limit reached/)).toHaveCount(0);
  await page.getByText("Calendars", { exact: true }).first().click();
  await expect(page.getByText(/^Not set up\./).first()).toBeVisible();
  await expect(page.locator("main")).not.toHaveText(ERROR_TEXT);

  // Applications: jobs and sent applications. They have no page-specific notice;
  // the preview banner ("... are not connected") is the notice there.
  for (const path of ["/jobs", "/sent"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await expect(page.locator("body")).toHaveText(notConnected);
    await expect(page.locator("main")).not.toHaveText(ERROR_TEXT);
  }

  // Control room: outside sources are marked "not set up".
  await page.goto("/control");
  await expect(page.getByText("not set up", { exact: true }).locator("visible=true").first()).toBeVisible();
  // The legend explains "failed"; the page itself must report no problem.
  await expect(page.getByText("All green").first()).toBeVisible();
  await expect(page.getByText("Problems (0)").locator("visible=true").first()).toBeVisible();
  await page.waitForLoadState("networkidle");

  expect(problems).toEqual([]);
  await page.goto("/plan");
  await expect(page.getByText(/Not connected: the planner/).first()).toBeVisible();
  await evidence(page, "AK-4");
});

test("#24 AK-5: every page shows a Preview notice at the top", async ({ page, problems }) => {
  // Every entry of the navigation.
  const paths = [
    "/plan", "/knowledge", "/notes", "/workspaces", "/reviews", "/study", "/moodle",
    "/jobs", "/career", "/sent", "/sheets", "/agents", "/control", "/settings",
  ];
  for (const path of paths) {
    await page.goto(path);
    const notice = page.getByText(/^Preview – invented data/).first();
    await expect(notice, path).toBeVisible();
    await expect(notice, path).toContainText("not connected");
    const box = await notice.boundingBox();
    expect(box, path).not.toBeNull();
    expect(box!.y, `${path}: notice at the top`).toBeLessThan(200);
    await page.waitForLoadState("networkidle");
    // The control room's legend explains the word "failed"; AK-4 checks that page.
    if (path !== "/control") await expect(page.locator("main"), path).not.toHaveText(ERROR_TEXT);
  }
  expect(problems).toEqual([]);
  await page.goto("/knowledge");
  await evidence(page, "AK-5");
});
