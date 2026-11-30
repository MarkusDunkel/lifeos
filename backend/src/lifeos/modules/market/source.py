"""What a market source (a job board feeding the market pool) provides.

Sources come from extensions (:mod:`lifeos.core.extensions`); LifeOS itself stays
source-neutral. A source lists the ids it currently has and fetches single postings; the
pacing between requests is up to the market importer (``min_delay``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from lifeos.modules.jobsearch.model import Posting

# Facts a source may report beyond the posting (all optional, used by the analysis):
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
class MarketItem:
    posting: Posting
    facts: dict[str, Any] = field(default_factory=dict)


class SourceGone(Exception):
    """The posting is no longer online."""


class SourceBlocked(Exception):
    """The board refuses us (robots.txt, 403, 429): stop this source for the round."""


class MarketSource(Protocol):
    name: str  # the posting source, e.g. "someboard" (``Posting.source``)
    label: str  # shown in the UI, e.g. "someboard.example"
    min_delay: float  # seconds between two requests

    def listing(self) -> dict[str, str | None]:
        """All posting ids the board has now, with their last modification (or None)."""
        ...

    def fetch(self, posting_id: str) -> MarketItem:
        """One posting; raises :class:`SourceGone` or :class:`SourceBlocked`."""
        ...
