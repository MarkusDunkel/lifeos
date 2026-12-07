# Agent notes

Short lessons from earlier runs (maintained by the agent, reviewed in the weekly retrospective).
- basedpyright: `uv run basedpyright` in `backend/` checks only `src`; after fixing old findings in a file run `uv run basedpyright --writebaseline` so the baseline shrinks (it never grows).
- Never undo a throw-away experiment with `git checkout <file>` while that file has uncommitted work: it drops all of it. Commit first, then experiment.
