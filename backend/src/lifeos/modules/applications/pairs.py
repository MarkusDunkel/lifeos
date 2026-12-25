"""Pairs: two complete contexts that write every application side by side.

A pair is a writer and a reviewer that belong together: what the writer reads and is asked
to do, and what the reviewer (``Editor.md``, the name kept from when it rewrote the draft)
looks for in the draft. The reviewer gives points; the same writer weighs them in its own
conversation and has the last word. The two stages of a pair are tuned to
each other and are never mixed with the stages of another pair. Every application is written
by two pairs; the owner sees two candidates, blind, and chooses one
(:mod:`lifeos.modules.applications.candidates`). A pair that loses more often is changed by
the pair learning (:mod:`lifeos.modules.applications.pairlearning`), one change at a time,
each with a new version number.

Layout below ``Career/Applications/Pairs/<name>/``::

    Pair.md     front matter ``pair: "1"``, ``version: 3``; the approach; ``## Changes``
    Writer.md   front matter like the writer's block (models, effort, access);
                ``## Prompt: cv`` and ``## Prompt: letter`` with the block's placeholders
    Editor.md   front matter like the reviewer's block (model, effort, access);
                ``## Prompt``, which may use ``{knowledge}``
    …           the knowledge of the pair, named under ``access.always`` of its files

What a pair leaves open (the routing of comments, the labels) comes from the writer's and
the reviewer's block of the control room. Without two valid pairs the circle writes one
candidate, as before.

A pair with ``active: false`` in its ``Pair.md`` is paused: it writes no new application
and takes no part in the pair learning, but it still finishes an application whose owner
chose its candidate. With one active pair the comparison is off; deleting the line turns
it on again.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from typing import Any

from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.profile import APPLICATIONS_DIR
from lifeos.modules.room.contracts import MANAGER, WRITER
from lifeos.modules.room.definitions import (
    MAIN,
    VAULT,
    BlockDef,
    Definitions,
    Doc,
    Invalid,
    placeholders,
    prompts_of,
    split,
)

PAIRS_DIR = f"{APPLICATIONS_DIR}/Pairs"
PAIR_FILE, WRITER_FILE, EDITOR_FILE = "Pair.md", "Writer.md", "Editor.md"
EDITOR_MAY_USE = {"knowledge"}  # what the code can fill into an editor's prompt
CHANGES = "## Changes"


@dataclass(frozen=True)
class Pair:
    key: str  # what its Pair.md calls it ("1", "2")
    folder: str  # vault path
    version: int
    label: str
    writer: BlockDef
    editor: BlockDef
    active: bool = True  # ``active: false`` in Pair.md pauses it (see the module docstring)

    def refs(self) -> list[dict[str, Any]]:
        """Which state of its files a run worked by."""
        return [self.writer.doc.json(), self.editor.doc.json()]


def _read(vault: Vault, rel: str) -> tuple[dict[str, Any], str, Doc]:
    try:
        text = vault.resolve(rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Invalid(f"cannot be read ({type(exc).__name__})") from exc
    data, body = split(text)
    return data, body, Doc(rel, VAULT, hashlib.sha256(text.encode("utf-8")).hexdigest()[:12])


def _stage(vault: Vault, rel: str, base: BlockDef, names: tuple[str, ...],
           may_use: set[str] | None = None) -> BlockDef:  # fmt: skip
    """One stage of a pair as a block: the base block of the control room with the pair's
    settings, places and prompts. ``may_use``: the placeholders its prompts may use; None
    means exactly those of the base block's prompt."""
    data, body, doc = _read(vault, rel)
    prompts = prompts_of(body)
    for name in names:
        title = "## Prompt" if name == MAIN else f"## Prompt: {name}"
        mine = prompts.get(name)
        if mine is None:
            raise Invalid(f"the section `{title}` with its ```text block is missing")
        try:
            used = placeholders(mine)
        except ValueError as exc:
            raise Invalid(f"`{title}` has a brace that is not a placeholder ({exc})") from exc
        if may_use is None:
            want = placeholders(base.prompts.get(name, ""))
            if used != want:
                listed = ", ".join(sorted("{" + p + "}" for p in want)) or "none"
                raise Invalid(f"`{title}` must use exactly these placeholders: {listed}")
        elif not used <= may_use:
            extra = ", ".join(sorted("{" + p + "}" for p in used - may_use))
            raise Invalid(f"`{title}` uses a placeholder the code cannot fill: {extra}")
    return replace(base, raw=data, prompts=base.prompts | {n: prompts[n] for n in names},
                   body=body, doc=doc, problems=())  # fmt: skip


def load_pairs(vault: Vault, definitions: Definitions) -> tuple[list[Pair], list[str]]:
    """The pairs of the vault that can be used, by key, and why the others cannot."""
    root = vault.resolve(PAIRS_DIR)
    writer, editor = definitions.block(WRITER), definitions.block(MANAGER)
    if not root.is_dir() or writer is None or editor is None:
        return [], []
    pairs: dict[str, Pair] = {}
    problems: list[str] = []
    for path in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        folder = f"{PAIRS_DIR}/{path.name}"
        try:
            data, _, _ = _read(vault, f"{folder}/{PAIR_FILE}")
            key = str(data.get("pair") or "").strip()
            if not key:
                raise Invalid(f"`pair` is missing in {PAIR_FILE}")
            if key in pairs:
                raise Invalid(f"the pair `{key}` is defined in a second folder")
            version = data.get("version")
            if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                raise Invalid(f"`version` in {PAIR_FILE} must be a whole number from 1")
            pairs[key] = Pair(
                key, folder, version, str(data.get("label") or path.name),
                _stage(vault, f"{folder}/{WRITER_FILE}", writer, ("cv", "letter")),
                _stage(vault, f"{folder}/{EDITOR_FILE}", editor, (MAIN,), EDITOR_MAY_USE),
                data.get("active") is not False,
            )  # fmt: skip
        except Invalid as exc:
            problems.append(f"{folder}: {exc}")
    return [pairs[k] for k in sorted(pairs)], problems


def active_pairs(pairs: list[Pair]) -> list[Pair]:
    """The pairs that write new applications and are compared."""
    return [p for p in pairs if p.active]


def bump(vault: Vault, pair: Pair, day: str, change: str, reason: str) -> tuple[int, str]:
    """The pair has a new version: count it up in ``Pair.md`` and add the change to its log.
    Returns the new version and the path written."""
    rel = f"{pair.folder}/{PAIR_FILE}"
    path = vault.resolve(rel)
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    version = pair.version + 1
    text, done = re.subn(r"(?m)^version: *\d+ *$", f"version: {version}", text, count=1)
    if not done:
        raise Invalid(f"`version` is missing in {rel}")
    line = f"- v{version} ({day}): {' '.join(change.split())} Why: {' '.join(reason.split())}"
    if CHANGES not in text:
        text = text.rstrip() + f"\n\n{CHANGES}\n"
    head, _, rest = text.partition(CHANGES)
    section, mark, after = rest.partition("\n## ")
    section = "\n\n" + "\n".join([*section.strip().splitlines(), line]).strip() + "\n"
    write_atomic(path, head + CHANGES + section + (f"\n## {after}" if mark else ""))
    return version, rel
