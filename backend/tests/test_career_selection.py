"""Places per living scenario: the split by shares and the overflow."""

from __future__ import annotations

from lifeos.modules.career.selection import neediest, slots

SHARES = {"village": 20.0, "village-wide": 25.0, "town": 15.0, "town-wide": 15.0,
          "remote": 5.0, "city": 20.0}  # fmt: skip
PLENTY = dict.fromkeys(SHARES, 100)


def test_places_follow_the_shares_and_add_up() -> None:
    got = slots(20, SHARES, PLENTY)
    assert got == {"village": 4, "village-wide": 5, "town": 3, "town-wide": 3, "remote": 1,
                   "city": 4}  # fmt: skip
    assert sum(slots(7, SHARES, PLENTY).values()) == 7


def test_places_a_scenario_cannot_fill_go_to_the_others_by_share() -> None:
    few = PLENTY | {"village": 1, "remote": 0}
    got = slots(20, SHARES, few)
    assert got["village"] == 1 and got["remote"] == 0
    assert sum(got.values()) == 20
    # the city does not take the rest alone: the wide village keeps the biggest part
    assert got["village-wide"] > got["city"] > got["town"] - 1


def test_never_more_than_there_are_candidates() -> None:
    got = slots(20, SHARES, {"village": 2, "city": 3})
    assert got == {"village": 2, "village-wide": 0, "town": 0, "town-wide": 0, "remote": 0,
                   "city": 3}  # fmt: skip
    assert slots(5, SHARES, {}) == dict.fromkeys(SHARES, 0)
    assert slots(0, SHARES, PLENTY) == dict.fromkeys(SHARES, 0)


def test_a_scenario_without_share_only_gets_what_nobody_else_can_use() -> None:
    shares = {"a": 50.0, "b": 50.0, "z": 0.0}
    assert slots(4, shares, {"a": 9, "b": 9, "z": 9}) == {"a": 2, "b": 2, "z": 0}
    assert slots(4, shares, {"a": 1, "b": 1, "z": 9}) == {"a": 1, "b": 1, "z": 2}


def test_the_neediest_scenario_is_furthest_behind() -> None:
    targets = {"village": 4, "city": 4, "town": 3}
    assert neediest(targets, {"village": 3, "city": 1, "town": 0}, SHARES) == "city"
    assert neediest(targets, {"village": 1, "city": 1, "town": 0}, SHARES) == "village"
    assert neediest(targets, {"village": 4, "city": 4, "town": 3}, SHARES) is None
