"""Places per living scenario: how many postings of each scenario go on to the next stage.

The owner gives every scenario a ``share`` in percent (``scenarios:`` in
``Career/Applications/Master/personal.yaml``). Every stage that picks postings – the prescreen,
the assessment and the suggestions – splits its places for the day by these shares, and the
postings of a scenario only compete with each other: a posting in the country never has to beat
one from Vienna to get a place.

When a scenario has fewer candidates than places, the rest goes to the other scenarios in the
proportion of their shares. A scenario with share 0 only gets what nobody else can use.
"""

from __future__ import annotations

from collections.abc import Mapping


def slots(total: int, shares: Mapping[str, float], available: Mapping[str, int]) -> dict[str, int]:
    """Split ``total`` places over the scenarios of ``shares``.

    ``available``: how many candidates each scenario has (a scenario never gets more). Places
    are handed out by largest remainder, ties by the order of ``shares``, so the result is
    deterministic and adds up to ``min(total, all candidates)``.
    """
    keys = list(shares)
    out = {k: 0 for k in keys}
    left = max(total, 0)
    cap = {k: max(int(available.get(k, 0)), 0) for k in keys}
    # two passes: first the scenarios with a share, then whatever nobody else could take
    for weighted in (True, False):
        while left > 0:
            open_ = [k for k in keys if out[k] < cap[k] and (not weighted or shares[k] > 0)]
            if not open_:
                break
            weight = {k: (shares[k] if weighted else 1.0) for k in open_}
            whole = sum(weight.values())
            exact = {k: left * weight[k] / whole for k in open_}
            given = 0
            for k in open_:
                n = min(int(exact[k]), cap[k] - out[k])
                out[k] += n
                given += n
            rest = left - given
            # the remainders: one place each, biggest remainder first
            order = sorted(open_, key=lambda k: (-(exact[k] - int(exact[k])), keys.index(k)))
            for k in order:
                if rest <= 0:
                    break
                if out[k] < cap[k]:
                    out[k] += 1
                    rest -= 1
            if rest == left:  # nothing could be placed any more
                break
            left = rest
    return out


def neediest(targets: Mapping[str, int], used: Mapping[str, int],
             shares: Mapping[str, float]) -> str | None:  # fmt: skip
    """The scenario furthest behind its places for the day (None when all are full): the one
    with the most places left, then the bigger share, then the order of ``targets``."""
    keys = list(targets)
    behind = [k for k in keys if targets[k] - used.get(k, 0) > 0]
    if not behind:
        return None
    return min(behind, key=lambda k: (-(targets[k] - used.get(k, 0)), -shares.get(k, 0.0),
                                      keys.index(k)))  # fmt: skip
