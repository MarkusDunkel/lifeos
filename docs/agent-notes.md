# Agent notes

Short lessons from earlier runs (maintained by the agent, reviewed in the weekly retrospective).
- basedpyright: `uv run basedpyright` in `backend/` checks only `src`; after fixing old findings in a file run `uv run basedpyright --writebaseline` so the baseline shrinks (it never grows).
- import-linter counts lazy imports inside functions too; `uv run lint-imports --config <file>` lets you try contracts before turning them on.
- TypeScript 7 ships no JS compiler API: tools that need it (openapi-typescript) live in `frontend/tools/<name>/` with their own lock file and TypeScript 5.
- After an API change: `uv run python scripts/export_openapi.py` in `backend/`, then `npm run api:types` in `frontend/`; commit both files.
- Response models: a Pydantic `…Out` model with `from_attributes=True` next to the request models in the router, built with `model_validate(dataclass)`; the frontend derives its types from `Schemas["…Out"]` (see `features/notes`). Fields read from the vault can hold anything: coerce in a `BeforeValidator` instead of letting the response fail with 500.
- `gh pr edit` fails with the agent token (needs `read:org`); change a description with `gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -F body=@file.md`. The merge gate labels a pull request only once its base is `main`; stacked ones just show CI.
- Response models over service dicts: the unit fixtures miss cases real data has (an exam ahead gives fractional `examInDays`). Before pushing, call every endpoint of the area once against the seed vault (`git archive origin/t/24-preview-seed-vault seed/vault | tar -x -C /tmp/pv` while #26 is not on `main`) – a wrong field type is a 500 there, not a test failure.
- Local app for browser checks: `LIFEOS_VAULT_ROOT=… LIFEOS_AUTH_DISABLED=true LIFEOS_SESSION_SECRET=<40 chars> LIFEOS_STATIC_DIR=/work/frontend/dist uv run uvicorn --factory lifeos.main:create_app --port 8766` in `backend/`. Do not stop it with `pkill -f <pattern>`: the pattern matches your own shell.
- Areas the seed vault has no data for (project sheets, applications): build a throwaway copy of the vault in `/tmp` with invented files for the browser check. YAML written by hand gives typed values (an unquoted `date: 2026-11-01` is a date): coerce such fields to text in the response model (`Text` in `modules/sheets/router.py`).
