"""What the control room knows, read from the vault: blocks, contracts and the vocabulary.

The files lie in the knowledge hub (:data:`DEFINITIONS_DIR`), one Markdown file per block and
per contract: a front matter for the machine, a text for people and agents. The room reads
them every time it checks a contract, so a change there takes effect without a deploy. The
page shows the same files and links to them.

A starter version of every file ships with the app (``defaults/``). It is used by tests and
previews and to create the files in a new vault (:func:`write_defaults`). At run time the
vault wins; only for a file that is missing or not valid the starter version applies, and
that is reported with the reason (``problems``).

A file is found by ``room:`` (block, contract, vocabulary) and ``id:`` in its front matter,
never by its name.
"""

from __future__ import annotations

import hashlib
import re
import string
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import yaml

from lifeos.core.vault import KNOWLEDGE, Vault, write_atomic
from lifeos.modules.room.checks import CHECKS, READ, WRITTEN, Criterion
from lifeos.modules.room.contracts import (
    MISSING,
    QUALITY,
    REPAIRS,
    TECHNICAL,
    TYPES,
    ContractType,
    FieldSpec,
)

DEFINITIONS_DIR = f"{KNOWLEDGE}/Projects/LifeOS/Control Room"
DEFAULTS = Path(__file__).parent / "defaults"
KINDS = ("source", "process", "dataset", "actionable")
SUBJECTS = ("ticket", "day")
CODE, VAULT = "code", "vault"  # where a definition comes from
PROMPT = re.compile(r"(?ms)^## Prompt(?:: *([^\n]+?))? *\n(.*?)^```text\n(.*?)\n```[ \t]*$")
MAIN = "main"  # the name of a block's prompt without a name


class Invalid(ValueError):
    """A definition file that cannot be used; the message says why."""


@dataclass(frozen=True)
class Doc:
    """Where a definition lies and which state of it was read."""

    path: str  # below the vault root; for a starter version below ``defaults/``
    store: str = CODE
    rev: str = ""

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"path": self.path, "store": self.store, "rev": self.rev}
        if self.store == VAULT and self.path.startswith(KNOWLEDGE + "/"):
            out["knowledge"] = self.path[len(KNOWLEDGE) + 1 :]  # as the knowledge page links
        return out


@dataclass(frozen=True)
class ContractDef(ContractType):
    """A contract as its file defines it. ``sender`` and ``receiver`` are block ids."""

    code: str = ""  # what the page prints on the chip (C1, A2)
    process: str = ""
    # what one state is about: one application (``ticket``) or one day of a process (``day``)
    subject: str = "ticket"
    summary: str = ""
    trigger: str = ""
    fix: str = ""  # what to do when it is red and the failed criterion says nothing itself
    criteria: tuple[Criterion, ...] = ()
    body: str = ""
    doc: Doc = field(default_factory=lambda: Doc(""))
    problems: tuple[str, ...] = ()

    def section(self, heading: str) -> str:
        return section(self.body, heading)


@dataclass(frozen=True)
class BlockDef:
    id: str
    label: str
    kind: str
    process: str = ""
    parent: str = ""  # the process it lies inside
    order: int = 0
    position: str = ""  # inside a ring: "ring" or "centre"
    layout: str = ""  # of a process with an inside: "ring"
    summary: str = ""
    body: str = ""
    raw: dict[str, Any] = field(default_factory=dict[str, Any])
    prompts: dict[str, str] = field(default_factory=dict[str, str])
    doc: Doc = field(default_factory=lambda: Doc(""))
    problems: tuple[str, ...] = ()

    def setting(self, key: str, default: Any = None) -> Any:
        """A setting of the front matter; an empty one counts as not set."""
        value = self.raw.get(key)
        return default if value is None or value == "" else value


