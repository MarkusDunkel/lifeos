"""A session with the owner on one application: the half-automatic way of learning.

The learning agent (``learning.py``) works alone after an application was sent. A session
does the same work with the owner before he sends: an interactive Claude on his PC goes
through the application with him, they correct the documents together, and what they learn
goes into the context with his reasons in his own words. The method and the form of the
report are the same (the block ``learning`` of the control room holds both prompts).

The session works in the vault on the PC, but three things belong to the server, where the
application lives and the documents are made from ``draft.json``. They are the commands
``lifeos session show | edit | learned <ticket>``:

- ``show``: where the application stands and which texts of the letter and the CV can change.
- ``edit``: change texts of the documents, each with the owner's reason. A changed text goes
  the way of an edit on the review page, so ``Comments.md`` shows it with its reason; a
  letter with more or fewer paragraphs is written as a whole.
- ``learned``: write the report ``Learned.md`` (marked ``by: session``) and keep the documents
  as the session left them. When the ticket then arrives in Sent and the documents are still
  those, the contract C5 is fulfilled without the learning agent (``Learning.learn``).

``edit`` and ``learned`` read JSON from standard input; every command answers with JSON.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.candidates import package_names, read_choice, write_choice
from lifeos.modules.applications.circle_parts import check_dashes
from lifeos.modules.applications.learning import (
    BLOCK,
    BY_SESSION,
    MAX_WORDS,
    SESSION_CV,
    SESSION_LETTER,
    Learned,
    add_open,
    front_matter,
    knowledge_words,
    learned_markdown,
    split_front,
)
from lifeos.modules.applications.model import Draft
from lifeos.modules.applications.pairs import PAIRS_DIR
from lifeos.modules.applications.profile import KNOWLEDGE_DIR, LEARNED_FILE, is_sent_folder
from lifeos.modules.applications.review import DraftEditor

AGENT = "application-learning"
PRINCIPLES_WORDS = 900  # a pair's Principles.md, as the method of the block says
GENERATORS = {"letter": "application-letter", "cv": "application-cv"}

Commit = Callable[[list[str], str], Any]


class SessionError(Exception):
    """The command cannot be done as asked; the message says what to do instead."""


def _words(text: str) -> int:
    return len(text.split())


class Session:
    def __init__(self, vault: Vault, index: Callable[[], dict[str, dict[str, Any]]],
                 reviews: Any, commit: Commit | None = None, definitions: Any = None,
                 timezone: str = "UTC") -> None:  # fmt: skip
        self.vault, self.index, self.reviews = vault, index, reviews
        self.commit, self.definitions = commit, definitions
        self.tz = ZoneInfo(timezone)

    # -- what the commands share ----------------------------------------------------------------

    def _application(self, ticket: int) -> tuple[str, dict[str, Any], dict[str, str]]:
        entry = self.index().get(str(ticket))
        folder = str((entry or {}).get("folder") or "")
        if not entry or not folder or not self.vault.resolve(folder).is_dir():
            raise SessionError(f"no application for ticket #{ticket}")
        names = package_names(self.vault, folder)
        for key in ("draft", "letter_text", "cv_text"):
            if not self.vault.resolve(f"{folder}/{names[key]}").is_file():
                raise SessionError("the application has no documents yet: the owner chooses one "
                                   "of the two candidates on the review page first")  # fmt: skip
        return folder, entry, names

    def _documents(self, folder: str) -> dict[str, int]:
        """The place of the letter and of the CV among the documents of the review package."""
        package = self.reviews.load(folder)
        found = {kind: i
                 for i, d in enumerate(package.documents)
                 for kind, generator in GENERATORS.items()
                 if d.view.generator == generator}  # fmt: skip
        if set(found) != set(GENERATORS):
            raise SessionError("the review package does not name the letter and the CV")
        return found

    def _draft(self, folder: str, names: dict[str, str]) -> Draft:
        text = self.vault.resolve(f"{folder}/{names['draft']}").read_text(encoding="utf-8")
        return Draft.model_validate_json(text)

    def _state(self, folder: str, names: dict[str, str]) -> dict[str, Any]:
        """How the documents stand: the words of the letter, the pages, what to look at."""
        draft = self._draft(folder, names)
        words = sum(_words(p) for p in draft.letter.paragraphs)
        warnings = check_dashes(draft.letter.paragraphs)
        warnings += check_dashes([draft.cv.profile], "CV profile")
        pages: dict[str, int] | None = None
        try:
            from lifeos.modules.applications.profile import application_address, load_profile
            from lifeos.modules.applications.render import render

            rendered = render(
                draft, load_profile(self.vault, application_address(self.vault, folder))
            )
            pages = dict(rendered.pages)
            warnings += [f"the {kind} takes {n} pages, it has to fit on one"
                         for kind, n in pages.items() if kind == "letter" and n > 1]  # fmt: skip
        except Exception as exc:  # no Typst here, or a draft that does not render
            warnings.append(f"the documents could not be rendered: {type(exc).__name__}: {exc}")
        return {"letter_words": words, "pages": pages, "warnings": warnings}

    def _limits(self) -> dict[str, Any]:
        block = self.definitions.block(BLOCK) if self.definitions is not None else None
        limit = int(block.setting("max_words", MAX_WORDS)) if block is not None else MAX_WORDS
        root = self.vault.root
        principles: dict[str, int] = {}
        pairs = self.vault.resolve(PAIRS_DIR)
        for path in sorted(pairs.glob("*/Principles.md")) if pairs.is_dir() else []:
            principles[path.parent.name] = _words(path.read_text(encoding="utf-8"))
        return {"knowledge_words": knowledge_words(root, KNOWLEDGE_DIR),
                "knowledge_limit": limit, "principles_words": principles,
                "principles_limit": PRINCIPLES_WORDS}  # fmt: skip

    # -- show -----------------------------------------------------------------------------------

    def show(self, ticket: int) -> dict[str, Any]:
        folder, entry, names = self._application(ticket)
        package = self.reviews.load(folder)
        choice = read_choice(self.vault, folder)
        chosen = str(choice.get("chosen") or "")
        candidates = cast("dict[str, Any]", choice.get("candidates") or {})
        mine = cast("dict[str, Any]", candidates.get(chosen) or {})
        source = self.vault.resolve(f"{folder}/{names['draft']}")
        texts: dict[str, list[dict[str, str]]] = {}
        for kind in GENERATORS:
            _, blocks = DraftEditor(kind).document(self.vault, source)
            texts[kind] = [{"field": b["field"], "text": b["text"]}
                           for b in blocks if b.get("field")]  # fmt: skip
        learned = self.vault.resolve(f"{folder}/{LEARNED_FILE}")
        head = split_front(learned.read_text(encoding="utf-8"))[0] if learned.is_file() else None
        return {
            "ticket": ticket, "url": entry.get("issue_url") or "", "folder": folder,
            "sent": is_sent_folder(folder), "frozen": bool(package.frozen),
            "choice": {"chosen": chosen, "pair": mine.get("pair"), "version": mine.get("version"),
                       "margin": choice.get("margin"), "reason": choice.get("reason") or "",
                       "ratings": choice.get("ratings") or {}},
            "heads_up": mine.get("heads_up") or [],
            "learned": ({"by": head.get("by") or "agent", "at": head.get("at") or ""}
                        if head is not None else None),
            "documents": texts,
            **self._state(folder, names), **self._limits(),
        }  # fmt: skip

    # -- edit -----------------------------------------------------------------------------------

    def edit(self, ticket: int, payload: dict[str, Any]) -> dict[str, Any]:
        """Change texts of the letter or the CV. ``payload``: ``edits`` (each ``field`` as
        ``show`` names it, ``text``, ``reason``) and/or ``paragraphs`` (the whole body of the
        letter, in order) with one ``reason``."""
        from lifeos.modules.workspaces.rounds import FeedbackError

        folder, _, names = self._application(ticket)
        if self.reviews.load(folder).frozen:
            raise SessionError("this application was sent; its documents no longer change")
        edits = cast("list[dict[str, Any]]", list(payload.get("edits") or []))
        paragraphs = payload.get("paragraphs")
        reason = " ".join(str(payload.get("reason") or "").split())
        if paragraphs is not None:
            new = [" ".join(str(p).split()) for p in paragraphs]
            if not new or not all(new):
                raise SessionError("`paragraphs` must be the whole body of the letter, without "
                                   "empty paragraphs")  # fmt: skip
            old = self._draft(folder, names).letter.paragraphs
            if len(new) != len(old):
                changed = self._rewrite(folder, names, new, reason)
                return {"changed": changed, **self._state(folder, names)}
            edits = [{"field": f"letter.paragraphs[{i}]", "text": text, "reason": reason}
                     for i, text in enumerate(new) if text != old[i]] + edits  # fmt: skip
        if not edits:
            raise SessionError("nothing to change: give `edits` or `paragraphs`")
        where = self._documents(folder)
        changed = 0
        for item in edits:
            field, text = str(item.get("field") or ""), str(item.get("text") or "")
            kind = field.split(".", 1)[0]
            if kind not in where:
                raise SessionError(f"not a text of the letter or the CV: {field!r}")
            try:
                result = self.reviews.edit(folder, where[kind], field, text,
                                           note=" ".join(str(item.get("reason") or "").split())
                                           or None)  # fmt: skip
            except FeedbackError as exc:
                raise SessionError(f"{field}: {exc}") from exc
            changed += 1 if result.get("changed") else 0
        return {"changed": changed, **self._state(folder, names)}

    def _rewrite(self, folder: str, names: dict[str, str], paragraphs: list[str],
                 reason: str) -> int:  # fmt: skip
        """Write the letter with another number of paragraphs: the draft and the documents
        made from it. The reason goes into the commit and, from the session, into the report."""
        source = self.vault.resolve(f"{folder}/{names['draft']}")
        data = json.loads(source.read_text(encoding="utf-8"))
        data["letter"]["paragraphs"] = paragraphs
        try:
            draft = Draft.model_validate(data)
        except ValidationError as exc:
            raise SessionError(f"the draft would be invalid: {exc}") from exc
        written = [f"{folder}/{names['draft']}"]
        write_atomic(source, draft.model_dump_json(indent=1) + "\n")
        for kind, key in (("letter", "letter_text"), ("cv", "cv_text")):
            markdown, _ = DraftEditor(kind).document(self.vault, source, data)
            target = self.vault.resolve(f"{folder}/{names[key]}")
            if not target.is_file() or target.read_text(encoding="utf-8") != markdown:
                write_atomic(target, markdown)
                written.append(f"{folder}/{names[key]}")
        if self.commit:
            name = folder.rsplit("/", 1)[-1]
            why = f"\n\nThe owner's reason: {reason}" if reason else ""
            self.commit(written, f"review: the letter written again in a session – {name}{why}\n")
        return 1

    # -- learned --------------------------------------------------------------------------------

    def learned(self, ticket: int, payload: dict[str, Any]) -> dict[str, Any]:
        """Write the report of the session. ``payload`` is what the learning agent answers
        (``Learned``: summary, lessons, reworked, master_cv, open, pairs), plus ``changed``
        (the vault files the session changed) and ``choice_reason`` (why he chose this
        candidate, in his words)."""
        folder, _, names = self._application(ticket)
        payload = dict(payload)
        changed = [str(c) for c in cast("list[Any]", payload.pop("changed", None) or [])]
        choice_reason = " ".join(str(payload.pop("choice_reason", "") or "").split())
        try:
            result = Learned.model_validate(payload)
        except ValidationError as exc:
            raise SessionError(f"the report does not have the expected form: {exc}") from exc
        name = folder.rsplit("/", 1)[-1]
        base = self.vault.resolve(folder)
        paths: list[str] = []
        notes = [f"lesson {i}: a conclusion without his word must not change the context; make "
                 "it a question under `open`"
                 for i, x in enumerate(result.lessons, 1)
                 if x.source == "inference" and x.scope != "here" and x.where.strip()]  # fmt: skip

        learned_rel = f"{folder}/{LEARNED_FILE}"
        learned_path = self.vault.resolve(learned_rel)
        frozen = bool(self.reviews.load(folder).frozen)
        if learned_path.is_file():  # a report is there (the agent's, or an earlier session's)
            day = datetime.now(self.tz).date().isoformat()
            text = learned_path.read_text(encoding="utf-8").rstrip("\n") + "\n\n"
            text += learned_markdown(name, result, changed, [], by=BY_SESSION,
                                     title=f"# Session of {day}")  # fmt: skip
        else:
            text = front_matter(BY_SESSION) + "\n" + learned_markdown(
                name, result, changed, [], by=BY_SESSION)  # fmt: skip
        write_atomic(learned_path, text)
        paths.append(learned_rel)
        if not frozen:  # the documents as the session leaves them: C5 compares with these
            for key, kept in (("letter_text", SESSION_LETTER), ("cv_text", SESSION_CV)):
                write_atomic(base / kept, (base / names[key]).read_text(encoding="utf-8"))
                paths.append(f"{folder}/{kept}")
        if choice_reason:
            choice = read_choice(self.vault, folder)
            if choice:
                choice["reason"] = choice_reason
                paths.append(write_choice(self.vault, folder, choice))
        open_rel = add_open(self.vault, name, result.open, result.pairs)
        if open_rel:
            paths.append(open_rel)
        if self.commit:
            self.commit(paths, f"agent({AGENT}): session – learned from {name}\n\n"
                               f"{result.summary.strip()}\n")  # fmt: skip
        limits = self._limits()
        if limits["knowledge_words"] > limits["knowledge_limit"]:
            notes.append(f"the knowledge folder has {limits['knowledge_words']} words, above its "
                         f"limit of {limits['knowledge_limit']}: shorten it")  # fmt: skip
        notes += [f"{pair}/Principles.md has {n} words, above {PRINCIPLES_WORDS}: shorten it"
                  for pair, n in limits["principles_words"].items()
                  if n > PRINCIPLES_WORDS]  # fmt: skip
        after = ("the application was sent already: the report was added to it" if frozen else
                 "the owner can move the ticket to Sent; the learning agent runs only if the "
                 "documents change again")  # fmt: skip
        return {"learned": learned_rel, "lessons": len(result.lessons), "notes": notes,
                "next": after, **limits}  # fmt: skip
