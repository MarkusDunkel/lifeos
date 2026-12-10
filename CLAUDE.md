# LifeOS app — working rules

- This repository is **public**. Never add personal data, real names, local paths,
  tokens or vault content — including in tests, fixtures, docs and commit messages.
  Anything specific comes from `deploy/.env` (`LIFEOS_*` variables).
- Code, comments, docs and UI text are in English.
- Backend: `cd backend && uv run pytest && uv run ruff check src tests && uv run ruff format src tests && uv run basedpyright`.
- Frontend pages are built from `frontend/src/components/ui` (Button, Card, Page, PageHeader,
  Tabs, Notice, QueryState, Drawer, Dialog) and the `accent-*` colour token; do not copy
  button, card or field classes into a page.
- Frontend: `cd frontend && npm run build && npm test`. On Windows run vitest from a path
  with an upper-case drive letter (`C:\...`), otherwise it fails with "reading 'config'".
- Every request path goes through `lifeos.core.vault.Vault.resolve(..., zone=...)`;
  writes use `write_checked` (revision check) or `write_atomic`.
- Vault layout and workspace rules: `docs/vault.md`. Architecture: `docs/architecture.md`.
  Guard rails (typing, import and API contracts): `docs/guardrails.md`.

## Software Factory
Since 2026-12-06 app code is built by the Software Factory: its agent works tickets of the board
"LifeOS Code" through pull requests (rules: `/opt/factory/PROTOCOL.md`). Interactive sessions and the
LifeOS manager do not change app code any more; they open an issue with the label `factory-todo`.
The owner can ask a session to make a change directly instead (as on 2026-12-10, the knowledge
folder and the learning agent of the application process): such a change is pushed to `main`
and handed to the host deployer by a request file, and the session runs the checks below itself.
- Trunk and deploy branch: `main`. The factory's merge gate merges and hands the commit to the host
  deployer (`ops/deployer.py`), which builds, checks `/api/health` and rolls back on failure.
- The repository is public: the merge gate refuses pull requests that add lines from the host's
  private pattern list. Never put personal data in code, tests, fixtures, commits or tickets.
- Previews (`lifeos-code-pr<N>.markusdunkel.at`) run only the `web` service with a clean env: no
  production keys, login disabled (`LIFEOS_AUTH_DISABLED=true`), a synthetic vault copied from
  `seed/vault/` (keep it small and invented), empty state. Outside services are unreachable there –
  every connector must cope with missing credentials.
- Checks before ready: `uv run ruff check src tests && uv run ruff format --check src tests && uv run basedpyright &&
  uv run pytest -q` in `backend/`, `npm run build && npm test` in `frontend/`, and
  `python3 scripts/spec_trace.py`.
- Changes to the vault layout (`core/vault`) and to `lifeos.db` are treated like migrations
  (class lesen); anything that writes to outside services (mail, calendar, messages) is stopp.
- Requirement tree in `spec/` (format `spec/README.md`), recovered area by area when an area is touched.
