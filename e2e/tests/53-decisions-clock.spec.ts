import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { login } from "../support/login";

const BACKEND = path.resolve(__dirname, "../../backend");
const SUPPORT = path.resolve(__dirname, "../support");
const DASHBOARD_TEST =
  "tests/test_jobs_loops.py::test_dashboard_counts_per_source_and_the_learning_curve";

function hasBackend(): boolean {
  if (!existsSync(BACKEND)) return false;
  try {
    execFileSync("uv", ["--version"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

type ProbeResult = {
  returned: { at: string };
  stored: { at: string; job_id: string }[];
  before: string;
  after: string;
};

function probe(mode: "fixed" | "real"): ProbeResult {
  const out = execFileSync("uv", ["run", "python", path.join(SUPPORT, "decisions_probe.py"), mode], {
    cwd: BACKEND,
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").pop() as string) as ProbeResult;
}

/** Evidence screenshot (mobile): the checked result rendered as a small page. */
async function evidence(page: Page, name: string, title: string, body: string): Promise<void> {
  await page.setContent(
    `<html><body style="font-family:sans-serif;padding:16px"><h3>${title}</h3><pre style="white-space:pre-wrap">${body
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")}</pre></body></html>`,
  );
  await page.screenshot({ path: `screenshots/${name}.png` });
}

test.describe("#53 Decisions takes an injectable clock", () => {
  test.beforeEach(({}, info) => {
    test.skip(!hasBackend(), "needs the backend checkout and uv");
    test.setTimeout(300_000);
    void info;
  });

  test("#53 AK-1: a decision built with a fixed clock is stamped with that time", async ({ page }, info) => {
    const r = probe("fixed");
    expect(r.returned.at).toBe("2026-11-30T09:00:00+00:00");
    expect(r.stored).toHaveLength(1);
    expect(r.stored[0].at).toBe("2026-11-30T09:00:00+00:00");
    if (info.project.name === "mobile") {
      await evidence(page, "AK-1", "AK-1: Decisions(vault, clock=fixed).add()", JSON.stringify(r, null, 2));
    }
  });

  test("#53 AK-2: without a clock the decision carries the current time", async ({ page }, info) => {
    const r = probe("real");
    const at = Date.parse(r.returned.at);
    expect(at).toBeGreaterThanOrEqual(Date.parse(r.before) - 1000);
    expect(at).toBeLessThanOrEqual(Date.parse(r.after) + 1000);
    expect(r.stored[0].at).toBe(r.returned.at);
    // Operation unchanged: the jobs area of the preview still loads without errors.
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await login(page, "/jobs");
    await page.goto("/jobs");
    await page.waitForLoadState("networkidle");
    await expect(page.getByText(/something went wrong|unexpected error/i)).toHaveCount(0);
    const dash = await page.request.get("/api/jobsearch/dashboard");
    expect(dash.status()).toBe(200);
    expect(errors).toEqual([]);
    if (info.project.name === "mobile") {
      await page.screenshot({ path: "screenshots/AK-2-preview.png" });
      await evidence(
        page,
        "AK-2",
        "AK-2: Decisions(vault).add() without clock",
        JSON.stringify(r, null, 2) + "\n\nPreview /jobs loaded, /api/jobsearch/dashboard → 200",
      );
    }
  });

  test("#53 AK-3: no datetime monkeypatch left and the dashboard test is green on any date", async ({ page }, info) => {
    const src = readFileSync(path.join(BACKEND, "tests/test_jobs_loops.py"), "utf8");
    expect(src).not.toContain('monkeypatch.setattr("lifeos.modules.jobsearch.decisions.datetime"');
    const days = [
      "2026-12-07T09:00:00+01:00",
      "2026-12-14T10:00:00+01:00",
      "2027-01-15T12:00:00+01:00",
      "2027-06-30T23:30:00+02:00",
      "2028-02-29T08:00:00+01:00",
    ];
    const lines: string[] = [];
    // The real clock is moved for the whole pytest session.
    for (const day of days) {
      const out = execFileSync(
        "uv",
        ["run", "--with", "time-machine", "pytest", "-q", "-p", "travel_plugin", DASHBOARD_TEST],
        { cwd: BACKEND, env: { ...process.env, TRAVEL_TO: day, PYTHONPATH: SUPPORT }, encoding: "utf8" },
      );
      expect(out, `pytest on ${day}`).toMatch(/1 passed/);
      lines.push(`${day}: ${out.trim().split("\n").pop()}`);
    }
    if (info.project.name === "mobile") {
      await evidence(
        page,
        "AK-3",
        "AK-3: no monkeypatch on decisions.datetime; dashboard test on 5 dates",
        "grep monkeypatch.setattr(\"lifeos.modules.jobsearch.decisions.datetime\" → 0 hits\n\n" + lines.join("\n"),
      );
    }
  });
});
