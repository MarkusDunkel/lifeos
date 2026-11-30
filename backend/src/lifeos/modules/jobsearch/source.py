"""What a job source (a job board) provides, and which sources there are.

Every source feeds the same pool (:mod:`lifeos.modules.jobsearch.store`) and then runs
through the same stages; a source only differs in how its postings are collected and in
the preparation steps its postings need before the prefilter can judge them:

- ``collect``: ``"server"`` – the worker lists and fetches the postings itself
  (:meth:`JobSource.listing`, :meth:`JobSource.fetch`); ``"pc"`` – an importer on the
  owner's PC pushes them (boards that block data-centre addresses),
- ``steps``: preparation steps by name (:data:`STEPS`), e.g. a board without skill lists
  and coordinates needs ``skills_from_text`` and ``geocode``.

Sources are never compared with each other: the label of the source stays on a posting to
the very end, postings are ranked within their source only, and each source has its own
quota for the AI stages (``agents/job-matcher.md``).

Server sources come from extensions (:mod:`lifeos.core.extensions`); LifeOS itself stays
source-neutral.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from lifeos.modules.jobsearch.model import Posting

# Preparation steps a source may ask for:
#   geocode           coordinates for locations that come as place names only
#   skills_from_text  the skill list from the text, with the vocabulary of the pool
STEPS = ("geocode", "skills_from_text")

# Facts a source may report beyond the posting (all optional):
#   job_level: str        e.g. "Berufserfahrung", "Lehre", "Führungsposition"
#   home_office: bool     home office possible
#   agency: bool          posted by a recruiting agency
#   company_size: str     e.g. "51 - 100"
#   salary_text: str      the salary as the board shows it
#   job_fields: list[str] the board's job field ids or names
#   product: str          the board's posting product (how much the company paid)
FACT_KEYS = (
    "job_level",
    "home_office",
    "agency",
    "company_size",
    "salary_text",
    "job_fields",
    "product",
)


@dataclass
class SourceItem:
    posting: Posting
    facts: dict[str, Any] = field(default_factory=dict)


class SourceGone(Exception):
    """The posting is no longer online."""


class SourceBlocked(Exception):
    """The board refuses us (robots.txt, 403, 429): stop this source for the round."""


class JobSource(Protocol):
    name: str  # the posting source, e.g. "someboard" (``Posting.source``)
    label: str  # shown in the UI, e.g. "someboard.example"
    collect: str  # "server" | "pc"
    steps: tuple[str, ...]  # preparation steps, see STEPS
    min_delay: float  # seconds between two requests (server sources)

    def listing(self) -> dict[str, str | None]:
        """All posting ids the board has now, with their last modification (or None)."""
        ...

    def fetch(self, posting_id: str) -> SourceItem:
        """One posting; raises :class:`SourceGone` or :class:`SourceBlocked`."""
        ...


@dataclass(frozen=True)
class PushedSource:
    """A source whose postings an importer pushes (``/api/jobsearch/import``)."""

    name: str
    label: str
    steps: tuple[str, ...] = ()
    collect: str = "pc"
    min_delay: float = 0.0


BUILTIN: tuple[PushedSource, ...] = (PushedSource("devjobs", "devjobs.at"),)


def job_sources(settings: Any | None = None) -> list[Any]:
    """The built-in sources and those of the extensions."""
    out: list[Any] = list(BUILTIN)
    if settings is not None:
        from lifeos.core.extensions import extension_sources

        names = {s.name for s in out}
        out += [s for s in extension_sources(settings) if s.name not in names]
    return out


def steps_of(source: Any) -> tuple[str, ...]:
    return tuple(s for s in getattr(source, "steps", ()) if s in STEPS)


def label_of(sources: list[Any], name: str) -> str:
    return next((s.label for s in sources if s.name == name), name)
