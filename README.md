# LifeOS

A self-hosted personal operating system: a web app over a plain Markdown vault where
I work together with AI agents — study notes, a knowledge hub, short-lived AI reports
("workspaces") with a feedback loop, and tasks synced with GitHub Issues & Projects.

> Status: in daily use by its author, built in reviewable increments (see [roadmap](#roadmap)).

## Ideas behind it

- **Files are the source of truth.** All content lives in a vault of Markdown/JSONL
  files, versioned with git. The app, Obsidian, VS Code and AI agents all work on the
  same files; one SQLite database (`.lifeos/lifeos.db`) holds bulk machine data such as
  the pool of job postings.
- **Data is separated from code by sensitivity.** This repository contains only code.
  The vault is a separate git repository, pushed only to its own private sync
  repository; secrets live in a third folder outside of any repository.
- **Ingest → AI-ready.** Connectors import data (`inbox/`) into the workbench (`ready/`),
  where humans and agents edit it. Tickets are the exception: they live on GitHub only,
  and the app and its agents read and write them there.
- **Agents are reviewable.** Every agent run is committed to the vault's git history, so
  each change can be inspected and reverted.

## Features

| Area | Status |
|---|---|
| Login, routing, mobile layout (installable PWA) | ✅ |
| Knowledge hub: tree, Markdown view/edit, `[[wikilinks]]`, backlinks, full-text search | ✅ |
| Notes: tasks & info in a filterable, sortable grid (JSON Lines) | ✅ |
| Workspaces: AI reports with in-app feedback rounds (md4h-compatible) | ✅ |
| Agents: AI teammates defined as Markdown files in the vault; they take tickets from a board, work in fixed steps (research, write, separate review), commit every result to the vault and hand it back for review | ✅ |
| Review loop: comments on an agent's result go back to the agent as instructions; facts from them are kept for later runs | ✅ |
| Sent: every sent application with its facts, to download as a ZIP exactly as it went out (cover letter, CV, project sheet version, certificates; three ways to split the PDFs) | ✅ |
| Project sheets: one-page project overviews in versions, forkable; PDFs and certificates live in a file store outside git | ✅ |
| Control room: every automatic flow as a chain of source → process → dataset → actionable, with status lights and token use | ✅ |
| Tickets: GitHub Issues + Projects v2 boards as the place where the owner and the AI teammates work together | ✅ |
| Presentations: text mirror of OneDrive PowerPoints, one click opens PowerPoint for the web | ✅ |
| Moodle: course materials (PDF, slides, documents, pages) as searchable text mirrors | ✅ |
| University tasks: the study planner turns Moodle and Teams material into tickets on the University board | ✅ |

## Architecture

```
lifeos/
├── app/      ← this repo (public): FastAPI backend, React frontend, Docker
├── vault/    ← private data, git; pushed only to a private sync repo (pre-push hook)
└── deploy/   ← .env with secrets, not versioned
```

- **Backend:** Python 3.12+, FastAPI, Pydantic, SQLite (FTS5) — `backend/`
- **Frontend:** React 19, TypeScript, Vite, TanStack Router & Query, Tailwind CSS — `frontend/`
- **Runtime:** one Docker image; the vault is bind-mounted.

More in [docs/architecture.md](docs/architecture.md) and [docs/vault.md](docs/vault.md).

## Getting started

Requirements: Docker, or Python 3.12+ with [uv](https://docs.astral.sh/uv/) and Node 22+.

```bash
mkdir lifeos && cd lifeos
git clone https://github.com/<you>/lifeos.git app
mkdir deploy && cp app/docker/env.example deploy/.env

cd app/backend
uv run lifeos init-vault ../../vault      # vault skeleton + git + push block
uv run lifeos secret                      # -> LIFEOS_SESSION_SECRET
uv run lifeos hash-password               # -> LIFEOS_PASSWORD_HASH

cd .. && docker compose up --build        # http://127.0.0.1:8000
```

### Development

```bash
# backend (http://127.0.0.1:8000)
cd backend
# login off: LIFEOS_SESSION_SECRET may be left out (a random one is used per start)
export LIFEOS_VAULT_ROOT=../../vault LIFEOS_AUTH_DISABLED=true
uv run lifeos serve --reload
# with login on (no LIFEOS_AUTH_DISABLED) the secret is mandatory, at least 32 characters:
#   export LIFEOS_SESSION_SECRET=$(uv run lifeos secret) LIFEOS_PASSWORD_HASH=...

# frontend with hot reload (http://localhost:5173, proxies /api)
cd frontend && npm install && npm run dev

# tests
cd backend && uv run pytest
cd frontend && npm test
```

No vault at hand? `seed/vault/` is a small synthetic one: copy it somewhere and point
`LIFEOS_VAULT_ROOT` at the copy. `LIFEOS_PREVIEW=1` adds the banner pull request previews
show (see "Preview mode" in [docs/architecture.md](docs/architecture.md#preview-mode)).

## Roadmap

Development happens in review gates; each gate is usable on its own. The gates below are
done; later increments (control room, planners, the job pipeline with its two learning loops) are described in
[docs/architecture.md](docs/architecture.md).

1. **R1** Foundation + knowledge hub
2. **R2** Notes
3. **R3** Workspaces with in-app feedback
4. **R4** Agents: board teammates with review and git commits
5. **R5** GitHub Issues & Projects sync
6. **R6** 24/7 operation: schedules, backups, deployment guide
7. **R7** Presentations: OneDrive PowerPoint mirror
8. **R8** Moodle: course materials (R8a) and deadlines as issues (R8b)

## License

MIT
