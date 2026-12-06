#!/usr/bin/env python3
"""Trace check: every acceptance example of a built node in spec/ has an acceptance test in e2e/.

    python3 scripts/spec_trace.py            (from the repository root; CI runs it)

A node is a Markdown file under spec/ with front matter `id:` and `status:`. Its examples are the lines
`- AK-<n>: …` in the section `## Akzeptanzbeispiele`. For `status: gebaut` each example needs a Playwright
test whose title contains `<id> AK-<n>` (e.g. `test('FN-01.02 AK-1: name is required', …)`).
Fails on missing tests and on duplicate ids. Prints the tree's coverage either way.
"""
from __future__ import annotations

import pathlib
import re
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
AK = re.compile(r"^\s*-\s*(?:[A-Z]{2}-[\d.]+\s+)?AK-(\d+)\b", re.M)


def nodes():
    for path in sorted((ROOT / "spec").rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        m = FRONT.match(text)
        if not m:
            continue
        meta = dict(re.findall(r"^(\w+):\s*(.*?)\s*(?:#.*)?$", m.group(1), re.M))
        if "id" not in meta:
            continue
        section = re.search(r"^## Akzeptanzbeispiele\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
        examples = sorted({int(n) for n in AK.findall(section.group(1))}) if section else []
        yield path.relative_to(ROOT).as_posix(), meta["id"], meta.get("status", "entwurf"), examples


def test_titles() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "e2e").rglob("*.spec.ts")
                     if "node_modules" not in p.parts) if (ROOT / "e2e").exists() else ""


def main() -> int:
    if not (ROOT / "spec").exists():
        print("no spec/ yet – nothing to trace")
        return 0
    found = list(nodes())
    tests = test_titles()
    problems = []
    for id_, count in Counter(n[1] for n in found).items():
        if count > 1:
            problems.append(f"id {id_} is used by {count} nodes")
    missing = 0
    for path, id_, status, examples in found:
        if status != "gebaut":
            continue
        if not examples:
            problems.append(f"{path}: status gebaut, but no acceptance examples")
        for n in examples:
            if not re.search(rf"{re.escape(id_)} AK-{n}\b", tests):
                problems.append(f"{path}: {id_} AK-{n} has no test in e2e/ (title must contain '{id_} AK-{n}')")
                missing += 1
    by_status = Counter(n[2] for n in found)
    print(f"spec/: {len(found)} nodes - " + ", ".join(f"{k} {v}" for k, v in sorted(by_status.items())))
    if problems:
        print("\n".join(f"  - MISSING: {p}" for p in problems))
        print("A built node needs a test per acceptance example. Write the test, or set the node back to "
              "'bestand' with a reason in the pull request.")
        return 1
    print("  ok: every example of a built node has a test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
