"""Which postings go on the board: a place for every region, the rest for the best."""

from __future__ import annotations

from dataclasses import dataclass

from lifeos.modules.career.selection import best_first, choose


@dataclass(frozen=True)
class C:
    name: str
    region: str
    score: float
    maybe: bool = False
    seen: str = "2026-12-01"


POOL = [
    C("t1", "town", 95), C("t2", "town", 92), C("t3", "town", 90), C("t4", "town", 88),
    C("v1", "village", 70), C("v2", "village", 60), C("c1", "city", 55), C("m1", "city", 99, True),
]  # fmt: skip


def names(chosen: list[C]) -> list[str]:
    return [c.name for c in chosen]


def test_every_region_gets_a_place_and_the_best_take_the_rest() -> None:
    assert names(choose(POOL, 6, [])) == ["t1", "v1", "c1", "t2", "t3", "t4"]


def test_a_region_already_on_the_board_gets_no_second_fixed_place() -> None:
    assert names(choose(POOL, 2, ["town"])) == ["v1", "c1"]
    assert names(choose(POOL, 2, ["town", "village", "city"])) == ["t1", "t2"]


def test_a_region_without_a_fitting_posting_hands_its_place_on() -> None:
    pool = [c for c in POOL if c.region != "village" and c.name != "c1"]
    # the city only has a "maybe": it does not get the fixed place of the region
    assert names(choose(pool, 4, [])) == ["t1", "t2", "t3", "t4"]


def test_a_maybe_only_fills_what_is_left() -> None:
    assert names(choose(POOL, 9, []))[-1] == "m1"
    assert "m1" not in names(choose(POOL, 7, []))


def test_the_newer_posting_wins_at_the_same_score() -> None:
    old, new = C("old", "town", 80, seen="2026-10-01"), C("new", "town", 80, seen="2026-12-20")
    assert names(best_first([old, new])) == ["new", "old"]
    assert choose(POOL, 0, []) == [] and choose([], 3, []) == []


def test_the_line_starts_with_the_best_of_every_leading_region() -> None:
    from dataclasses import dataclass

    from lifeos.modules.career.selection import line_up

    @dataclass(frozen=True)
    class P:
        region: str
        score: float
        maybe: bool = False
        seen: str = ""

    far = [P("c", 90), P("c", 89), P("c", 88)]
    a, a2, b = P("a", 70), P("a", 65), P("b", 72)
    assert line_up([*far, a, a2, b], ["a", "b"]) == [b, a, *far, a2]
    assert line_up([*far, a, a2], ["a", "b"]) == [a, a2, *far]  # b hands its place to a
    unsure = P("b", 95, maybe=True)
    assert line_up([unsure, *far, a], ["a", "b"]) == [a, *far, unsure]
    assert line_up([a, *far], []) == [*far, a]
