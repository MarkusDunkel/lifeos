# Agent notes

Short lessons from earlier runs (maintained by the agent, reviewed in the weekly retrospective).
- basedpyright: `uv run basedpyright` in `backend/` checks only `src`; after fixing old findings in a file run `uv run basedpyright --writebaseline` so the baseline shrinks (it never grows).
- import-linter counts lazy imports inside functions too; `uv run lint-imports --config <file>` lets you try contracts before turning them on.
- TypeScript 7 ships no JS compiler API: tools that need it (openapi-typescript) live in `frontend/tools/<name>/` with their own lock file and TypeScript 5.
- After an API change: `uv run python scripts/export_openapi.py` in `backend/`, then `npm run api:types` in `frontend/`; commit both files.
- Stacked pull requests (`--base t/…`): after the lower one is merged into `main`, rebase the next branch onto `origin/main` (`git rebase --onto origin/main <old-base>`), push with `--force-with-lease` and set its base to `main`.
- The merge gate's private pattern list includes the owner's name: in repo files write "the owner", never the name (a hit forces a new branch and pull request).
