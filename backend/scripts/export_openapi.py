"""Write the API contract `openapi.json` at the repository root.

    uv run python scripts/export_openapi.py          # rewrite openapi.json
    uv run python scripts/export_openapi.py --check  # fail when openapi.json is out of date

The app is built with a throw-away empty vault and no credentials, so the result does not
depend on the machine or its environment.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

TARGET = Path(__file__).resolve().parents[2] / "openapi.json"


def render() -> str:
    for name in list(os.environ):
        if name.startswith("LIFEOS_"):
            del os.environ[name]
    from lifeos.core.config import Settings
    from lifeos.main import create_app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "vault").mkdir()
        settings = Settings(
            vault_root=root / "vault",
            state_dir=root / "state",
            session_secret="x" * 40,
            auth_disabled=True,
        )
        schema = create_app(settings).openapi()
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only compare, do not write")
    args = parser.parse_args()
    text = render()
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != text:
            print(
                "openapi.json is out of date. Run: "
                "cd backend && uv run python scripts/export_openapi.py",
                file=sys.stderr,
            )
            return 1
        print("openapi.json is up to date.")
        return 0
    TARGET.write_text(text, encoding="utf-8")
    print(f"wrote {TARGET.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
