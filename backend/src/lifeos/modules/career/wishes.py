"""The owner's job wishes (``Career/Wishes.md``) and the one section the AI writes there.

The owner keeps the document himself. Only the section :data:`LEARNED` is written by the job
learning (:mod:`lifeos.modules.career.joblearning`): what the applications he started show.
The section :data:`CLAIM` (the level he aims for) is his alone; the code never writes it.
"""

from __future__ import annotations

import re

LEARNED = "Gelernt aus Bewerbungen"  # the section the job learning rewrites
CLAIM = "Anspruch"  # the owner's level: never written by the AI

_HEADING = re.compile(r"^##\s+(.+?)\s*$")


def _bounds(lines: list[str], title: str) -> tuple[int, int] | None:
    """The line range of the section ``title`` (heading included), up to the next heading of
    the same or a higher level."""
    start = next((i for i, line in enumerate(lines)
                  if (m := _HEADING.match(line)) and m.group(1) == title), None)  # fmt: skip
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^#{1,2}\s", lines[i])),
               len(lines))  # fmt: skip
    return start, end


def section(text: str, title: str = LEARNED) -> str:
    """The body of a section (without its heading), empty when there is none."""
    lines = text.splitlines()
    found = _bounds(lines, title)
    if found is None:
        return ""
    return "\n".join(lines[found[0] + 1 : found[1]]).strip()


def without(text: str, title: str = LEARNED) -> str:
    """The document without a section: what the owner wrote himself."""
    lines = text.splitlines()
    found = _bounds(lines, title)
    if found is None:
        return text
    return "\n".join(lines[: found[0]] + lines[found[1] :])


def body(text: str) -> str:
    """A section body as the AI may write it: no heading of the levels that would open or end
    a section (they become third-level headings)."""
    out = [re.sub(r"^#{1,2}(\s)", r"###\1", line) for line in text.strip().splitlines()]
    return "\n".join(out).strip()


def replace(text: str, new: str, title: str = LEARNED) -> str:
    """The document with the body of ``title`` replaced by ``new``; the section is added at
    the end when it is missing. Nothing else changes."""
    lines = text.splitlines()
    block = [f"## {title}", "", *body(new).splitlines()]
    found = _bounds(lines, title)
    if found is None:
        head = text.rstrip("\n")
        return f"{head}\n\n" + "\n".join(block) + "\n"
    start, end = found
    after = lines[end:]
    return "\n".join(lines[:start] + block + ([""] + after if after else [])) + "\n"
