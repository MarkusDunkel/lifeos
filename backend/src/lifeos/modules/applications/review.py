"""The application as a review package: readable letter and CV, PDFs only on request.

The writer stores the letter and the CV as Markdown next to ``draft.json`` and describes
them in ``review.yaml`` (see ``lifeos.modules.reviews.package``). The review page shows the
Markdown for comments on the content and generates the PDF beside it for the layout.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from lifeos.core.vault import Vault
from lifeos.modules.applications.model import CvSelection, Draft

FROM_MASTER = "comes from the master CV – comment on it instead"
FIELD_RE = re.compile(r"([a-z_]+)|\[(\d+)\]")


class EditError(Exception):
    """A text of the draft cannot be changed like this (HTTP 400)."""


class _Text:
    """Markdown in the making, with the blocks that stand for a text of the draft.

    A block is ``{start, end, field, text, locked}``: the lines it takes (one-based,
    inclusive), the path of its text in ``draft.json`` (``field``, with the text as it is
    stored) or why it cannot be edited (``locked``).
    """

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.blocks: list[dict[str, Any]] = []

    def add(self, line: str, field: str | None = None, text: str | None = None,
            locked: str | None = None) -> None:  # fmt: skip
        start = len(self.lines) + 1
        self.lines += line.split("\n")
        if line.strip() and (field or locked):
            self.blocks.append({"start": start, "end": len(self.lines), "field": field,
                                "text": text, "locked": locked})  # fmt: skip

    def gap(self) -> None:
        self.lines.append("")


def letter_blocks(draft: Draft) -> tuple[str, list[dict[str, Any]]]:
    """The letter as Markdown and its blocks (see :class:`_Text`)."""
    letter = draft.letter
    t = _Text()
    t.add(f"# {letter.subject}", "letter.subject", letter.subject)
    t.gap()
    t.add("  \n".join(letter.recipient), locked="the address: comment on it instead")
    t.gap()
    t.add(letter.salutation, "letter.salutation", letter.salutation)
    t.gap()
    for i, paragraph in enumerate(letter.paragraphs):
        t.add(paragraph.strip(), f"letter.paragraphs[{i}]", paragraph)
        t.gap()
    t.add(letter.closing, "letter.closing", letter.closing)
    return "\n".join(t.lines) + "\n", t.blocks


def letter_markdown(draft: Draft) -> str:
    return letter_blocks(draft)[0]


def cv_blocks(
    cv: dict[str, Any], selection: CvSelection | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """The resolved CV (``resolve_cv``) as Markdown, with the section titles of the PDF, and
    its blocks. Without the ``selection`` it was resolved from, no block can be edited."""
    titles: dict[str, str] = cv.get("sections") or {}
    positions: list[dict[str, Any]] = cv["positions"]
    education: list[dict[str, Any]] = cv["education"]
    rows: list[dict[str, Any]] = cv.get("rows") or []
    edit = selection is not None
    t = _Text()
    t.add(f"# {cv['headline']}", "cv.headline" if edit else None, cv["headline"])
    t.gap()
    t.add(cv["profile"].strip(), "cv.profile" if edit else None, cv["profile"])
    t.gap()

    def bullets(items: list[dict[str, Any]], where: str) -> None:
        for j, b in enumerate(items):
            t.add(f"- {b['text']}", f"{where}.bullets[{j}].text" if edit else None, b["text"])

    if positions:
        t.add(f"## {titles.get('experience', 'Experience')}")
        t.gap()
    for i, pos in enumerate(positions):
        where = ", ".join(p for p in (pos.get("company"), pos.get("place")) if p)
        t.add(f"### {pos['title']}", locked=FROM_MASTER)
        t.gap()
        t.add(f"{where} · {pos.get('period', '')}".strip(" ·"), locked=FROM_MASTER)
        t.gap()
        bullets(pos["bullets"], f"cv.positions[{i}]")
        t.gap()
    if education:
        t.add(f"## {titles.get('education', 'Education')}")
        t.gap()
    for i, edu in enumerate(education):
        where = f"{edu.get('institution', '')} · {edu.get('period', '')}".strip(" ·")
        t.add(f"### {edu.get('degree', '')}", locked=FROM_MASTER)
        t.gap()
        t.add(where, locked=FROM_MASTER)
        t.gap()
        if edu.get("detail"):
            t.add(str(edu["detail"]), locked=FROM_MASTER)
            t.gap()
        bullets(edu.get("bullets", []), f"cv.education[{i}]")
        if edu.get("bullets"):
            t.gap()
    if rows:
        t.add(f"## {titles.get('more', 'More')}")
        t.gap()
    # where the rows come from (see ``more_rows``): the draft's own rows, its skill groups
    # (the indented rows), or the master
    own = bool(selection and selection.more_rows)
    groups = bool(selection and selection.skill_groups) and not own
    group = 0
    for k, r in enumerate(rows):
        field = None
        if own and r["items"]:
            field = f"cv.more_rows[{k}].items"
        elif groups and r.get("indent"):
            field = f"cv.skill_groups[{group}].items"
        group += bool(r.get("indent"))
        locked = None if field else FROM_MASTER
        if not r["items"]:
            t.add(f"- **{r['label']}:**", locked=locked)
        elif r.get("indent"):
            t.add(f"  - {r['label']}: {r['items']}", field, r["items"], locked)
        else:
            t.add(f"- **{r['label']}:** {r['items']}", field, r["items"], locked)
    text = "\n".join(t.lines).rstrip() + "\n"
    return text, t.blocks


def cv_markdown(cv: dict[str, Any]) -> str:
    return cv_blocks(cv)[0]


# -- editing a text of the draft on the review page -------------------------------------------


def _steps(field: str) -> list[str | int]:
    steps: list[str | int] = []
    rest = field
    while rest:
        m = FIELD_RE.match(rest.lstrip("."))
        if not m:
            raise EditError(f"not a field of the draft: {field}")
        steps.append(m.group(1) if m.group(1) else int(m.group(2)))
        rest = rest.lstrip(".")[m.end() :]
    return steps


def set_field(data: dict[str, Any], field: str, text: str) -> None:
    """Set the text at ``field`` (e.g. ``cv.positions[0].bullets[1].text``) in a draft."""
    steps = _steps(field)
    node: Any = data
    try:
        for step in steps[:-1]:
            node = node[step]
        if not isinstance(node[steps[-1]], str):
            raise EditError(f"not a text of the draft: {field}")
        node[steps[-1]] = text
    except (KeyError, IndexError, TypeError) as exc:
        raise EditError(f"not a field of the draft: {field}") from exc


class DraftEditor:
    """The letter or the CV of an application (``kind``) as editable blocks of its draft.

    The Markdown beside ``draft.json`` is made from the draft, so the review page changes
    the draft and writes the Markdown again; ``blocks`` says which lines stand for which
    text. Facts that come from the master CV are locked.
    """

    def __init__(self, kind: str) -> None:
        self.kind = kind

    def document(
        self, vault: Vault, input_path: Path, data: dict[str, Any] | None = None
    ) -> tuple[str, list[dict[str, Any]]]:
        """Markdown and blocks of the draft in ``input_path`` (or of ``data`` instead)."""
        from lifeos.modules.applications.model import resolve_cv
        from lifeos.modules.applications.profile import load_profile

        if data is None:
            data = json.loads(input_path.read_text(encoding="utf-8"))
        draft = Draft.model_validate(data)
        if self.kind == "letter":
            return letter_blocks(draft)
        master = load_profile(vault).master
        return cv_blocks(resolve_cv(draft.cv, master, draft.language), draft.cv)

    def change(self, input_path: Path, field: str, text: str) -> tuple[dict[str, Any], str]:
        """The draft with ``text`` at ``field``: as data and as the file's new content."""
        data = json.loads(input_path.read_text(encoding="utf-8"))
        set_field(data, field, text)
        try:
            draft = Draft.model_validate(data)
        except ValueError as exc:
            raise EditError(f"the draft would be invalid: {exc}") from exc
        return data, draft.model_dump_json(indent=1) + "\n"


def package_yaml(
    title: str, ticket: str | None, files: dict[str, str], labels: dict[str, str]
) -> str:
    """``review.yaml`` for an application folder (``files`` as in the writer)."""
    documents = [
        {"label": labels["letter"], "source": files["letter_text"],
         "view": {"type": "pdf-generated", "generator": "application-letter",
                  "input": files["draft"]}},
        {"label": labels["cv"], "source": files["cv_text"],
         "view": {"type": "pdf-generated", "generator": "application-cv",
                  "input": files["draft"]}},
        {"label": labels["notes"], "source": files["notes"], "view": {"type": "markdown"}},
        {"label": labels["research"], "source": files["research"], "view": {"type": "markdown"}},
    ]  # fmt: skip
    data: dict[str, Any] = {"title": title}
    if ticket:
        data["ticket"] = ticket
    data["documents"] = documents
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