@dataclass(frozen=True)
class Vocabulary:
    raw: dict[str, Any] = field(default_factory=dict[str, Any])
    body: str = ""
    doc: Doc = field(default_factory=lambda: Doc(""))
    problems: tuple[str, ...] = ()

    def _said(self, group: str, key: str, what: str, default: str) -> str:
        entries: Any = self.raw.get(group)
        entry: Any = cast("dict[str, Any]", entries).get(key) if isinstance(entries, dict) else None
        if isinstance(entry, dict):
            return str(cast("dict[str, Any]", entry).get(what) or default)
        return default

    def label(self, group: str, key: str, default: str = "") -> str:
        return self._said(group, key, "label", default)

    def meaning(self, group: str, key: str, default: str = "") -> str:
        return self._said(group, key, "meaning", default)


@dataclass(frozen=True)
class Loaded:
    contracts: dict[str, ContractDef]
    blocks: dict[str, BlockDef]
    vocabulary: Vocabulary
    index: Doc | None = None  # the entry page of the folder
    problems: tuple[str, ...] = ()


# -- reading one file ---------------------------------------------------------------------------


def split(text: str) -> tuple[dict[str, Any], str]:
    """Front matter and body of a definition file. Raises :class:`Invalid` with the reason."""
    text = text.replace("\r\n", "\n").lstrip("﻿")
    if not text.startswith("---\n"):
        raise Invalid("no front matter (the file must begin with ---)")
    end = text.find("\n---\n", 3)
    if end < 0:
        raise Invalid("the front matter is not closed (--- on a line of its own)")
    try:
        data: Any = yaml.safe_load(text[4:end])
    except yaml.YAMLError as exc:
        raise Invalid("the front matter is not valid YAML: " + " ".join(str(exc).split())[:200]) \
            from exc  # fmt: skip
    if not isinstance(data, dict):
        raise Invalid("the front matter is not a list of keys")
    return cast("dict[str, Any]", data), text[end + 5 :].lstrip("\n")


def section(body: str, heading: str) -> str:
    """The text below ``## heading``, up to the next heading of that level."""
    match = re.search(rf"(?ms)^## {re.escape(heading)} *\n(.*?)(?=^## |\Z)", body)
    return match.group(1).strip() if match else ""


def prompts_of(body: str) -> dict[str, str]:
    """The prompts of a block: each a ``## Prompt`` (or ``## Prompt: name``) section whose
    fenced ``text`` block is exactly what the model gets."""
    return {(m.group(1) or MAIN).strip().lower(): m.group(3) for m in PROMPT.finditer(body)}


def placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def _text(data: dict[str, Any], key: str, required: bool = False) -> str:
    value = data.get(key)
    if value is None or value == "":
        if required:
            raise Invalid(f"`{key}` is missing")
        return ""
    if not isinstance(value, str | int | float):
        raise Invalid(f"`{key}` must be a text")
    return str(value)


