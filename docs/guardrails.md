# Guard rails

Checks that turn the architecture into something CI can refuse. Each one runs in
`.github/workflows/ci.yml`; a red check blocks the merge. Never loosen one to get a change
through: fix the code instead (loosening needs the owner's approval, class `stopp`).

| Check | What it refuses | Run locally |
|---|---|---|
| Typing (backend) | `basedpyright` in strict mode refuses new code without type annotations or with unknown types; old findings are frozen in `backend/.basedpyright/baseline.json`. | `cd backend && uv run basedpyright` |
| Typing (frontend) | TypeScript `strict` refuses implicit `any`, unchecked `null` and unused code. | `cd frontend && npm run typecheck` |

Planned (ticket #25, one pull request each): import contracts (`import-linter`), API contract
(`openapi.json` with `--check`, generated frontend types), `dependency-cruiser` in the frontend.

## Typing baseline

- The baseline lists findings that existed when strict mode was turned on (2026-12-06: 2787).
  It may only shrink.
- When you touch a file with old findings, fix them and rewrite the baseline:
  `cd backend && uv run basedpyright --writebaseline`. Commit the smaller file with the change.
- A new finding is never added to the baseline. If a third-party library has no types, wrap it
  in a small typed function instead of silencing the check.
- `# type: ignore` / `# pyright: ignore[rule]` only with a comment that says why.
- Scope: `backend/src`. Tests are not type-checked yet.
