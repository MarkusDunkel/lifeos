# Agent notes

Short lessons from earlier runs (maintained by the agent, reviewed in the weekly retrospective).
- basedpyright: `uv run basedpyright` in `backend/` checks only `src`; after fixing old findings in a file run `uv run basedpyright --writebaseline` so the baseline shrinks (it never grows).
- Local preview-like run: `env -i PATH=$PATH HOME=$HOME LIFEOS_VAULT_ROOT=<copy of seed/vault> LIFEOS_AUTH_DISABLED=true FACTORY_PREVIEW=1 LIFEOS_STATIC_DIR=<frontend/dist> uv run lifeos serve` (in `backend/`); start it with `setsid … &`, a plain `&` can be killed with the shell. Root `.gitignore` ignores every `vault/`; `seed/vault/` is re-included explicitly.
- A ticket about code that still waits in a `stopp` pull request: branch from that branch and open the pull request with `--base t/…`; `main` does not have the code yet. `docs/architecture.md` is a single file (there is no `docs/architecture/` folder).
