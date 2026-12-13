"""Talk notes and the knowledge hub grown from them, in the vault.

Layout below ``ready/knowledge/Learning/``:

- ``Talks/<day>.md`` – raw notes of the day's talks, one line each, appended while a talk
  runs (by the MCP tool ``note``)::

      - 14:32 · **Event Sourcing** · explained the event store unaided, unsure on snapshots

- ``Knowledge/<Topic>.md`` – the hub: one note per topic, written at night by the talk
  gardener. Its front matter is what the lookup reads: ``topic``, ``aliases``, ``stage``
  (heard, explained, defended), ``relevance`` (high, medium, low), ``skills`` (profile and
  skill it serves), ``neighbours`` (related topics) and ``last_talked``.
- ``Parking.md`` – topics of low relevance, one list item each.
- ``How I learn.md`` – what works in talks with the owner.
- ``Gardener log.md`` – one entry per run of the gardener; its heading carries the time up
  to which the talk notes are worked in.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import yaml

from lifeos.core.vault import KNOWLEDGE, Vault, write_atomic

LEARNING = f"{KNOWLEDGE}/Learning"
TALKS_DIR = "Talks"
HUB_DIR = "Knowledge"
PARKING_FILE = "Parking.md"
HOW_FILE = "How I learn.md"
LOG_FILE = "Gardener log.md"
START_FILE = "START.md"

STAGES = ("heard", "explained", "defended")
RELEVANCE = ("high", "medium", "low")
MAX_TOPIC, MAX_TEXT = 120, 1500

LINE = re.compile(r"^- (\d{2}:\d{2}) · \*\*(.+?)\*\* · (.*)$")
UNTIL = re.compile(r"(?m)^## .*· talks until (\d{4}-\d{2}-\d{2}T\d{2}:\d{2})\s*$")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

Committer = Callable[[list[str], str], None]


class TalkError(ValueError):
    """A note that cannot be kept (no topic, no text)."""


def key(name: str) -> str:
    """How topics are compared: case, spacing and Markdown marks do not count."""
    return re.sub(r"\s+", " ", name.strip().strip("`*#")).casefold()


def one_line(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", text).strip()[:limit].strip()


@dataclass
class TalkLine:
    day: str  # YYYY-MM-DD
    time: str  # HH:MM
    topic: str
    text: str

    @property
    def stamp(self) -> str:
        return f"{self.day}T{self.time}"


@dataclass
class Note:
    """One topic of the hub, as its front matter and first section say."""

    path: str  # vault-relative
    topic: str
    aliases: list[str] = field(default_factory=list[str])
    stage: str = ""
    relevance: str = ""
    skills: list[dict[str, str]] = field(default_factory=list[dict[str, str]])
    neighbours: list[str] = field(default_factory=list[str])
    last_talked: str = ""
    text: str = ""  # the note without its front matter

    def names(self) -> set[str]:
        return {key(self.topic), *(key(a) for a in self.aliases)}

    def section(self, heading: str) -> str:
        match = re.search(rf"(?ms)^## {re.escape(heading)} *\n(.*?)(?=^## |\Z)", self.text)
        return match.group(1).strip() if match else ""


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, list):
        return [str(v).strip() for v in cast("list[Any]", value) if str(v or "").strip()]
    return []


def parse_note(text: str, path: str) -> Note:
    """A hub note. A missing or broken front matter leaves the file name as the topic."""
    name = path.rsplit("/", 1)[-1].removesuffix(".md")
    data: dict[str, Any] = {}
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            try:
                loaded: Any = yaml.safe_load(text[4:end])
            except yaml.YAMLError:
                loaded = None
            if isinstance(loaded, dict):
                data = cast("dict[str, Any]", loaded)
            body = text[end + 4 :].lstrip("\n")
    skills: list[dict[str, str]] = []
    raw_skills: Any = data.get("skills")
    for item in cast("list[Any]", raw_skills) if isinstance(raw_skills, list) else []:
        if isinstance(item, dict):
            entry = cast("dict[str, Any]", item)
            skill = str(entry.get("skill") or "").strip()
            if skill:
                skills.append({"profile": str(entry.get("profile") or "").strip(), "skill": skill})
        elif str(item or "").strip():
            skills.append({"profile": "", "skill": str(item).strip()})
    stage = str(data.get("stage") or "").strip().casefold()
    relevance = str(data.get("relevance") or "").strip().casefold()
    return Note(
        path=path,
        topic=str(data.get("topic") or "").strip() or name,
        aliases=_texts(data.get("aliases")),
        stage=stage if stage in STAGES else "",
        relevance=relevance if relevance in RELEVANCE else "",
        skills=skills,
        neighbours=_texts(data.get("neighbours") or data.get("neighbors")),
        last_talked=str(data.get("last_talked") or "").strip(),
        text=body,
    )


class TalkStore:
    """Reads and writes the learning folder."""

    def __init__(
        self,
        vault: Vault,
        timezone: str = "UTC",
        committer: Committer | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.vault = vault
        self.tz = ZoneInfo(timezone)
        self.committer = committer
        self._now = now
        self._lock = threading.Lock()

    def now(self) -> datetime:
        return (self._now() if self._now else datetime.now(self.tz)).astimezone(self.tz)

    def _rel(self, *parts: str) -> str:
        return "/".join([LEARNING, *parts])

    def _read(self, *parts: str) -> str:
        path = self.vault.resolve("/".join(parts), zone=LEARNING)
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else ""
        except (OSError, UnicodeDecodeError):
            return ""

    # -- talk notes ---------------------------------------------------------------------------

    def add(self, topic: str, text: str) -> TalkLine:
        """Keep one note of the running talk. Returns the line as it was written."""
        topic = one_line(topic, MAX_TOPIC).replace("**", "")
        text = one_line(text, MAX_TEXT)
        if not topic:
            raise TalkError("the note needs a topic")
        if not text:
            raise TalkError("the note needs a text")
        now = self.now()
        line = TalkLine(now.strftime("%Y-%m-%d"), now.strftime("%H:%M"), topic, text)
        rel = f"{TALKS_DIR}/{line.day}.md"
        path = self.vault.resolve(rel, zone=LEARNING)
        with self._lock:
            old = self._read(rel).rstrip() or f"# Talks on {line.day}\n"
            write_atomic(path, f"{old}\n- {line.time} · **{topic}** · {text}\n")
        if self.committer is not None:
            self.committer([self._rel(rel)], f"talk: note on {topic}\n")
        return line

    def lines(self, after: str | None = None, until: str | None = None) -> list[TalkLine]:
        """The talk notes in order, later than ``after`` and up to ``until`` (both
        ``YYYY-MM-DDTHH:MM``; None means no limit)."""
        folder = self.vault.resolve(TALKS_DIR, zone=LEARNING)
        if not folder.is_dir():
            return []
        found: list[TalkLine] = []
        for file in sorted(folder.glob("*.md")):
            day = file.stem
            if not DAY.fullmatch(day) or (after and day < after[:10]):
                continue
            for raw in self._read(TALKS_DIR, file.name).splitlines():
                match = LINE.match(raw)
                if not match:
                    continue
                line = TalkLine(day, match.group(1), match.group(2).strip(), match.group(3).strip())
                if (after and line.stamp <= after) or (until and line.stamp > until):
                    continue
                found.append(line)
        return found

    def talk_files(self, lines: list[TalkLine]) -> list[str]:
        return sorted({self._rel(TALKS_DIR, f"{line.day}.md") for line in lines})

    # -- the hub ------------------------------------------------------------------------------

    def notes(self) -> list[Note]:
        folder = self.vault.resolve(HUB_DIR, zone=LEARNING)
        if not folder.is_dir():
            return []
        return [
            parse_note(self._read(HUB_DIR, file.name), self._rel(HUB_DIR, file.name))
            for file in sorted(folder.glob("*.md"))
        ]

    def parked(self) -> list[str]:
        """The parked topics: the list items of the parking file, each up to its dash."""
        out: list[str] = []
        for raw in self._read(PARKING_FILE).splitlines():
            if raw.lstrip().startswith(("- ", "* ")):
                item = re.split(r"\s[–—:-]\s", raw.lstrip()[2:].strip(), maxsplit=1)[0]
                if item.strip("*` "):
                    out.append(item.strip("*` "))
        return out

    def how(self) -> str:
        return self._read(HOW_FILE).strip()

    # -- the gardener's log -------------------------------------------------------------------

    def worked_until(self) -> str | None:
        """Up to when the talk notes are worked into the hub (``YYYY-MM-DDTHH:MM``)."""
        found = UNTIL.findall(self._read(LOG_FILE))
        return max(found) if found else None

    def closed_minute(self) -> str:
        """The last minute no note can be added to any more."""
        return (self.now() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M")

    def log(self, until: str, entry: str) -> str:
        """Add a run to the log. Returns the vault path of the log."""
        now = self.now().strftime("%Y-%m-%d %H:%M")
        old = self._read(LOG_FILE).rstrip() or (
            "# Gardener log\n\nOne entry per run of the talk gardener, the newest last."
        )
        text = f"{old}\n\n## {now} · talks until {until}\n\n{entry.strip()}\n"
        write_atomic(self.vault.resolve(LOG_FILE, zone=LEARNING), text)
        return self._rel(LOG_FILE)
