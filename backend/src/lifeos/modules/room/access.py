"""Where in the vault the agent of a block works: what it always reads, what it may look
into, and what it changes.

A block states it in its front matter::

    access:
      always:    [Career/Applications/START.md, Career/Applications/Knowledge/]
      on_demand: [Career/Applications/Sent/]
      write:     ["{application}/"]

Paths are relative to the knowledge hub; a folder ends with ``/``. ``{application}`` stands
for the folder of the application a run works on. An entry may also be a mapping with ``path``
and ``note``.

The same statement drives three things: the page shows it (:func:`entries_json`), the prompt
is built from it (:func:`knowledge_text`, :func:`places_text`), and what an agent with write
tools changed is checked against it (:func:`may_write`).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from lifeos.core.vault import KNOWLEDGE, Vault
from lifeos.modules.room.definitions import BlockDef

ALWAYS, ON_DEMAND, WRITE = "always", "on_demand", "write"
MODES = (ALWAYS, ON_DEMAND, WRITE)
APPLICATION = "{application}"
CHILDREN = 12  # how many entries of a folder the page lists
NONE = "(none)"


@dataclass(frozen=True)
class Place:
    mode: str
    label: str  # as the block file states it
    note: str = ""

    @property
    def pattern(self) -> bool:
        return "{" in self.label

    @property
    def folder(self) -> bool:
        return self.label.endswith("/")

    def path(self, application: str = "") -> str:
        """The path below the vault root. ``application`` (a vault path) fills the pattern."""
        label = self.label.rstrip("/")
        if label.startswith(APPLICATION):
            return (application or APPLICATION) + label[len(APPLICATION) :]
        return f"{KNOWLEDGE}/{label}"


def places(block: BlockDef | None, mode: str | None = None) -> list[Place]:
    """The places a block states, in the order always, on demand, write."""
    raw: Any = block.raw.get("access") if block is not None else None
    if not isinstance(raw, dict):
        return []
    found: list[Place] = []
    for key in MODES if mode is None else (mode,):
        items: Any = cast("dict[str, Any]", raw).get(key)
        for item in cast("list[Any]", items) if isinstance(items, list) else []:
            if isinstance(item, dict):
                entry = cast("dict[str, Any]", item)
                label, note = str(entry.get("path") or "").strip(), str(entry.get("note") or "")
            else:
                label, note = str(item or "").strip(), ""
            if label and ".." not in label.split("/") and not label.startswith("/"):
                found.append(Place(key, label, note.strip()))
    return found


def _inside(vault: Vault, rel: str) -> Path | None:
    try:
        return vault.resolve(rel)
    except (ValueError, OSError):
        return None


def _knowledge(rel: str) -> str | None:
    """The path the knowledge page opens, or None when it lies outside the hub."""
    return rel[len(KNOWLEDGE) + 1 :] if rel.startswith(KNOWLEDGE + "/") else None


def entries_json(block: BlockDef, vault: Vault | None) -> list[dict[str, Any]]:
    """The places of a block for the page: each resolved against the vault as it is now."""
    out: list[dict[str, Any]] = []
    for place in places(block):
        rel = place.path()
        entry: dict[str, Any] = {
            "mode": place.mode, "label": place.label, "path": rel,
            "kind": "pattern" if place.pattern else "folder" if place.folder else "file",
            "exists": False, "knowledge": None, "children": [], "more": 0, "note": place.note,
        }  # fmt: skip
        path = None if place.pattern or vault is None else _inside(vault, rel)
        if path is not None and path.exists():
            entry["exists"] = True
            entry["knowledge"] = _knowledge(rel)
            if path.is_dir():
                entry["kind"] = "folder"
                inside = sorted((p for p in path.iterdir() if not p.name.startswith(".")),
                                key=lambda p: (p.is_file(), p.name.lower()))  # fmt: skip
                entry["children"] = [
                    {"name": p.name, "kind": "folder" if p.is_dir() else "file",
                     "knowledge": _knowledge(f"{rel}/{p.name}")}
                    for p in inside[:CHILDREN]
                ]  # fmt: skip
                entry["more"] = max(0, len(inside) - CHILDREN)
        out.append(entry)
    return out


def knowledge_files(vault: Vault, block: BlockDef | None) -> list[str]:
    """The Markdown files a block always reads, as vault paths: a file as stated, of a folder
    every Markdown file directly inside."""
    found: list[str] = []
    for place in places(block, ALWAYS):
        if place.pattern:
            continue
        rel = place.path()
        path = _inside(vault, rel)
        if path is None:
            continue
        if path.is_dir():
            found += [f"{rel}/{p.name}" for p in sorted(path.glob("*.md"))]
        elif path.is_file() and path.suffix == ".md":
            found.append(rel)
    return list(dict.fromkeys(found))


def knowledge_text(vault: Vault, block: BlockDef | None) -> str:
    """What a block always reads, in full, for its prompt: one section per file."""
    parts: list[str] = []
    for rel in knowledge_files(vault, block):
        path = _inside(vault, rel)
        if path is None:
            continue
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            continue
        parts.append(f'<file path="{rel}">\n{text}\n</file>')
    return "\n\n".join(parts) or NONE


def places_text(block: BlockDef | None, application: str = "", tools: bool = True) -> str:
    """Where else the agent may look, and what it changes: the lines for its prompt."""
    lines: list[str] = []
    for place in places(block, ON_DEMAND):
        note = f" – {place.note}" if place.note else ""
        lines.append(f"- read when it helps: `{place.path(application)}`{note}")
    for place in places(block, WRITE):
        note = f" – {place.note}" if place.note else ""
        lines.append(f"- yours to change: `{place.path(application)}`{note}")
    if not lines:
        return NONE
    head = ("Paths are relative to the vault root, your working directory."
            if tools else
            "This run has no file tools: you cannot open these places now.")  # fmt: skip
    return head + "\n" + "\n".join(lines)


def may_write(block: BlockDef | None, rel: str, application: str = "") -> bool:
    """Is the vault path ``rel`` inside a place the block may change?"""
    for place in places(block, WRITE):
        if place.pattern and not application:
            continue
        target = place.path(application)
        if rel == target or (place.folder and rel.startswith(target + "/")):
            return True
    return False
