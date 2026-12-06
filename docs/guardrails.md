# Guard rails

Checks that turn the architecture into something CI can refuse. Each one runs in
`.github/workflows/ci.yml`; a red check blocks the merge. Never loosen one to get a change
through: fix the code instead (loosening needs the owner's approval, class `stopp`).

| Check | What it refuses | Run locally |
|---|---|---|
| Typing (backend) | `basedpyright` in strict mode refuses new code without type annotations or with unknown types; old findings are frozen in `backend/.basedpyright/baseline.json`. | `cd backend && uv run basedpyright` |
| Architecture (backend) | `import-linter` refuses imports that break the contracts in `backend/pyproject.toml` (`[tool.importlinter]`), e.g. a core module importing a router. | `cd backend && uv run lint-imports` |
| API contract (backend) | `export_openapi.py --check` refuses a backend change to routes or request/response models when `openapi.json` at the repo root was not regenerated. | `cd backend && uv run python scripts/export_openapi.py --check` (rewrite: without `--check`) |
| API contract (frontend) | `api:check` refuses an `openapi.json` whose generated types `frontend/src/api/schema.gen.ts` were not regenerated. | `cd frontend && npm run api:setup && npm run api:check` (rewrite: `npm run api:types`) |
| Architecture (frontend) | `dependency-cruiser` refuses import cycles, unresolvable imports, imports of pages (`src/routes`), building blocks in `components/ui` that import app code, and building blocks imported past `components/ui/index.ts`. | `cd frontend && npm run depcruise:setup && npm run depcruise` |
| Typing (frontend) | TypeScript `strict` refuses implicit `any`, unchecked `null` and unused code. | `cd frontend && npm run typecheck` |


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

Target rules that do not hold yet (each one is a ticket; the pull request that makes it hold
turns it on):
- `core` imports nothing from `agents`, `modules` or `connectors` (ticket #31).
- `connectors` import nothing from `modules` or `agents` (ticket #32).

## API contract

- The backend is the source: FastAPI builds `openapi.json` from the routes and their Pydantic
  models. The frontend types are generated from that file, never written by hand.
- After an API change: `cd backend && uv run python scripts/export_openapi.py`, then
  `cd frontend && npm run api:types`, and commit `openapi.json` and `schema.gen.ts` with the change.
- New and touched API calls in the frontend use `client` from `frontend/src/api/client.ts`
  (`openapi-fetch`): path, parameters and body are checked against the contract. Older calls
  still use `lib/api.ts`; they move over area by area (ticket #34).
- The generator lives in `frontend/tools/openapi-typescript/` with its own lock file, because it
  needs the TypeScript 5 compiler API and the app uses TypeScript 7.

## Frontend import rules

Rules in `frontend/.dependency-cruiser.cjs`, all holding today:
- No import cycles; every import resolves.
- Pages (`src/routes`) are imported only by the generated route tree, never by other code.
- `components/ui` is a leaf: it imports no pages, features or other components.
- Outside `components/ui`, building blocks come from `components/ui` (its `index.ts`).

Not a rule: features (`src/features/*`) may import each other (32 such imports today, e.g.
`reviews` uses `knowledge/MarkdownView`). dependency-cruiser lives in
`frontend/tools/dependency-cruiser/` for the same TypeScript 5 reason as the API generator.
