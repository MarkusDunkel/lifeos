# Agent notes

Short lessons from earlier runs (maintained by the agent, reviewed in the weekly retrospective).
- basedpyright: `uv run basedpyright` in `backend/` checks only `src`; after fixing old findings in a file run `uv run basedpyright --writebaseline` so the baseline shrinks (it never grows).
- import-linter counts lazy imports inside functions too; `uv run lint-imports --config <file>` lets you try contracts before turning them on.
- The core gets what it needs from higher layers passed in (e.g. `MediaReader(later=(AgentBlocked,))`, built in `agents/media.py`); never import `agents`, `modules` or `connectors` inside `lifeos.core` – `uv run lint-imports` refuses it.
- Connectors import no `modules` or `agents`: shared data types go to `lifeos.core` (`core/postings.py`, `core/wintasks.py`), agent-dependent parts are built by the entry point (`cli.py`, `worker/jobs.py`) and passed in. `lint-imports` also follows indirect imports.