def _criterion(item: Any, deadline: int | None) -> Criterion:
    if not isinstance(item, dict):
        raise Invalid("a criterion must have keys (id, check, text, …)")
    data = cast("dict[str, Any]", item)
    cid = _text(data, "id", required=True)
    auto = "field" if cid.startswith("field-") else {"ran": "ran", "in-time": "in_time"}.get(cid)
    check = _text(data, "check") or auto or "reported"
    if check not in CHECKS:
        raise Invalid(f"criterion {cid}: no check `{check}` (known: {', '.join(CHECKS)})")
    side = _text(data, "side") or WRITTEN
    if side not in (WRITTEN, READ):
        raise Invalid(f"criterion {cid}: `side` is written or read")
    repair = _text(data, "repair")
    if repair and repair not in REPAIRS:
        raise Invalid(f"criterion {cid}: no repair `{repair}` (known: {', '.join(REPAIRS)})")
    fault = _text(data, "fault") or QUALITY
    if fault not in (QUALITY, TECHNICAL, MISSING):
        raise Invalid(f"criterion {cid}: `fault` is quality, technical or missing")
    params: Any = data.get("params") or {}
    if not isinstance(params, dict):
        raise Invalid(f"criterion {cid}: `params` must have keys")
    params = cast("dict[str, Any]", params)
    for name, kind in CHECKS[check].items():
        value = params.get(name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise Invalid(f"criterion {cid}: `params.{name}` must be a number")
        params[name] = kind(value)
    criterion = Criterion(cid, check, _text(data, "text"), side, params, _text(data, "value"),
                          fault, _text(data, "fix"), repair)  # fmt: skip
    try:
        criterion.text.format(**(params | {"minutes": deadline or 0}))
    except (KeyError, IndexError, ValueError) as exc:
        raise Invalid(f"criterion {cid}: the text names a value that is not in `params` "
                      f"({exc})") from exc  # fmt: skip
    return criterion


def contract_of(data: dict[str, Any], body: str, doc: Doc) -> ContractDef:
    cid = _text(data, "id", required=True)
    fields: list[FieldSpec] = []
    listed: Any = data.get("fields") or []
    if not isinstance(listed, list):
        raise Invalid("`fields` must be a list")
    for item in cast("list[Any]", listed):
        if not isinstance(item, dict):
            raise Invalid("every field needs a `key`")
        f = cast("dict[str, Any]", item)
        if not f.get("key"):
            raise Invalid("every field needs a `key`")
        fields.append(FieldSpec(
            str(f["key"]), str(f.get("label") or f["key"]),
            bool(f.get("required", True)), bool(f.get("reference", False)),
        ))  # fmt: skip
    if len({f.key for f in fields}) != len(fields):
        raise Invalid("a field key is used twice")
    deadline: Any = data.get("deadline_minutes")
    if deadline is not None and deadline != "":
        if isinstance(deadline, bool) or not isinstance(deadline, int) or not 1 <= deadline <= 1440:
            raise Invalid("`deadline_minutes` must be a whole number from 1 to 1440, or empty")
    else:
        deadline = None
    repair = _text(data, "repair")
    if repair and repair not in REPAIRS:
        raise Invalid(f"no repair `{repair}` (known: {', '.join(REPAIRS)})")
    subject = _text(data, "subject") or "ticket"
    if subject not in SUBJECTS:
        raise Invalid(f"`subject` is one of {', '.join(SUBJECTS)}")
    items: Any = data.get("criteria") or []
    if not isinstance(items, list):
        raise Invalid("`criteria` must be a list")
    criteria = tuple(_criterion(i, deadline) for i in cast("list[Any]", items))
    if len({c.id for c in criteria}) != len(criteria):
        raise Invalid("a criterion id is used twice")
    keys = {f.key for f in fields}
    for c in criteria:
        if c.id.startswith("field-") and c.id.removeprefix("field-") not in keys:
            raise Invalid(f"criterion {c.id}: there is no field `{c.id.removeprefix('field-')}`")
        if c.id == "in-time" and deadline is None:
            raise Invalid("criterion in-time needs `deadline_minutes`")
    overdue = _text(data, "overdue") or "deadline passed: nothing arrived within {minutes} minutes"
    try:
        overdue = overdue.format(minutes=deadline or 0)
    except (KeyError, IndexError, ValueError) as exc:
        raise Invalid(f"`overdue` names a value that is not known ({exc})") from exc
    return ContractDef(
        id=cid, label=_text(data, "label", required=True),
        sender=_text(data, "sender", required=True),
        receiver=_text(data, "receiver", required=True), fields=tuple(fields),
        deadline_minutes=deadline, overdue=overdue if deadline else "", repair=repair,
        code=_text(data, "code") or cid, process=_text(data, "process"), subject=subject,
        summary=_text(data, "summary"), trigger=_text(data, "trigger"), fix=_text(data, "fix"),
        criteria=criteria, body=body, doc=doc,
    )  # fmt: skip


def block_of(data: dict[str, Any], body: str, doc: Doc) -> BlockDef:
    kind = _text(data, "kind", required=True)
    if kind not in KINDS:
        raise Invalid(f"`kind` is one of {', '.join(KINDS)}")
    order: Any = data.get("order") or 0
    if isinstance(order, bool) or not isinstance(order, int):
        raise Invalid("`order` must be a whole number")
    return BlockDef(
        id=_text(data, "id", required=True), label=_text(data, "label", required=True),
        kind=kind, process=_text(data, "process"), parent=_text(data, "parent"), order=order,
        position=_text(data, "position"), layout=_text(data, "layout"),
        summary=_text(data, "summary"), body=body, raw=data, prompts=prompts_of(body), doc=doc,
    )  # fmt: skip


def _parse(text: str, doc: Doc) -> ContractDef | BlockDef | Vocabulary | None:
    """What a file defines; None for a file that is not a definition (no ``room:`` key, or
    the entry page)."""
    data, body = split(text)
    what = data.get("room")
    if what == "contract":
        return contract_of(data, body, doc)
    if what == "block":
        return block_of(data, body, doc)
    if what == "vocabulary":
        return Vocabulary(data, body, doc)
    return None


def _rev(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _legacy(kind: ContractType) -> ContractDef:
    """A contract of an earlier circle, defined in code."""
    return ContractDef(kind.id, kind.label, kind.sender, kind.receiver, kind.fields,
                       kind.deadline_minutes, kind.overdue, kind.repair, code=kind.id,
                       doc=Doc(f"built-in: {kind.id}"))  # fmt: skip


# -- the starter version ------------------------------------------------------------------------


def default_files() -> dict[str, str]:
    """The starter version: path below the folder -> text."""
    return {
        p.relative_to(DEFAULTS).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(DEFAULTS.rglob("*.md"))
    }


def _load_defaults() -> Loaded:
    contracts: dict[str, ContractDef] = {k: _legacy(t) for k, t in TYPES.items()}
    blocks: dict[str, BlockDef] = {}
    vocabulary = Vocabulary()
    for rel, text in default_files().items():
        found = _parse(text, Doc(f"defaults/{rel}", CODE, _rev(text)))
        if isinstance(found, ContractDef):
            contracts[found.id] = found
        elif isinstance(found, BlockDef):
            blocks[found.id] = found
        elif isinstance(found, Vocabulary):
            vocabulary = found
    return Loaded(contracts, blocks, vocabulary)


_defaults: Loaded | None = None


def defaults() -> Loaded:
    global _defaults  # noqa: PLW0603 - read once per process
    if _defaults is None:
        _defaults = _load_defaults()
    return _defaults


def _fits(found: BlockDef, starter: BlockDef | None) -> None:
    """A block's prompts must be the ones the code fills in: same names, same placeholders."""
    if starter is None:
        return
    for name, text in starter.prompts.items():
        mine = found.prompts.get(name)
        title = "## Prompt" if name == MAIN else f"## Prompt: {name}"
        if mine is None:
            raise Invalid(f"the section `{title}` with its ```text block is missing")
        if placeholders(mine) != placeholders(text):
            want = ", ".join(sorted("{" + p + "}" for p in placeholders(text))) or "none"
            raise Invalid(f"`{title}` must use exactly these placeholders: {want}")


# -- the definitions of a vault -------------------------------------------------------------------


class Definitions:
    """The definitions that apply now: the vault's, and the starter version where the vault
    has none. Reads are cached until a file of the folder changes."""

    def __init__(self, vault: Vault | None = None) -> None:
        self.vault = vault
        self._key: tuple[tuple[str, int, int], ...] | None = None
        self._loaded: Loaded = defaults()

    def _files(self) -> list[Path]:
        if self.vault is None:
            return []
        root = self.vault.root / DEFINITIONS_DIR
        try:
            return sorted(p for p in root.rglob("*.md") if p.is_file())
        except OSError:
            return []

    def load(self) -> Loaded:
        files = self._files()
        key: list[tuple[str, int, int]] = []
        for path in files:
            try:
                stat = path.stat()
            except OSError:
                continue
            key.append((str(path), stat.st_mtime_ns, stat.st_size))
        if self._key is not None and tuple(key) == self._key:
            return self._loaded
        self._loaded, self._key = self._read(files), tuple(key)
        return self._loaded

    def _read(self, files: list[Path]) -> Loaded:
        base = defaults()
        contracts, blocks = dict(base.contracts), dict(base.blocks)
        vocabulary, index = base.vocabulary, None
        problems: list[str] = []
        seen: set[tuple[str, str]] = set()
        assert self.vault is not None or not files
        for path in files:
            rel = path.relative_to(cast(Vault, self.vault).root).as_posix()
            text = ""
            try:
                text = path.read_text(encoding="utf-8")
                doc = Doc(rel, VAULT, _rev(text))
                found = _parse(text, doc)
                if found is None:
                    if rel == f"{DEFINITIONS_DIR}/Control Room.md":
                        index = doc
                    continue
                what = "vocabulary" if isinstance(found, Vocabulary) else type(found).__name__
                ident = "" if isinstance(found, Vocabulary) else found.id
                if (what, ident) in seen:
                    raise Invalid(f"the id `{ident}` is defined in a second file")
                if isinstance(found, BlockDef):
                    _fits(found, base.blocks.get(found.id))
                seen.add((what, ident))
            except (OSError, UnicodeDecodeError, Invalid) as exc:
                problem = f"{rel}: {exc}"
                problems.append(problem)
                # say so at the starter version that stands in; the `room:` and `id:` lines
                # survive most mistakes (a block and a contract may share an id)
                named = re.search(r"(?m)^id: *([^\s#]+)", text)
                what = re.search(r"(?m)^room: *([^\s#]+)", text)
                broken = named.group(1) if named else ""
                is_block = bool(what) and what.group(1) == "block"  # type: ignore[union-attr]
                if broken in base.contracts and not is_block:
                    contracts[broken] = replace(base.contracts[broken], problems=(problem,))
                elif broken in base.blocks and is_block:
                    blocks[broken] = replace(base.blocks[broken], problems=(problem,))
                continue
            if isinstance(found, ContractDef):
                contracts[found.id] = found
            elif isinstance(found, BlockDef):
                blocks[found.id] = found
            else:
                vocabulary = found
        return Loaded(contracts, blocks, vocabulary, index, tuple(problems))

    # -- lookups ----------------------------------------------------------------------------------

    def contract(self, ident: str) -> ContractDef | None:
        return self.load().contracts.get(ident)

    def block(self, ident: str) -> BlockDef | None:
        return self.load().blocks.get(ident)

    def label(self, block: str) -> str:
        """The name of a block; a text that is no block id stands for itself."""
        found = self.block(block)
        return found.label if found else block

    def inside(self, parent: str) -> list[BlockDef]:
        """The blocks of a chain (``parent`` empty) or of a process's inside, in order."""
        blocks = [b for b in self.load().blocks.values() if b.parent == parent]
        return sorted(blocks, key=lambda b: (b.order, b.id))

    def chain(self, process: str) -> list[BlockDef]:
        """The blocks of one process's chain, in order (a block without a process belongs to
        the applications)."""
        return [b for b in self.inside("") if (b.process or "applications") == process]

    def between(self, parent: str) -> list[ContractDef]:
        """The contracts whose sender lies in the chain or inside ``parent``."""
        ids = {b.id for b in self.inside(parent)}
        return [c for c in self.load().contracts.values() if c.sender in ids]

    def prompt(self, block: str, name: str = MAIN) -> str:
        found = self.block(block)
        if found is None or name not in found.prompts:
            raise KeyError(f"no prompt `{name}` in block `{block}`")
        return found.prompts[name]

    def repair_label(self, action: str) -> str:
        return self.load().vocabulary.label("repairs", action, REPAIRS.get(action, action))

    # -- for the page ---------------------------------------------------------------------------

    def contract_json(self, c: ContractDef) -> dict[str, Any]:
        from lifeos.modules.room.checks import criteria_of

        parent = self.block(c.sender)
        return {
            "id": c.id, "code": c.code or c.id, "label": c.label, "process": c.process,
            "subject": c.subject, "parent": parent.parent if parent else "",
            "sender": c.sender, "receiver": c.receiver,
            "senderLabel": self.label(c.sender), "receiverLabel": self.label(c.receiver),
            "summary": c.summary, "trigger": c.trigger, "deadlineMinutes": c.deadline_minutes,
            "repair": c.repair, "repairLabel": self.repair_label(c.repair) if c.repair else "",
            "fix": c.fix,
            "fields": [{"key": f.key, "label": f.label, "required": f.required,
                        "reference": f.reference} for f in c.fields],
            "criteria": [{"id": k.id, "check": k.check, "side": k.side, "text": k.shown(),
                          "fix": k.fix, "repair": k.repair, "params": k.params}
                         for k in criteria_of(c)],
            "body": c.body, "doc": c.doc.json(), "problems": list(c.problems),
        }  # fmt: skip

    def block_json(self, b: BlockDef) -> dict[str, Any]:
        from lifeos.modules.room.access import entries_json

        settings = {k: v for k, v in b.raw.items()
                    if k in ("model", "models", "effort", "max_searches", "revisions",
                             "budget_eur", "agent", "timeout_minutes", "max_turns",
                             "read_mark", "maybe_fit", "round_minutes", "parallel",
                             "sample_slots", "manual_limit", "window_days",
                             "max_words", "rederive_every", "every_days", "min_new_votes",
                             "min_votes", "weak_share", "write_per_day", "board_places",
                             "away_days", "company_days")
                    and v not in (None, "")}  # fmt: skip
        return {
            "id": b.id, "label": b.label, "kind": b.kind, "process": b.process,
            "parent": b.parent, "order": b.order, "position": b.position, "layout": b.layout,
            "summary": b.summary, "inside": bool(self.inside(b.id)), "settings": settings,
            "prompts": sorted(b.prompts), "body": b.body, "doc": b.doc.json(),
            "problems": list(b.problems),
            # where in the vault its agent works: always read, read on demand, changed
            "access": entries_json(b, self.vault),
        }  # fmt: skip

    def to_json(self) -> dict[str, Any]:
        loaded = self.load()
        legacy = set(TYPES)
        return {
            "dir": DEFINITIONS_DIR,
            "index": loaded.index.json() if loaded.index else None,
            "vocabulary": {k: v for k, v in loaded.vocabulary.raw.items() if k != "room"}
            | {"body": loaded.vocabulary.body, "doc": loaded.vocabulary.doc.json()},
            "blocks": [self.block_json(b) for b in
                       sorted(loaded.blocks.values(), key=lambda b: (b.parent, b.order, b.id))],
            "contracts": [self.contract_json(c) for c in loaded.contracts.values()
                          if c.id not in legacy],
            "problems": list(loaded.problems),
        }  # fmt: skip


def write_defaults(vault: Vault) -> list[str]:
    """Create the files the vault does not have yet (by ``room:`` and ``id:``, wherever they
    lie in the folder). Never overwrites. Returns the paths written."""
    have: set[tuple[str, str]] = set()
    names: set[str] = set()
    root = vault.root / DEFINITIONS_DIR
    existing: list[Path] = sorted(root.rglob("*.md")) if root.is_dir() else []
    for path in existing:
        names.add(path.relative_to(root).as_posix())
        try:
            data, _ = split(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, Invalid):
            continue
        have.add((str(data.get("room") or ""), str(data.get("id") or "")))
    written: list[str] = []
    for rel, text in default_files().items():
        data, _ = split(text)
        if rel in names or (str(data.get("room") or ""), str(data.get("id") or "")) in have:
            continue
        target = f"{DEFINITIONS_DIR}/{rel}"
        # the folder lies in the knowledge hub: the path is checked against that zone
        write_atomic(vault.resolve(target.removeprefix(KNOWLEDGE + "/"), zone=KNOWLEDGE), text)
        written.append(target)
    return written
