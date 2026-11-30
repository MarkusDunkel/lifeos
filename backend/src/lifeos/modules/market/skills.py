"""Skills from free text, for boards that publish no skill list.

The vocabulary is what the job search already knows: the skills that boards with skill
lists (devjobs.at) name at least ``MIN_COUNT`` times, plus the skills of the job
profiles. Without it, postings of such boards would score lower in the prefilter, which
counts a skill in the posting's list fully but one in the description only in part.

Terms of up to three characters ("SQL", "Go", "R") match case-sensitively, so the German
"go" or a stray "r" are not taken for skills; longer terms match in any case.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

MIN_COUNT = 3
SHORT = 3


def _alternation(terms: list[str], flags: int) -> re.Pattern[str] | None:
    if not terms:
        return None
    body = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(r"(?<![\w])(?:" + body + r")(?![\w])", flags)


class SkillVocabulary:
    def __init__(self, names: Iterable[str]) -> None:
        canon: dict[str, str] = {}
        for raw in names:
            name = raw.strip().strip("`* ")
            if len(name) >= 2:
                canon.setdefault(name.casefold(), name)
        self.canon = canon
        self._long = _alternation([n for n in canon.values() if len(n) > SHORT], re.I)
        self._short = _alternation([n for n in canon.values() if len(n) <= SHORT], 0)
        raw = "\n".join(sorted(canon))
        self.signature = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

    def __len__(self) -> int:
        return len(self.canon)

    def extract(self, text: str) -> list[str]:
        """Vocabulary terms in ``text``, in order of their first appearance."""
        found: dict[str, int] = {}
        for pattern in (self._long, self._short):
            if pattern is None:
                continue
            for m in pattern.finditer(text):
                key = m.group(0).casefold()
                if key in self.canon and key not in found:
                    found[key] = m.start()
        return [self.canon[k] for k in sorted(found, key=found.get)]


def vocabulary_from(
    index: dict[str, dict[str, Any]],
    profile_terms: Iterable[str],
    exclude_sources: Iterable[str] = (),
    min_count: int = MIN_COUNT,
) -> SkillVocabulary:
    """Skills of the job search index (except postings of ``exclude_sources``, whose skills
    were extracted by this very vocabulary) named at least ``min_count`` times, plus the
    terms of the job profiles."""
    excluded = tuple(f"{s}:" for s in exclude_sources)
    counts: Counter[str] = Counter()
    spelling: dict[str, Counter[str]] = {}
    for key, entry in index.items():
        if excluded and key.startswith(excluded):
            continue
        for skill in {s.strip() for s in entry.get("skills") or [] if s and s.strip()}:
            counts[skill.casefold()] += 1
            spelling.setdefault(skill.casefold(), Counter())[skill] += 1
    names = [spelling[k].most_common(1)[0][0] for k, n in counts.items() if n >= min_count]
    return SkillVocabulary([*list(profile_terms), *names])
