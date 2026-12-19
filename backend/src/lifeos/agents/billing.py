"""Which way a Claude Code call goes: the owner's Claude subscription or the API credits.

Agents with ``billing: subscription`` run ``claude -p``. The owner's plan comes with monthly
API credits (Max: 100 $) that refresh with every plan payment and expire unused. This module
decides per call where it goes, so that

- the agents never stand still because the subscription hit its limit (**limit**): a call
  the subscription refuses is made again on the API,
- the subscription keeps room for the owner's own sessions (**relief**): above a share of
  any usage window (default 80 %) the agents move to the API,
- the credits are used up by the time they refresh (**pace**): when less was spent than an
  even spread over the period would have spent, calls go to the API until it catches up.

The API is never used without credits left: what was spent since the last refresh is read
from the token ledger (every API call LifeOS makes is booked there with its price), and an
API answer saying the credits are gone stops API use until the next refresh.

Without :func:`configure` (tests, the PC) or with a budget of 0 everything stays on the
subscription, as before.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from lifeos.core import tokens

log = logging.getLogger("lifeos.agents.billing")

SUBSCRIPTION, API = "subscription", "api"
STATE_FILE = "billing.json"
STALE = timedelta(hours=6)  # usage figures older than this say nothing about now
REFRESH_HOUR = 12  # UTC; the credits arrive "shortly after" the plan payment of that day


@dataclass(frozen=True)
class Plan:
    budget_usd: float = 0.0  # monthly API credits; 0 = never use the API
    refresh_day: int = 1  # day of the month the plan is paid and the credits refresh
    relief_at: float = 0.8  # move to the API above this share of a usage window
    reserve_usd: float = 2.0  # pace and relief stop this far before the credits are gone
    slack_usd: float = 2.0  # pace starts when spending is this far behind the even spread


@dataclass(frozen=True)
class Route:
    way: str  # SUBSCRIPTION or API
    reason: str  # why, in a few words (logged and shown with the run)


_config: dict[str, Any] = {"state": None, "plan": Plan()}
_lock = threading.Lock()


def configure(state_dir: Path | None, plan: Plan) -> None:
    _config["state"] = state_dir / STATE_FILE if state_dir else None
    _config["plan"] = plan


def plan() -> Plan:
    return _config["plan"]  # type: ignore[no-any-return]


# -- the period of the credits ---------------------------------------------------------------


def _refresh_in(year: int, month: int, day: int) -> datetime:
    last = (datetime(year + month // 12, month % 12 + 1, 1, tzinfo=UTC) - timedelta(days=1)).day
    return datetime(year, month, min(day, last), REFRESH_HOUR, tzinfo=UTC)


def period(now: datetime, day: int) -> tuple[datetime, datetime]:
    """Start and end of the credit period ``now`` lies in."""
    start = _refresh_in(now.year, now.month, day)
    if start > now:
        year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
        start = _refresh_in(year, month, day)
    year, month = (start.year, start.month + 1) if start.month < 12 else (start.year + 1, 1)
    return start, _refresh_in(year, month, day)


def spent_since(start: datetime, ledger: list[dict[str, Any]] | None = None) -> float:
    """USD the API billed since ``start``, from the token ledger."""
    total = 0.0
    lines = cast(list[dict[str, Any]], tokens.read()) if ledger is None else ledger  # pyright: ignore[reportUnknownMemberType]
    for line in lines:
        if line.get("billing") != API or not line.get("usd"):
            continue
        try:
            at = datetime.fromisoformat(str(line["at"]))
        except (KeyError, ValueError):
            continue
        if at >= start:
            total += float(line["usd"])
    return total


# -- what is known about the subscription and the credits ------------------------------------


def _read() -> dict[str, Any]:
    path: Path | None = _config["state"]
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast(dict[str, Any], data) if isinstance(data, dict) else {}


def _update(**changes: Any) -> None:
    path: Path | None = _config["state"]
    if path is None:
        return
    with _lock:
        data = _read() | changes
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            log.warning("billing state not written: %s", exc)


def note_subscription(
    utilization: dict[str, float], limited: bool, resets_at: int | None, now: datetime | None = None
) -> None:
    """What the last subscription call reported about the usage windows."""
    now = now or datetime.now(UTC)
    blocked = None
    if limited:
        until = datetime.fromtimestamp(resets_at, UTC) if resets_at else now + timedelta(hours=1)
        blocked = until.isoformat(timespec="seconds")
    _update(subscription={
        "at": now.isoformat(timespec="seconds"),
        "utilization": {k: round(float(v), 3) for k, v in utilization.items()},
        "blocked_until": blocked,
    })  # fmt: skip


def note_credits_gone(now: datetime | None = None) -> None:
    """The API said the credits are used up: no more API calls this period."""
    now = now or datetime.now(UTC)
    _, end = period(now, plan().refresh_day)
    _update(credits_gone_until=end.isoformat(timespec="seconds"))
    log.warning("API credits used up; back on the subscription until %s", end)


# -- the decision -----------------------------------------------------------------------------


def decide(plan: Plan, state: dict[str, Any], spent: float, now: datetime, has_key: bool) -> Route:
    """Where the next call goes (pure, for tests): see the module docstring."""
    if plan.budget_usd <= 0 or not has_key:
        return Route(SUBSCRIPTION, "no API credits configured")
    gone = state.get("credits_gone_until")
    if gone and _time(gone) > now:
        return Route(SUBSCRIPTION, "API credits used up")
    left = plan.budget_usd - spent
    if left <= 0:
        return Route(SUBSCRIPTION, f"API credits used up ({spent:.2f} $ spent)")
    sub = cast(dict[str, Any], state.get("subscription") or {})
    blocked = sub.get("blocked_until")
    if blocked and _time(blocked) > now:
        return Route(API, f"subscription at its limit until {blocked}")
    fresh = sub.get("at") and now - _time(sub["at"]) < STALE
    if left > plan.reserve_usd:
        windows = cast(dict[str, float], sub.get("utilization") or {})
        peak = max(windows.values(), default=0.0) if fresh else 0.0
        if peak >= plan.relief_at:
            return Route(API, f"subscription at {peak:.0%}")
        start, end = period(now, plan.refresh_day)
        even = plan.budget_usd * (now - start) / (end - start)
        if spent + plan.slack_usd < even:
            return Route(API, f"credits ahead of pace ({spent:.2f} of {even:.2f} $)")
    return Route(SUBSCRIPTION, "subscription has room")


def choose(has_key: bool, now: datetime | None = None) -> Route:
    """Where the next call goes; ``has_key``: an API key is there to bill the credits."""
    now = now or datetime.now(UTC)
    current = plan()
    if current.budget_usd <= 0 or not has_key:
        return Route(SUBSCRIPTION, "no API credits configured")
    start, _ = period(now, current.refresh_day)
    return decide(current, _read(), spent_since(start), now, True)


def can_fall_back(has_key: bool, now: datetime | None = None) -> bool:
    """May a call the subscription refused go to the API (credits left, not used up)?"""
    now = now or datetime.now(UTC)
    current = plan()
    if current.budget_usd <= 0 or not has_key:
        return False
    gone = _read().get("credits_gone_until")
    if gone and _time(gone) > now:
        return False
    start, _ = period(now, current.refresh_day)
    return spent_since(start) < current.budget_usd


def status(now: datetime | None = None) -> dict[str, Any]:
    """The picture for the control room: period, spent, left, last route reasons."""
    now = now or datetime.now(UTC)
    current = plan()
    start, end = period(now, current.refresh_day)
    spent = spent_since(start)
    return {
        "budget_usd": current.budget_usd,
        "period": [start.isoformat(), end.isoformat()],
        "spent_usd": round(spent, 2),
        "left_usd": round(max(current.budget_usd - spent, 0.0), 2),
        "route": choose(bool(os.environ.get("ANTHROPIC_API_KEY")), now).__dict__,
        "state": _read(),
    }


def _time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
