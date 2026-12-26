"""Which postings go on the board: a place for every region, the rest for the best.

Every living scenario belongs to a region (``region:`` in ``Applications/Master/personal.yaml``)
and has ``points`` that are added to the fit of the assessment. The free places of the board are
given out in this order:

1. every region without a posting on the board gets its best "apply",
2. the places left go to the best "apply" of all regions,
3. when there are no more of them, to the best "maybe".

Within the same score the newer posting comes first. How long a posting has been waiting counts
for nothing.

On the board they lie in the order in which they are written (:func:`line_up`).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from typing import Protocol


class Ranked(Protocol):
    @property
    def region(self) -> str: ...
    @property
    def score(self) -> float: ...
    @property
    def maybe(self) -> bool: ...
    @property
    def seen(self) -> str: ...


def best_first[R: Ranked](candidates: Iterable[R]) -> list[R]:
    """Every "apply" before every "maybe", then by score, then the newest."""
    newest = sorted(candidates, key=lambda c: c.seen, reverse=True)
    return sorted(newest, key=lambda c: (c.maybe, -c.score))


def line_up[R: Ranked](candidates: Iterable[R], lead: Sequence[str]) -> list[R]:
    """The order on the board: the best "apply" of every region in ``lead``, then the rest,
    best first. A leading region without one hands its place to the other leading regions."""
    ranked = best_first(candidates)
    in_lead = [c for c in ranked if not c.maybe and c.region in lead]
    first: list[R] = []
    for region in dict.fromkeys(lead):
        first += [c for c in in_lead if c.region == region][:1]
    taken = {id(c) for c in first}
    first += [c for c in in_lead if id(c) not in taken][: len(set(lead)) - len(first)]
    taken = {id(c) for c in first}
    return best_first(first) + [c for c in ranked if id(c) not in taken]


def choose[R: Ranked](candidates: Iterable[R], places: int, there: Collection[str]) -> list[R]:
    """The candidates for ``places`` free places; ``there``: regions already on the board."""
    ranked = best_first(candidates)
    chosen: list[R] = []
    covered = set(there)
    for c in ranked:
        if len(chosen) < places and not c.maybe and c.region not in covered:
            covered.add(c.region)
            chosen.append(c)
    taken = {id(c) for c in chosen}
    rest = [c for c in ranked if id(c) not in taken]
    return chosen + rest[: max(places - len(chosen), 0)]
