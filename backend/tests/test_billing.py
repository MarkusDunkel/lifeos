"""Where a Claude Code call goes: the owner's subscription or the plan's API credits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from lifeos.agents.billing import API, SUBSCRIPTION, Plan, decide, period, spent_since

PLAN = Plan(budget_usd=100.0, refresh_day=26)
NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)  # half way through the period 26 Nov - 26 Dec


def sub(util: float, at: datetime = NOW, blocked: datetime | None = None) -> dict:
    return {"subscription": {
        "at": at.isoformat(), "utilization": {"five_hour": util, "seven_day": 0.1},
        "blocked_until": blocked.isoformat() if blocked else None,
    }}  # fmt: skip


def test_period_runs_from_refresh_to_refresh():
    assert period(NOW, 26) == (datetime(2026, 11, 26, 12, tzinfo=UTC),
                               datetime(2026, 12, 26, 12, tzinfo=UTC))  # fmt: skip
    # over the turn of the year, and a refresh day the month does not have
    start, end = period(datetime(2027, 1, 3, tzinfo=UTC), 31)
    assert start == datetime(2026, 12, 31, 12, tzinfo=UTC)
    assert end == datetime(2027, 1, 31, 12, tzinfo=UTC)
    assert period(datetime(2027, 2, 28, 13, tzinfo=UTC), 31)[0].day == 28


def test_without_credits_or_key_everything_stays_on_the_subscription():
    blocked = sub(1.0, blocked=NOW + timedelta(hours=2))
    assert decide(Plan(), blocked, 0.0, NOW, True).way == SUBSCRIPTION
    assert decide(PLAN, blocked, 0.0, NOW, False).way == SUBSCRIPTION


def test_a_subscription_at_its_limit_sends_calls_to_the_api():
    route = decide(PLAN, sub(1.0, blocked=NOW + timedelta(hours=2)), 60.0, NOW, True)
    assert route.way == API and "limit" in route.reason
    # once the window has reset the subscription is tried again
    later = NOW + timedelta(hours=3)
    assert decide(PLAN, sub(0.1, blocked=NOW + timedelta(hours=2)), 60.0, later, True).way == (
        SUBSCRIPTION
    )


def test_a_busy_subscription_is_relieved():
    assert decide(PLAN, sub(0.85), 60.0, NOW, True).way == API
    assert decide(PLAN, sub(0.5), 60.0, NOW, True).way == SUBSCRIPTION
    # old figures say nothing about now
    assert decide(PLAN, sub(0.85, at=NOW - timedelta(hours=7)), 60.0, NOW, True).way == (
        SUBSCRIPTION
    )


def test_credits_behind_the_even_spread_are_used():
    # half the period gone: 50 $ would have been spent
    route = decide(PLAN, sub(0.1), 20.0, NOW, True)
    assert route.way == API and "pace" in route.reason
    assert decide(PLAN, sub(0.1), 49.0, NOW, True).way == SUBSCRIPTION  # within the slack
    # the last hours: everything left goes to the API
    end = datetime(2026, 12, 26, 10, tzinfo=UTC)
    assert decide(PLAN, sub(0.1, at=end), 95.0, end, True).way == API


def test_spent_credits_end_api_use():
    assert decide(PLAN, sub(1.0, blocked=NOW + timedelta(hours=2)), 100.0, NOW, True).way == (
        SUBSCRIPTION
    )
    gone = sub(0.95) | {"credits_gone_until": (NOW + timedelta(days=3)).isoformat()}
    assert decide(PLAN, gone, 10.0, NOW, True).way == SUBSCRIPTION
    # relief and pace keep a reserve; only a blocked subscription may use it up
    assert decide(PLAN, sub(0.95), 99.0, NOW, True).way == SUBSCRIPTION
    assert decide(PLAN, sub(1.0, blocked=NOW + timedelta(hours=1)), 99.0, NOW, True).way == API


def test_spent_since_counts_billed_api_calls_of_the_period():
    start = datetime(2026, 11, 26, 12, tzinfo=UTC)
    ledger = [
        {"at": "2026-11-26T11:00:00+00:00", "billing": "api", "usd": 5.0},  # before
        {"at": "2026-11-27T10:00:00+00:00", "billing": "api", "usd": 1.5},
        {"at": "2026-12-01T10:00:00+00:00", "billing": "subscription", "tokens": 10},
        {"at": "2026-12-02T10:00:00+00:00", "billing": "api", "usd": 2.0},
        {"at": "broken", "billing": "api", "usd": 9.0},
    ]
    assert spent_since(start, ledger) == 3.5
