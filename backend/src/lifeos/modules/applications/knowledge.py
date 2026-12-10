"""The knowledge about writing applications, kept in the vault next to the applications.

One folder (``Knowledge/`` below the applications) holds what every run reads: who the
applicant is, what a good cover letter and a good CV are, the lessons learned from the owner's
reviews, passages he approved, and the quality bar. The writer adds to it after a review round
(:func:`add_lessons`: a short list of new lessons); the learning agent reworks it after an
application was sent (:mod:`lifeos.modules.applications.learning`).
"""

from __future__ import annotations

from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.profile import LESSONS_FILE

# the section of the lessons file new lessons wait in until the learning agent sorts them in
NEW_LESSONS = "## Neu, noch nicht eingeordnet"
EMPTY = "(leer)"


def add_lessons(vault: Vault, lessons: list[tuple[str, str]]) -> list[str]:
    """Append ``lessons`` (text, origin) to the waiting section of the lessons file. A lesson
    that is there word for word is not added again. Returns the path when it changed."""
    wanted = [(" ".join(text.split()), origin) for text, origin in lessons if text.strip()]
    if not wanted:
        return []
    path = vault.resolve(LESSONS_FILE)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = "# Lessons\n"
    new = [f"- {lesson} (Herkunft: {origin})" for lesson, origin in wanted if lesson not in text]
    if not new:
        return []
    if NEW_LESSONS not in text:
        text = text.rstrip() + f"\n\n{NEW_LESSONS}\n"
    head, _, rest = text.partition(NEW_LESSONS)
    section, mark, after = rest.partition("\n## ")
    kept = [line for line in section.strip().splitlines() if line.strip() != EMPTY]
    section = "\n\n" + "\n".join([*kept, *new]).strip() + "\n"
    write_atomic(path, head + NEW_LESSONS + section + (f"\n## {after}" if mark else ""))
    return [LESSONS_FILE]
