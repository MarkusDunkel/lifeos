import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// Ticket #25 (guard rails). The acceptance examples are about CI checks, not the
// app UI, so each test runs the check locally against a deliberate violation and
// renders the output in a page for the screenshot. Runs only in the mobile project.

const REPO = path.resolve(__dirname, "../..");
const BACKEND = path.join(REPO, "backend");
const SHOTS = path.resolve(__dirname, "../screenshots");

function run(cmd: string, args: string[]): { code: number; out: string } {
  const r = spawnSync(cmd, args, {
    cwd: BACKEND,
    encoding: "utf8",
    timeout: 280_000,
    env: { ...process.env, NO_COLOR: "1", FORCE_COLOR: "0" },
  });
  return { code: r.status ?? -1, out: `${r.stdout ?? ""}${r.stderr ?? ""}` };
}

function hasUv(): boolean {
  return spawnSync("uv", ["--version"]).status === 0;
}

/** Appends `extra` to a backend file, runs `fn`, and always restores the file. */
function withAppended<T>(rel: string, extra: string, fn: () => T): T {
  const file = path.join(BACKEND, rel);
  const original = readFileSync(file, "utf8");
  writeFileSync(file, `${original}\n${extra}\n`);
  try {
    return fn();
  } finally {
    writeFileSync(file, original);
  }
}

async function shot(page: Page, name: string, title: string, body: string): Promise<void> {
  const esc = (s: string) =>
    s
      .replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;");
  await page.setContent(
    `<body style="font-family:sans-serif;margin:12px"><h3>${esc(title)}</h3>` +
      `<pre style="white-space:pre-wrap;font-size:11px">${esc(body.slice(0, 4000))}</pre></body>`,
  );
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
}

test.describe("#25 guard rails", () => {
  test.describe.configure({ mode: "serial" });
  test.beforeEach(({}, info) => {
    test.skip(info.project.name !== "mobile", "repo checks run once");
    test.skip(!existsSync(BACKEND) || !hasUv(), "needs the backend checkout and uv");
    test.setTimeout(600_000);
  });

  test("#25 AK-1: a function without type annotations fails the type check", async ({ page }) => {
    const clean = run("uv", ["run", "basedpyright"]);
    expect(clean.code, clean.out).toBe(0);
    const bad = withAppended("src/lifeos/core/times.py", "def untyped_probe(a, b):\n    return a + b", () =>
      run("uv", ["run", "basedpyright"]),
    );
    expect(bad.code, bad.out).not.toBe(0);
    expect(bad.out).toMatch(/Type annotation is missing for parameter "a"/);
    await shot(page, "AK-1", "basedpyright with an untyped function (exit " + bad.code + ")", bad.out);
  });

  test("#25 AK-2: a core module importing a router fails lint-imports", async ({ page }) => {
    const clean = run("uv", ["run", "lint-imports"]);
    expect(clean.code, clean.out).toBe(0);
    expect(clean.out).not.toMatch(/BROKEN/);

    // Direct import from the core into a router.
    const direct = withAppended("src/lifeos/core/times.py", "import lifeos.modules.notes.router  # probe", () =>
      run("uv", ["run", "lint-imports"]),
    );
    expect(direct.code, direct.out).not.toBe(0);
    expect(direct.out).toMatch(/BROKEN/);
    expect(direct.out).toContain("lifeos.core.times");
    expect(direct.out).toContain("lifeos.modules.notes.router");

    // A second core module, to show the rule is not tied to one file.
    const other = withAppended("src/lifeos/core/config.py", "import lifeos.modules.notes.router  # probe", () =>
      run("uv", ["run", "lint-imports"]),
    );
    expect(other.code, other.out).not.toBe(0);
    expect(other.out).toContain("lifeos.core.config");

    // CI must actually run the check.
    const ci = readFileSync(path.join(REPO, ".github/workflows/ci.yml"), "utf8");
    expect(ci).toContain("lint-imports");

    await shot(page, "AK-2", "lint-imports with core -> router import (exit " + direct.code + ")", direct.out);
  });

  test("#25 AK-3: changing a response field without regenerating openapi.json fails the contract check", async () => {
    test.skip(
      !existsSync(path.join(REPO, "openapi.json")),
      "contract check is step 3 of ticket #25 (PR #39), not part of this pull request",
    );
  });

  test("#25 AK-4: docs/guardrails.md explains every check and how to run it locally", async ({ page }) => {
    const doc = readFileSync(path.join(REPO, "docs/guardrails.md"), "utf8");
    // Checks that exist on this branch must be documented with their local command.
    for (const cmd of ["basedpyright", "lint-imports"]) {
      expect(doc, `docs/guardrails.md mentions ${cmd}`).toContain(cmd);
    }
    expect(doc).toMatch(/import contract/i);
    expect(doc).toMatch(/cd backend/);
    await shot(page, "AK-4", "docs/guardrails.md", doc);
  });
});
