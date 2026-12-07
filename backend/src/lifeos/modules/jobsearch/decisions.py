"""The owner's decisions on postings: the feedback of the job loop.

A decision is the owner's answer to a recommendation of the AI matcher ("apply") – **yes**
(I want to apply; it stays on the watch list until an application is started or the posting
goes offline) or **no** – or a posting the owner picked from the catalogue that the pipeline
did not recommend ("this would have fitted": origin ``missed``), each with a reason in the
owner's words.

Decisions are content, not machine data: they live in the vault as
``Career/Jobs/decisions.jsonl`` (one JSON object per line, appended; the latest line per
posting counts), are committed like other documents and survive the postings they are
about – each line carries the title, company, source and URL.

They feed the AI stages as examples (:func:`similar`), the profile analysis (the postings
with a yes are the strongest evidence of what the roles really ask for) and the learning
curves of the dashboard.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from lifeos.core.locks import FileLock
from lifeos.core.vault import KNOWLEDGE, STATE, Vault

DECISIONS_FILE = f"{KNOWLEDGE}/Career/Jobs/decisions.jsonl"
WISHES_FILE = f"{KNOWLEDGE}/Career/Wishes.md"
ANSWERS = ("yes", "no")
ORIGINS = ("recommended", "missed")
MAX_REASON = 2000


# How far a posting is in the process, the furthest first.
STAGES = ("application", "yes", "apply", "maybe", "prefiltered", "no")


Stage = Literal["application", "yes", "apply", "maybe", "prefiltered", "no"]


def stage_of(application: Any, decision: str | None, verdict: str | None) -> Stage:
    """Where a posting stands: an application is started, the owner said yes, the AI
    recommends it (apply) or is unsure (maybe), it only passed the prefilter – or it is out
    (the owner's no, else the AI's)."""
    if application:
        return "application"
    if decision == "yes":
        return "yes"
    if decision == "no" or verdict == "no":
        return "no"
    if verdict == "apply":
        return "apply"
    if verdict == "maybe":
        return "maybe"
    return "prefiltered"


class Decisions:
    def __init__(
        self, vault: Vault, committer: Callable[[list[str], str], None] | None = None
    ) -> None:
        self.vault = vault
        self.committer = committer
        self._lock = threading.Lock()

    def all(self) -> list[dict[str, Any]]:
        """Every line, oldest first (broken lines are skipped)."""
        path = self.vault.resolve(DECISIONS_FILE)
        if not path.is_file():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("key"):
                out.append(record)
        return out

    def latest(self) -> dict[str, dict[str, Any]]:
        """The decision that counts per posting. A withdrawn decision (``decision`` null)
        removes the posting."""
        out: dict[str, dict[str, Any]] = {}
        for record in self.all():
            if record.get("decision") in ANSWERS:
                out[record["key"]] = record
            else:
                out.pop(record["key"], None)
        return out

    def add(self, record: dict[str, Any]) -> dict[str, Any]:
        record = {"at": datetime.now(UTC).isoformat(timespec="seconds"), **record}
        record["reason"] = str(record.get("reason") or "").strip()[:MAX_REASON]
        path = self.vault.resolve(DECISIONS_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(self.vault.resolve(f"{STATE}/jobsearch/decisions.lock"))
        with self._lock, lock, path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.committer:
            answer = record.get("decision") or "withdrawn"
            self.committer([DECISIONS_FILE], f"jobs: {answer} – {record.get('title', '')}"[:120])
        return record


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^\w+#]+", text.casefold()) if len(w) > 2}


def similar(
    records: list[dict[str, Any]], title: str, profile: str | None, limit: int = 12
) -> list[dict[str, Any]]:
    """The decisions most like a posting: the same profile and shared title words first,
    then the newest. Decisions without a reason teach little and come last."""
    words = _words(title)

    def rank(record: dict[str, Any]) -> tuple[int, int, str]:
        shared = len(words & _words(str(record.get("title", ""))))
        same = 2 if profile and record.get("profile") == profile else 0
        return (bool(record.get("reason")) + same + min(shared, 3), shared, record.get("at", ""))

    return sorted(records, key=rank, reverse=True)[:limit]


def examples_text(records: list[dict[str, Any]]) -> str:
    """Decisions as lines for a prompt."""
    lines = []
    for r in records:
        said = {"apply": "AI: apply", "maybe": "AI: maybe", "no": "AI: no"}.get(
            str(r.get("verdict")), "AI: not assessed"
        )
        origin = "picked by the owner from the catalogue" if r.get("origin") == "missed" else said
        reason = f" – owner: {r['reason']}" if r.get("reason") else ""
        lines.append(
            f"- {str(r.get('decision', '')).upper()}: {r.get('title', '')} at "
            f"{r.get('company', '')} [{r.get('source', '')}; {origin}]{reason}"
        )
    return "\n".join(lines) or "(none yet)"
