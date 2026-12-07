"""Black-box probe: build Decisions on a throw-away vault and add one decision.

Usage: python decisions_probe.py fixed|real   -> prints one JSON line
{"returned": {...}, "stored": [...], "before": iso, "after": iso}
"""

import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from lifeos.core.vault import Vault
from lifeos.modules.jobsearch.decisions import Decisions

mode = sys.argv[1]
root = Path(tempfile.mkdtemp())
vault = Vault.open(root)
if mode == "fixed":
    decisions = Decisions(vault, clock=lambda: datetime(2026, 11, 30, 9, tzinfo=UTC))
else:
    decisions = Decisions(vault)
before = datetime.now(UTC)
returned = decisions.add({"job_id": "probe-1", "decision": "yes"})
after = datetime.now(UTC)
stored = [
    json.loads(line)
    for f in root.rglob("decisions.jsonl")
    for line in f.read_text(encoding="utf-8").splitlines()
    if line.strip()
]
print(json.dumps({"returned": returned, "stored": stored, "before": before.isoformat(), "after": after.isoformat()}))
