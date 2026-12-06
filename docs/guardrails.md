# Guard rails

Checks that turn the architecture into something CI can refuse. Each one runs in
`.github/workflows/ci.yml`; a red check blocks the merge. Never loosen one to get a change
through: fix the code instead (loosening needs the owner's approval, class `stopp`).

| Check | What it refuses | Run locally |
|---|---|---|
| Typing (backend) | `basedpyright` in strict mode refuses new code without type annotations or with unknown types; old findings are frozen in `backend/.basedpyright/baseline.json`. | `cd backend && uv run basedpyright` |
| Architecture (backend) | `import-linter` refuses imports that break the contracts in `backend/pyproject.toml` (`[tool.importlinter]`), e.g. a core module importing a router. | `cd backend && uv run lint-imports` |
| Typing (frontend) | TypeScript `strict` refuses implicit `any`, unchecked `null` and unused code. | `cd frontend && npm run typecheck` |

Planned (ticket #25, one pull request each): API contract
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

## Import contracts

Rules that hold today:
- Nothing imports the app entry point `lifeos.main`.
- Routers are entry points: no package imports a `router` module; only `lifeos.main` mounts them.
- Domain code (`core`, `connectors`, `modules`, `agents`) does not import `worker`, `mcp_server`
  or `cli`.
- `core` is the lowest layer: it imports nothing from `agents`, `modules` or `connectors`.
  What the core needs from above is passed in (example: `MediaReader(later=...)`).

- `connectors` only talk to the outside world: they import nothing from `modules` or `agents`.
  Shared data types live in `core` (example: `lifeos.core.postings`); what a connector needs
  from the agents is built by the caller and passed in (example:
  `build_whatsapp(settings, vault, *build_reader(settings, vault))`).

Target rules that do not hold yet (each one is a ticket; the pull request that makes it hold
turns it on): none at the moment.
