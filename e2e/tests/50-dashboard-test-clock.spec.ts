import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { login } from "../support/login";

const BACKEND = path.resolve(__dirname, "../../backend");
const SUPPORT = path.resolve(__dirname, "../support");
const TEST_ID = "tests/test_jobs_loops.py::test_dashboard_counts_per_source_and_the_learning_curve";

function hasUv(): boolean {
  try {
    execFileSync("uv", ["--version"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

test.describe("#50 job dashboard test is independent of today's date", () => {
  test("#50 AK-1: dashboard backend test passes on any day after 2026-12-07", async ({}, info) => {
    test.skip(info.project.name !== "desktop", "backend check runs once");
    test.skip(!existsSync(BACKEND) || !hasUv(), "needs the backend checkout and uv");
    test.setTimeout(300_000);
    // The clock is moved for the whole pytest session; on main before the fix
    // every one of these days after 2026-12-07 failed.
    const days = [
      "2026-12-07T09:00:00+01:00",
      "2026-12-08T10:00:00+01:00",
      "2027-01-15T12:00:00+01:00",
      "2027-06-30T23:30:00+02:00",
      "2028-02-29T08:00:00+01:00",
    ];
    for (const day of days) {
      const out = execFileSync(
        "uv",
        ["run", "--with", "time-machine", "pytest", "-q", "-p", "travel_plugin", TEST_ID],
        {
          cwd: BACKEND,
          env: { ...process.env, TRAVEL_TO: day, PYTHONPATH: SUPPORT },
          encoding: "utf8",
        },
      );
      expect(out, `pytest on ${day}`).toMatch(/1 passed/);
    }
  });

  test("#50 AK-2: start page shows the app as before", async ({ page }, info) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await login(page, "/");
    await expect(page).toHaveTitle("LifeOS");
    for (const label of ["Plan", "Knowledge", "Jobs", "Settings"]) {
      await expect(page.getByRole("link", { name: label, exact: true }).first()).toBeAttached();
    }
    // The area whose test changed still loads.
    await page.goto("/jobs");
    await page.waitForLoadState("networkidle");
    await expect(page.getByText(/something went wrong|unexpected error/i)).toHaveCount(0);
    await page.goto("/");
    await page.waitForLoadState("networkidle");
    await expect(page).toHaveURL(/\/knowledge$/);
    await expect(page.getByText("Pick a note on the left")).toBeAttached();
    expect(errors).toEqual([]);
    if (info.project.name === "mobile") {
      await page.screenshot({ path: "screenshots/AK-2.png", fullPage: false });
    }
  });
});
