"""WhatsApp group messages → one note per group and month in the knowledge hub.

Two ways in, one store:

- The listener (``whatsapp/`` in this repository, a linked device that only reads) appends
  every message of the selected groups as a JSON line to ``<state>/whatsapp/events/*.jsonl``
  and puts media files into the file store under ``whatsapp/``.
- ``import_export`` reads a chat export made on the phone ("Export chat" with media, a ZIP).
  It fills in what the listener cannot get any more: old messages and old media.

Every message is kept once in ``inbox/whatsapp/messages.json``; a message that arrives both
ways is merged. Media are read once per file (key: SHA-256) into ``inbox/whatsapp/media.json``:
pictures and scanned PDFs by a model, voice messages by Whisper, documents by the text
extraction. The notes carry that text, the files themselves stay in the file store:

    ready/knowledge/<target>/<Group>/<YYYY-MM>.md

A note that is not our mirror is never overwritten.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import mimetypes
import os
import re
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from lifeos.connectors.folder.sync import safe_name
from lifeos.core.extract.media import MediaReader, Unavailable, kind_of
from lifeos.core.extract.text import dump_front, front_matter
from lifeos.core.files import FileStore
from lifeos.core.vault import INBOX, KNOWLEDGE, STATE, Vault, write_atomic

KIND = "whatsapp-messages"
STORE = f"{INBOX}/whatsapp/messages.json"
MEDIA = f"{INBOX}/whatsapp/media.json"
STATE_FILE = f"{STATE}/whatsapp/state.json"
FILES_DIR = "whatsapp"  # in the file store
LOCK = f"{FILES_DIR}/.import.lock"
LOCK_STALE = 120  # seconds without a sign of life
EXPORT = "export"
MAX_ATTEMPTS = 3  # tries per file that fails to be read
TWIN_SECONDS = 90  # an export only has the minute of a message
TEXT_CAP = 6000  # characters of one document shown in a note
SAVE_EVERY = 20  # seconds between saves while media are read
PICTURE_LABELS = {
    "slide": "Folie",
    "board": "Tafelbild",
    "handwriting": "Handschrift",
    "screenshot": "Screenshot",
    "document": "Dokument",
    "photo": "Foto",
    "scan": "Scan",
}


class Busy(Exception):  # noqa: N818 - a signal, not an error
    """Another import is running."""


@dataclass
class WhatsAppReport:
    events: int = 0  # new lines of the listener
    messages: int = 0  # new messages
    merged: int = 0  # messages that arrived both ways
    media_read: int = 0
    media_failed: int = 0
    media_waiting: int = 0  # files still to read
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)  # why files wait
    unmatched: list[str] = field(default_factory=list)  # saved files of no message

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated)

    def summary(self) -> str:
        notes = len(self.created) + len(self.updated)
        text = f"{self.messages} new messages, {self.media_read} files read, {notes} notes"
        if self.media_failed:
            text += f", {self.media_failed} files unreadable"
        if self.media_waiting:
            text += f", {self.media_waiting} files waiting"
            if self.hints:
                text += f" ({'; '.join(self.hints)})"
        return text


# -- export parsing -----------------------------------------------------------------

_MARKS = re.compile("[‎‏‪-‮⁦-⁩﻿]")
_IOS = re.compile(
    r"^\[(\d{1,2})[./](\d{1,2})[./](\d{2,4}), (\d{1,2}):(\d{2})(?::(\d{2}))?\] ([^:]+?): (.*)$",
    re.S,
)
_ANDROID = re.compile(
    r"^(\d{1,2})[./](\d{1,2})[./](\d{2,4}), (\d{1,2}):(\d{2}) - (?:([^:]+?): )?(.*)$", re.S
)
_START = re.compile(r"^\[?\d{1,2}[./]\d{1,2}[./]\d{2,4}, \d{1,2}:\d{2}")
_ATTACHED = (
    re.compile(r"^<(?:Anhang|attached): (.+?)>\s*", re.I),
    re.compile(r"^(.+?\.\w{2,5}) \((?:Datei angehängt|file attached)\)\s*", re.I),
)
_OMITTED = re.compile(
    r"^(?:<(?:Medien ausgeschlossen|Media omitted)>"
    r"|(?:Bild|Video|Audio|Dokument|Sticker|GIF|image|video|audio|document|sticker)"
    r" (?:weggelassen|omitted))\s*$",
    re.I,
)
_NOISE = re.compile(
    r"^(?:Diese Nachricht wurde gelöscht\.?|Du hast diese Nachricht gelöscht\.?"
    r"|This message was deleted\.?|You deleted this message\.?|null"
    r"|Es wird auf diese Nachricht gewartet\..*|Waiting for this message\..*|<[\w-]+-Nachricht>)$"
)
_EDITED = re.compile(r"\s*<(?:Diese Nachricht wurde bearbeitet\.?|This message was edited)>\s*$")
_MENTION = re.compile("@⁨[^⁩]*⁩|@\\d{5,}")


def _clean(text: str) -> str:
    return _MARKS.sub("", text)


def normal(text: str) -> str:
    """Message text for comparing a live message with its line in an export."""
    text = _MENTION.sub("@", text or "")
    return " ".join(_clean(text).split())


_DESKTOP = re.compile(
    r"^\[(\d{1,2})/(\d{1,2})/(\d{2,4}), (\d{1,2}):(\d{2}):(\d{2}) ([AP]M)\] (.*)$", re.S
)
_LEFT_OUT = re.compile(r"^<([^<>]{1,40}?) (?:ausgelassen|omitted)>\s*", re.I)
_FORWARDED = re.compile(
    r"^\[(?:Häufig weitergeleitet|Weitergeleitet|Forwarded many times|Forwarded)\] "
)
_THUMBNAIL = re.compile(r"^[A-Za-z0-9+/=]{200,}: ")  # a location with its preview picture
_POLL = re.compile(r"^(?:Abstimmung|Umfrage|Poll): ")
_FILE_NAME = re.compile(r".{1,200}\.[A-Za-z0-9]{2,5}")
_LEFT_OUT_KINDS = {
    "bild": "image", "image": "image", "foto": "image", "video": "video", "gif": "video",
    "audio": "audio", "sprachnachricht": "audio", "voice message": "audio",
    "dokument": "document", "document": "document",
}  # fmt: skip
_ME = {"du", "you"}


def parse_desktop_export(text: str, tz: ZoneInfo) -> list[dict[str, Any]]:
    """The messages of a text export without media, lines like
    ``[9/27/26, 9:12:01 PM] Sender: text`` (month/day/year, seconds) with ``<Bild
    ausgelassen>`` for media and ``Abstimmung: …`` for polls."""
    blocks: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _DESKTOP.match(line):
            blocks.append(line)
        elif blocks:
            blocks[-1] += "\n" + line
    out: list[dict[str, Any]] = []
    for block in blocks:
        match = _DESKTOP.match(block)
        assert match is not None
        month, day, year, hour, minute, second, half, rest = match.groups()
        if rest.startswith("- "):  # system line
            continue
        sender, sep, body = rest.partition(": ")
        if not sep or len(sender) > 60 or "\n" in sender:
            continue
        body = _FORWARDED.sub("", _clean(body).strip())
        body = _THUMBNAIL.sub("", body)
        row: dict[str, Any] = {"attachment": "", "omitted": False}
        left_out = _LEFT_OUT.match(body)
        if left_out:
            what = left_out.group(1).strip().lower()
            if what == "sticker":
                continue
            body = body[left_out.end() :].strip()
            row.update(omitted=True, kind=_LEFT_OUT_KINDS.get(what, "media"))
            if what in ("sprachnachricht", "voice message"):
                row["ptt"] = True
            if row["kind"] == "document" and _FILE_NAME.fullmatch(body):
                row["filename"], body = body, ""
        elif _POLL.match(body):
            lines = [ln.strip() for ln in _POLL.sub("", body).split("\n") if ln.strip()]
            body = "\n".join(lines)
            row["kind"] = "poll"
        elif _NOISE.match(body):
            continue
        body = _EDITED.sub("", body)
        full_year = int(year) + (2000 if len(year) == 2 else 0)
        hour24 = int(hour) % 12 + (12 if half == "PM" else 0)
        try:
            local = datetime(
                full_year, int(month), int(day), hour24, int(minute), int(second), tzinfo=tz
            )
        except ValueError:
            continue
        if not (body or row["omitted"]):
            continue
        name = _clean(sender).strip()
        row.update(
            time=local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            sender_name="" if name.lower() in _ME else name,
            from_me=name.lower() in _ME,
            text=body,
        )
        out.append(row)
    return out


def parse_export(text: str, tz: ZoneInfo) -> list[dict[str, Any]]:
    """The messages of an exported chat (``_chat.txt`` of iOS or the Android text file,
    day.month.year dates): time (UTC), sender name, text, attachment name. A text export
    without media (see :func:`parse_desktop_export`) is recognised by its lines."""
    if any(_DESKTOP.match(line) for line in text.split("\n", 30)[:30]):
        return parse_desktop_export(text, tz)
    blocks: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _START.match(_clean(line)[:30]) or not blocks:
            blocks.append(line)
        else:
            blocks[-1] += "\n" + line
    out: list[dict[str, Any]] = []
    for block in blocks:
        raw = block.lstrip("‎‏﻿")
        match = _IOS.match(raw)
        if match:
            day, month, year, hour, minute, second, sender, body = match.groups()
            # iOS marks system lines (group created, encryption notice) with a hidden mark
            system = body.startswith("‎") and not _ATTACHED[0].match(_clean(body))
            system = system and not _OMITTED.match(_clean(body))
        else:
            match = _ANDROID.match(raw)
            if not match:
                continue
            day, month, year, hour, minute, sender, body = match.groups()
            second, system = None, sender is None
        if system:
            continue
        body = _clean(body).strip()
        attachment, omitted = "", False
        for pattern in _ATTACHED:
            found = pattern.match(body)
            if found:
                attachment, body = found.group(1).strip(), body[found.end() :].strip()
                break
        if not attachment and _OMITTED.match(body):
            omitted, body = True, ""
        body = _EDITED.sub("", body)
        if _NOISE.match(body) and not attachment:
            continue
        full_year = int(year) + (2000 if len(year) == 2 else 0)
        try:
            local = datetime(
                full_year, int(month), int(day), int(hour), int(minute), int(second or 0),
                tzinfo=tz,
            )  # fmt: skip
        except ValueError:
            continue
        if not (body or attachment or omitted):
            continue
        out.append(
            {
                "time": local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "sender_name": _clean(sender or "").strip(),
                "text": body,
                "attachment": attachment,
                "omitted": omitted,
            }
        )
    return out


# -- import -------------------------------------------------------------------------


def _epoch(iso: str) -> float:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _same_text(a: str, b: str) -> bool:
    """Equal, or equal apart from mentions: one way has ``@<number>``, the other the
    name of the contact."""
    if a == b:
        return True
    if "@" not in a or "@" not in b:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _phone_like(name: str) -> bool:
    return bool(re.fullmatch(r"\+?[\d ()/-]{6,}", name.strip()))


def _has_media(msg: dict[str, Any]) -> bool:
    return msg.get("kind") not in ("text", "poll", None)


class _Index:
    """Finds the twin of a message in one group: the same message from the other way in."""

    def __init__(self, messages: dict[str, dict[str, Any]]) -> None:
        self.messages = messages
        self.by_minute: dict[int, list[str]] = {}
        for mid, msg in messages.items():
            self.add(mid, msg)

    def add(self, mid: str, msg: dict[str, Any]) -> None:
        self.by_minute.setdefault(int(_epoch(msg["time"]) // 60), []).append(mid)

    def remove(self, mid: str, msg: dict[str, Any]) -> None:
        bucket = self.by_minute.get(int(_epoch(msg["time"]) // 60), [])
        if mid in bucket:
            bucket.remove(mid)

    def twin(self, msg: dict[str, Any]) -> str | None:
        at = _epoch(msg["time"])
        from_export = msg.get("source") == EXPORT
        text = normal(msg.get("text", ""))
        best: tuple[float, str] | None = None
        for minute in range(int(at // 60) - 2, int(at // 60) + 3):
            for mid in self.by_minute.get(minute, []):
                other = self.messages[mid]
                if (other.get("source") == EXPORT) == from_export:
                    continue
                gap = abs(_epoch(other["time"]) - at)
                if gap > TWIN_SECONDS or _has_media(other) != _has_media(msg):
                    continue
                if not _same_text(normal(other.get("text", "")), text):
                    continue
                mine, theirs = msg.get("sha256"), other.get("sha256")
                if mine and theirs and mine != theirs:
                    continue  # two different files in the same minute
                if not text and not _has_media(msg):
                    continue
                # the same file beats the nearest time
                rank = gap - (1000 if mine and mine == theirs else 0)
                if best is None or rank < best[0]:
                    best = (rank, mid)
        return best[1] if best else None


class WhatsAppImport:
    def __init__(
        self,
        vault: Vault,
        files: FileStore,
        events_dir: Path | None,
        reader: MediaReader | None = None,
        target: str = "WhatsApp",
        timezone: str = "UTC",
        public_url: str = "",
        look_limit: int | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.vault = vault
        self.files = files
        self.events_dir = events_dir
        self.reader = reader
        self.target_dir = f"{KNOWLEDGE}/{target.strip('/')}"
        self.tz = ZoneInfo(timezone)
        self.public_url = public_url.rstrip("/")
        self.look_limit = look_limit  # model calls per day for pictures, None = no limit
        self._clock = clock
        self._indexes: dict[str, _Index] = {}

    # -- files --------------------------------------------------------------------------

    def _load(self, rel: str, default: dict[str, Any]) -> dict[str, Any]:
        path = self.vault.resolve(rel)
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, rel: str, data: dict[str, Any]) -> None:
        write_atomic(self.vault.resolve(rel), json.dumps(data, indent=1, ensure_ascii=False))

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """One import at a time (the worker's job and a manual run share the store). The
        holder touches the lock every few seconds, so a killed run frees it by itself."""
        path = self.files.resolve(LOCK)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and time.time() - path.stat().st_mtime < LOCK_STALE:
            raise Busy("another WhatsApp import is running")
        path.write_text(str(os.getpid()), encoding="utf-8")
        done = threading.Event()

        def alive() -> None:
            while not done.wait(15):
                try:
                    os.utime(path)
                except OSError:
                    return

        thread = threading.Thread(target=alive, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join(timeout=1)
            path.unlink(missing_ok=True)

    # -- messages -----------------------------------------------------------------------

    def _month(self, msg: dict[str, Any]) -> str:
        try:
            when = datetime.fromisoformat(msg["time"].replace("Z", "+00:00")).astimezone(self.tz)
        except ValueError:
            return "unknown"
        return when.strftime("%Y-%m")

    def _index(self, gid: str, group: dict[str, Any]) -> _Index:
        if gid not in self._indexes:
            self._indexes[gid] = _Index(group["messages"])
        return self._indexes[gid]

    def _add(
        self, gid: str, group: dict[str, Any], msg: dict[str, Any], report: WhatsAppReport
    ) -> set[tuple[str, str]]:
        """Keep a message once; returns the notes (group, month) it touches."""
        messages = group["messages"]
        index = self._index(gid, group)
        old = messages.get(msg["id"])
        if old is not None:
            if msg.get("file") and not old.get("file"):
                old.update(file=msg["file"], sha256=msg.get("sha256", ""))
                old.pop("media_error", None)
                return {(gid, self._month(old))}
            return set()
        twin_id = index.twin(msg)
        if twin_id is None:
            messages[msg["id"]] = msg
            index.add(msg["id"], msg)
            report.messages += 1
            return {(gid, self._month(msg))}
        twin = messages[twin_id]
        live, exported = (twin, msg) if msg.get("source") == EXPORT else (msg, twin)
        touched = {(gid, self._month(twin))}
        if exported.get("file") and not live.get("file"):
            for key in ("file", "sha256", "mime", "filename"):
                if exported.get(key):
                    live[key] = exported[key]
            live.pop("media_error", None)
        name = exported.get("sender_name", "")
        if name and live.get("sender"):
            if not _phone_like(name):
                # the name the owner gave this contact on the phone
                group.setdefault("names", {})[live["sender"]] = name
            elif live.get("sender_name"):
                # an export shows a number for unsaved contacts: remember who that is
                digits = re.sub(r"\D", "", name)
                group.setdefault("phones", {})[digits] = live["sender_name"]
        if twin is exported:  # the live message replaces its export line
            index.remove(twin_id, twin)
            del messages[twin_id]
            messages[live["id"]] = live
            index.add(live["id"], live)
        report.merged += 1
        return touched | {(gid, self._month(live))}

    def _group(self, store: dict[str, Any], gid: str, name: str) -> dict[str, Any]:
        groups: dict[str, Any] = store["groups"]
        group = groups.get(gid)
        if group is None:
            group = groups[gid] = {"name": name or gid, "messages": {}}
        elif name and not gid.startswith(f"{EXPORT}:"):
            group["name"] = name
        return group

    def _adopt_exports(
        self, store: dict[str, Any], gid: str, report: WhatsAppReport
    ) -> set[tuple[str, str]]:
        """An export imported before the listener knew the group: move it into the group."""
        group = store["groups"][gid]
        touched: set[tuple[str, str]] = set()
        for other_id in [g for g in store["groups"] if g.startswith(f"{EXPORT}:")]:
            other = store["groups"][other_id]
            if other["name"].casefold() != group["name"].casefold():
                continue
            if other.get("folder") and not group.get("folder"):
                group["folder"] = other["folder"]
            for msg in other["messages"].values():
                touched |= self._add(gid, group, msg, WhatsAppReport())
            del store["groups"][other_id]
            self._indexes.pop(other_id, None)
            report.merged += 1
        return touched

    def _apply(
        self, store: dict[str, Any], event: dict[str, Any], report: WhatsAppReport
    ) -> set[tuple[str, str]]:
        gid, mid = event.get("chat"), event.get("id")
        if not gid or not mid:
            return set()
        new_group = gid not in store["groups"]
        group = self._group(store, gid, event.get("chat_name", ""))
        touched = self._adopt_exports(store, gid, report) if new_group else set()
        op = event.get("op", "message")
        if op == "message":
            msg = {k: v for k, v in event.items() if k not in ("v", "op", "chat", "chat_name")}
            return touched | self._add(gid, group, msg, report)
        msg = group["messages"].get(mid)
        if msg is None:
            return touched
        if op == "media" and event.get("file"):
            msg.update(file=event["file"], sha256=event.get("sha256", ""))
            msg.pop("media_error", None)
        elif op == "edit":
            msg.update(text=event.get("text", ""), edited=True)
        elif op == "revoke":
            msg["deleted"] = True
        else:
            return touched
        return touched | {(gid, self._month(msg))}

    def _read_events(
        self, store: dict[str, Any], state: dict[str, Any], report: WhatsAppReport
    ) -> set[tuple[str, str]]:
        touched: set[tuple[str, str]] = set()
        if self.events_dir is None or not self.events_dir.is_dir():
            return touched
        offsets: dict[str, int] = state.setdefault("offsets", {})
        for path in sorted(self.events_dir.glob("*.jsonl")):
            start = offsets.get(path.name, 0)
            with path.open("rb") as handle:
                handle.seek(start)
                data = handle.read()
            end = data.rfind(b"\n") + 1  # a line still being written waits for the next run
            for line in data[:end].splitlines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    report.errors.append(f"{path.name}: unreadable line")
                    continue
                report.events += 1
                touched |= self._apply(store, event, report)
            offsets[path.name] = start + end
        return touched

    # -- media --------------------------------------------------------------------------

    def _pending(
        self, store: dict[str, Any], media: dict[str, Any]
    ) -> dict[str, tuple[dict[str, Any], set[tuple[str, str]]]]:
        """Files still to read, newest first: sha → (a message with it, its notes)."""
        rows: list[tuple[str, str, dict[str, Any]]] = []
        for gid, group in store["groups"].items():
            for msg in group["messages"].values():
                if msg.get("file") and msg.get("sha256") and not msg.get("deleted"):
                    rows.append((msg["time"], gid, msg))
        pending: dict[str, tuple[dict[str, Any], set[tuple[str, str]]]] = {}
        for _, gid, msg in sorted(rows, key=lambda r: r[0], reverse=True):
            done = media.get(msg["sha256"])
            if done and (done["status"] != "error" or done.get("attempts", 1) >= MAX_ATTEMPTS):
                continue
            entry = pending.setdefault(msg["sha256"], (msg, set()))
            entry[1].add((gid, self._month(msg)))
        return pending

    def _read_media(
        self,
        store: dict[str, Any],
        media: dict[str, Any],
        state: dict[str, Any],
        budget: float | None,
        report: WhatsAppReport,
    ) -> set[tuple[str, str]]:
        touched: set[tuple[str, str]] = set()
        pending = self._pending(store, media)
        if self.reader is None or not pending:
            report.media_waiting = len(pending)
            return touched
        today = self._clock().astimezone(self.tz).date().isoformat()
        looks = {today: (state.get("looks") or {}).get(today, 0)}
        state["looks"] = looks
        started = saved = time.monotonic()
        blocked: dict[str, str] = {}  # kind of file → why it waits
        waiting = 0
        for sha, (msg, notes) in pending.items():
            name = msg.get("filename") or PurePosixPath(msg["file"]).name
            kind = kind_of(name, msg.get("mime", ""))
            over_time = budget is not None and time.monotonic() - started > budget
            if over_time or kind in blocked:
                waiting += 1
                continue
            try:
                path = self.files.resolve(msg["file"])
                if not path.is_file():
                    raise FileNotFoundError(msg["file"])
            except Exception as exc:
                media[sha] = {"status": "error", "kind": kind, "error": f"file missing: {exc}",
                              "attempts": MAX_ATTEMPTS}  # fmt: skip
                report.media_failed += 1
                touched |= notes
                continue
            needs_model = kind == "image"
            if needs_model and self.look_limit is not None and looks[today] >= self.look_limit:
                blocked[kind] = f"daily limit of {self.look_limit} pictures reached"
                waiting += 1
                continue
            try:
                reading = self.reader.read(path, name, msg.get("mime", ""))
            except Unavailable as exc:
                blocked[kind] = str(exc)
                waiting += 1
                continue
            looks[today] += reading.model_calls
            entry = {k: v for k, v in asdict(reading).items() if v not in ("", 0)}
            entry.pop("model_calls", None)
            entry["at"] = self._clock().isoformat(timespec="seconds")
            if reading.status == "error":
                entry["attempts"] = (media.get(sha) or {}).get("attempts", 0) + 1
                report.media_failed += 1
            elif reading.status == "ok":
                report.media_read += 1
            media[sha] = entry
            touched |= notes
            if time.monotonic() - saved > SAVE_EVERY:  # a killed run keeps what it has read
                self._save(MEDIA, media)
                self._save(STATE_FILE, state)
                saved = time.monotonic()
        report.media_waiting = waiting
        report.hints = sorted(set(blocked.values()))
        if waiting and not blocked:
            report.hints = ["continues in the next run"]
        return touched

    # -- notes --------------------------------------------------------------------------

    def _write_notes(
        self,
        store: dict[str, Any],
        media: dict[str, Any],
        touched: set[tuple[str, str]],
        report: WhatsAppReport,
    ) -> None:
        for gid, month in sorted(touched):
            group = store["groups"].get(gid)
            if group is None:
                continue
            messages = sorted(
                (
                    m
                    for m in group["messages"].values()
                    if not m.get("deleted") and self._month(m) == month
                ),
                key=lambda m: (m["time"], m["id"]),
            )
            if not group.get("folder"):
                group["folder"] = safe_name(group["name"]) or "Gruppe"
            note = f"{group['folder']}/{month}.md"
            key = f"whatsapp:{gid}:{month}"
            target = self.vault.resolve(note, zone=self.target_dir)
            rel = f"{self.target_dir}/{note}"
            existed = target.is_file()
            if existed:
                meta = front_matter(target.read_text(encoding="utf-8"))
                same = str(meta.get("conversation", "")).rsplit(":", 1)[-1] == month
                if meta.get("type") != KIND or not same:
                    report.errors.append(f"{rel}: a different note already exists there")
                    continue
            elif not messages:
                continue
            content = self._render(key, group, month, messages, media)
            if existed and target.read_text(encoding="utf-8") == content:
                continue
            write_atomic(target, content)
            (report.updated if existed else report.created).append(rel)

    def _local(self, iso: str) -> datetime | None:
        try:
            return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(self.tz)
        except ValueError:
            return None

    def _name(self, group: dict[str, Any], msg: dict[str, Any]) -> str:
        known = (group.get("names") or {}).get(msg.get("sender", ""))
        name = msg.get("sender_name") or ""
        if not known and name and _phone_like(name):
            known = (group.get("phones") or {}).get(re.sub(r"\D", "", name))
        return known or name or ("Ich" if msg.get("from_me") else "unbekannt")

    def _url(self, rel: str) -> str:
        inside = rel.removeprefix(f"{FILES_DIR}/")
        return f"{self.public_url}/api/whatsapp/file/{quote(inside)}"

    @staticmethod
    def _quote(text: str) -> list[str]:
        return [f"> {line}".rstrip() for line in text.strip().split("\n")]

    def _media_lines(self, msg: dict[str, Any], media: dict[str, Any]) -> list[str]:
        kind = msg.get("kind", "")
        name = msg.get("filename") or ""
        if kind == "audio":
            label = "Sprachnachricht" if msg.get("ptt") else "Audio"
            seconds = int(msg.get("seconds") or 0)
            if seconds:
                label += f" ({seconds // 60}:{seconds % 60:02d})"
        else:
            label = {"image": "Bild", "video": "Video"}.get(kind) or name or "Datei"
        if not msg.get("file"):
            why = (
                "nicht im Export enthalten"
                if msg.get("source") == EXPORT
                else "bei WhatsApp nicht mehr abrufbar"
            )
            return [f"*{label}: Datei {why}*", ""]
        head = f"[{label.replace('[', '(').replace(']', ')')}]({self._url(msg['file'])})"
        seen = media.get(msg.get("sha256", ""))
        if seen is None:
            return [f"{head} · *wird noch ausgewertet*", ""]
        if seen["status"] == "error":
            return [f"{head} · *Auswertung fehlgeschlagen: {seen.get('error', '')[:160]}*", ""]
        if seen["status"] != "ok":
            return [head, ""]
        picture = PICTURE_LABELS.get(seen.get("label", ""))
        out = [f"{head} · {picture}" if picture else head, ""]
        text = seen.get("text", "")
        if len(text) > TEXT_CAP:
            text = text[:TEXT_CAP].rstrip() + "\n\n[… gekürzt, das Original ist verlinkt …]"
        if seen.get("description"):
            out += self._quote(f"*{seen['description']}*")
            if text:
                out.append(">")
        if text:
            out += self._quote(text)
        elif seen["kind"] == "audio":
            out += ["> *(keine Sprache erkannt)*"]
        if out[-1] != "":
            out.append("")
        return out

    def _render(
        self,
        key: str,
        group: dict[str, Any],
        month: str,
        messages: list[dict[str, Any]],
        media: dict[str, Any],
    ) -> str:
        title = f"{group['name']} · {month}"
        front: dict[str, Any] = {
            "type": KIND,
            "source": "whatsapp",
            "title": title,
            "group": group["name"],
            "month": month,
            "conversation": key,
            "messages": len(messages),
            "last_message": messages[-1]["time"] if messages else None,
            "mirror": True,
        }
        notice = (
            "> WhatsApp messages, collected by LifeOS. Pictures, documents and voice messages"
            " are linked; their content is written out below them. Changes here are"
            " overwritten on the next import."
        )
        out = [dump_front(front), f"# {title}", "", notice, ""]
        day = None
        for m in messages:
            when = self._local(m["time"])
            this_day = when.strftime("%Y-%m-%d") if when else "unbekannt"
            if this_day != day:
                out += [f"## {this_day}", ""]
                day = this_day
            stamp = when.strftime("%H:%M") if when else ""
            head = f"**{stamp} · {self._name(group, m)}**"
            if m.get("edited"):
                head += " · bearbeitet"
            out.append(head)
            quoted = group["messages"].get(m.get("quoted_id") or "")
            if quoted and not quoted.get("deleted"):
                words = " ".join((quoted.get("text") or "").split())
                short = words[:80] + ("…" if len(words) > 80 else "")
                what = f": „{short}“" if short else ""
                out.append(f"*Antwort auf {self._name(group, quoted)}{what}*")
            out.append("")
            if _has_media(m):
                out += self._media_lines(m, media)
            text = (m.get("text") or "").strip()
            if text:
                out += [("**Umfrage:** " if m.get("kind") == "poll" else "") + text, ""]
        return "\n".join(out).rstrip() + "\n"

    # -- runs ---------------------------------------------------------------------------

    def run(self, budget: float | None = None) -> WhatsAppReport:
        """Take over new listener events, read media for at most ``budget`` seconds
        (None = until all are read) and write the notes that changed."""
        with self._locked():
            return self._run(budget, lambda store, report: set())

    def import_export(self, archive: Path, group: str, budget: float | None = 0) -> WhatsAppReport:
        """Take over a chat export (the ZIP of "Export chat", with or without media).
        ``group``: the JID or the name of the group it belongs to."""
        with self._locked():
            return self._run(
                budget, lambda store, report: self._read_export(store, archive, group, report)
            )

    def attach_files(self, folder: Path, group: str, budget: float | None = 0) -> WhatsAppReport:
        """Fill in media files saved by hand (e.g. downloaded in WhatsApp Desktop) for the
        messages of a group that have no file yet. A file belongs to a message by its name
        (documents) or by the time in a name like ``WhatsApp Image 2026-03-01 at 10.02.20``.
        Files that match nothing are named in ``report.unmatched``."""
        with self._locked():
            return self._run(
                budget, lambda store, report: self._attach(store, folder, group, report)
            )

    def _attach(
        self, store: dict[str, Any], folder: Path, group_ref: str, report: WhatsAppReport
    ) -> set[tuple[str, str]]:
        gid = next(
            (
                g
                for g, data in store["groups"].items()
                if g == group_ref or data["name"].casefold() == group_ref.casefold()
            ),
            None,
        )
        if gid is None:
            raise ValueError(f"no group {group_ref!r} in the store")
        group = store["groups"][gid]
        store_folder = re.sub(r"[^A-Za-z0-9_-]", "_", gid.split("@")[0])
        known = {m["sha256"] for m in group["messages"].values() if m.get("sha256")}
        open_messages = sorted(
            (m for m in group["messages"].values() if _has_media(m) and not m.get("file")),
            key=lambda m: m["time"],
        )
        touched: set[tuple[str, str]] = set()
        unmatched: list[str] = []
        for path in sorted(f for f in folder.iterdir() if f.is_file()):
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            if sha in known:
                continue  # the listener or an export already brought this file
            msg = self._owner_of(path.name, open_messages)
            if msg is None:
                unmatched.append(path.name)
                continue
            open_messages.remove(msg)
            suffix = path.suffix.lower()
            if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
                suffix = ".bin"
            rel = f"{FILES_DIR}/{store_folder}/{msg['time'][:7]}/attached-{sha[:16]}{suffix}"
            target = self.files.resolve(rel)
            if not target.is_file():
                write_atomic(target, data)
            msg.update(file=rel, sha256=sha)
            msg.setdefault("filename", path.name)
            msg.pop("media_error", None)
            known.add(sha)
            report.merged += 1
            touched.add((gid, self._month(msg)))
        report.unmatched = unmatched
        return touched

    def _owner_of(self, name: str, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The message without a file that the saved file ``name`` belongs to."""

        def plain(text: str) -> str:
            return re.sub(r"[^a-z0-9]", "", text.lower())

        best: tuple[float, dict[str, Any]] | None = None
        for msg in messages:
            wanted = msg.get("filename")
            if not wanted:
                continue
            score = difflib.SequenceMatcher(None, plain(wanted), plain(name)).ratio()
            if score >= 0.85 and (best is None or score > best[0]):
                best = (score, msg)
        if best:
            return best[1]
        stamp = re.search(r"(\d{4})-(\d{2})-(\d{2}) at (\d{2})\.(\d{2})\.(\d{2})", name)
        if not stamp:
            return None
        at = datetime(*(int(x) for x in stamp.groups()), tzinfo=self.tz).timestamp()
        kind = kind_of(name)
        for msg in messages:
            if msg.get("filename") or abs(_epoch(msg["time"]) - at) > 120:
                continue
            if msg.get("kind") in (kind, "media"):
                return msg
        return None

    def _run(
        self,
        budget: float | None,
        extra: Callable[[dict[str, Any], WhatsAppReport], set[tuple[str, str]]],
    ) -> WhatsAppReport:
        report = WhatsAppReport()
        state = self._load(STATE_FILE, {"offsets": {}})
        store = self._load(STORE, {"groups": {}})
        media = self._load(MEDIA, {})
        self._indexes = {}
        touched = self._read_events(store, state, report)
        touched |= extra(store, report)
        self._save(STORE, store)
        self._save(STATE_FILE, state)
        try:
            touched |= self._read_media(store, media, state, budget, report)
        finally:
            self._save(MEDIA, media)
            self._save(STATE_FILE, state)
            if self.reader is not None:
                self.reader.close()
        self._write_notes(store, media, touched, report)
        self._save(STORE, store)  # note folders
        return report

    def _read_export(
        self, store: dict[str, Any], archive: Path, group_ref: str, report: WhatsAppReport
    ) -> set[tuple[str, str]]:
        groups: dict[str, Any] = store["groups"]
        gid = next(
            (
                g
                for g, data in groups.items()
                if g == group_ref or data["name"].casefold() == group_ref.casefold()
            ),
            None,
        )
        if gid is None:
            gid = f"{EXPORT}:{safe_name(group_ref)}"
        group = self._group(store, gid, group_ref)
        folder = re.sub(r"[^A-Za-z0-9_-]", "_", gid.split("@")[0])
        touched: set[tuple[str, str]] = set()
        with _open_export(archive) as (text, members, read):
            seen: dict[str, int] = {}
            for row in parse_export(text, self.tz):
                base = f"{row['time']}|{row['sender_name']}|{row['text']}|{row['attachment']}"
                seen[base] = seen.get(base, 0) + 1  # the same line twice in a minute
                digest = hashlib.sha1(f"{base}|{seen[base]}".encode()).hexdigest()[:16]
                msg: dict[str, Any] = {
                    "id": f"{EXPORT}:{digest}",
                    "time": row["time"],
                    "sender_name": row["sender_name"],
                    "kind": "text",
                    "text": row["text"],
                    "source": EXPORT,
                }
                name = row["attachment"]
                if name:
                    mime = mimetypes.guess_type(name)[0] or ""
                    msg.update(kind=kind_of(name, mime), mime=mime, filename=name)
                    if msg["kind"] == "audio" and ("PTT" in name or name.endswith(".opus")):
                        msg["ptt"] = True
                    if name in members:
                        data = read(name)
                        sha = hashlib.sha256(data).hexdigest()
                        suffix = PurePosixPath(name).suffix.lower()
                        if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
                            suffix = ".bin"
                        rel = f"{FILES_DIR}/{folder}/{row['time'][:7]}/export-{sha[:16]}{suffix}"
                        path = self.files.resolve(rel)
                        if not path.is_file():
                            write_atomic(path, data)
                        msg.update(file=rel, sha256=sha)
                elif row.get("kind"):
                    msg["kind"] = row["kind"]
                    for key in ("filename", "ptt"):
                        if row.get(key):
                            msg[key] = row[key]
                elif row["omitted"]:
                    msg["kind"] = "media"
                if row.get("from_me"):
                    msg["from_me"] = True
                touched |= self._add(gid, group, msg, report)
        return touched


@contextmanager
def _open_export(
    archive: Path,
) -> Iterator[tuple[str, set[str], Callable[[str], bytes]]]:
    """The chat text of an export, the names of its media files and a reader for them.
    ``archive``: the ZIP of the phone or a plain text file."""
    if archive.suffix.lower() != ".zip":
        yield archive.read_text(encoding="utf-8", errors="replace"), set(), lambda name: b""
        return
    with zipfile.ZipFile(archive) as bundle:
        members = {PurePosixPath(i.filename).name: i for i in bundle.infolist()}
        chats = sorted(n for n in members if n.lower().endswith(".txt"))
        if not chats:
            raise ValueError("no chat text file (.txt) in the export")
        chat = next((n for n in ("_chat.txt", "chat.txt") if n in chats), chats[0])
        text = bundle.read(members[chat]).decode("utf-8", errors="replace")
        yield text, set(members) - {chat}, lambda name: bundle.read(members[name])


def report_dict(report: WhatsAppReport) -> dict[str, Any]:
    return {**asdict(report), "summary": report.summary()}
