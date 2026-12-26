"""The job search in control room v2: one state per day for its contracts J1 to J6 and J9.

The chain is job boards → prefilter → prescreen → selection → assessment → suggestions →
daily picks; the contracts between them are about days (``subject: day``), because the search
runs every day whether an application is under way or not. After every round of the collector and
of the job matcher the worker calls :meth:`JobsRoom.check`: it works out from the pool and from
the matcher's counters of the day what each criterion of each contract finds, and the room
stores a new version when something changed.

The logic of a criterion is here, its thresholds (``params``), texts and fixes are in the
contract files of the vault. A criterion the vault no longer lists is not checked. J7 (an
application started from a posting) is about applications and is written by
:class:`lifeos.modules.room.applications.ApplicationRoom`.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

from lifeos.modules.career.dailypicks import read_state
from lifeos.modules.career.matcher import Group, Matcher, Plan, scenario_of
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.checks import Criterion, criteria_of
from lifeos.modules.room.contracts import State
from lifeos.modules.room.definitions import ContractDef
from lifeos.modules.room.service import DAY, Room

log = logging.getLogger("lifeos.room")

COLLECTED, PREFILTERED, SCREENED, SELECTED, ASSESSED, SUGGESTED, PICKED = (
    "J1", "J2", "J3", "J4", "J5", "J6", "J9",
)  # fmt: skip
WEEK = 7
# what a check found: the fields to show, what failed (criterion id -> text) and a short note
Found = tuple[dict[str, Any], dict[str, str], str]


@dataclass
class Day:
    """What every check of one round reads."""

    now: datetime
    today: date
    plan: Plan
    status: dict[str, Any]
    labels: dict[str, str]
    groups: dict[str, Group] = field(default_factory=dict[str, Group])

    def label(self, key: str) -> str:
        return self.labels.get(key, key)


def _criterion(kind: ContractDef, check: str) -> Criterion | None:
    return next((c for c in criteria_of(kind) if c.check == check), None)


def _counts(status: dict[str, Any], key: str) -> dict[str, int]:
    found: Any = status.get(key) or {}
    if not isinstance(found, dict):
        return {}
    return {str(k): int(v) for k, v in cast("dict[str, Any]", found).items()}


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


class JobsRoom:
    def __init__(self, room: Room, store: JobStore, matcher: Matcher) -> None:
        self.room, self.store, self.matcher = room, store, matcher
        self.checks: dict[str, Callable[[ContractDef, Day], Found | None]] = {
            COLLECTED: self._collected,
            PREFILTERED: self._prefiltered,
            SCREENED: self._screened,
            SELECTED: self._selected,
            ASSESSED: self._assessed,
            SUGGESTED: self._suggested,
            PICKED: self._picked,
        }

    def _day(self) -> Day:
        now = self.matcher.clock()
        plan = self.matcher.plan() or Plan()
        scenarios = self.matcher.fit.scenarios()
        return Day(now=now, today=now.astimezone(self.matcher.tz).date(), plan=plan,
                   status=self.matcher.status(),
                   labels={s.key: s.label for s in scenarios})  # fmt: skip

    def check(self, only: tuple[str, ...] = ()) -> list[State]:
        """Check the contracts of today (``only`` these, when given). A check that breaks
        leaves its contract red with the error; the others go on."""
        day = self._day()
        out: list[State] = []
        for contract, run in self.checks.items():
            if only and contract not in only:
                continue
            kind = self.room.definitions.contract(contract)
            if kind is None or kind.subject != DAY:
                continue
            try:
                found = run(kind, day)
            except Exception as exc:
                log.exception("control room: checking %s failed", contract)
                state = self.room.put_day(contract, day.today, fields={}, facts={},
                                          error=f"{type(exc).__name__}: {exc}")  # fmt: skip
            else:
                if found is None:  # nothing to check yet today
                    continue
                fields, facts, note = found
                state = self.room.put_day(contract, day.today, fields=fields, facts=facts,
                                          note=note)  # fmt: skip
            if state is not None:
                out.append(state)
        return out

    def _groups(self, day: Day) -> dict[str, Group]:
        if not day.groups:
            day.groups = self.matcher.groups(day.plan)
        return day.groups

    def _by_label(self, day: Day, counts: dict[str, int]) -> dict[str, int]:
        return {day.label(k): counts.get(k, 0) for k in day.labels}

    # -- J1 -------------------------------------------------------------------------------------

    def _collected(self, kind: ContractDef, day: Day) -> Found:
        fresh = _criterion(kind, "source_fresh")
        hours = int(fresh.params.get("hours", 24)) if fresh else 24
        new = self.store.new_since(_iso(day.now - timedelta(hours=hours)))
        facts: dict[str, str] = {}
        silent = [s for s, n in new.items() if n == 0]
        if fresh is not None and silent:
            facts[fresh.id] = "; ".join(f"{s}: nothing new in {hours} h" for s in silent)
        note = " · ".join(f"{s} {n}" for s, n in new.items()) + f" new in {hours} h"
        return {"new": new}, facts, note

    # -- J2 -------------------------------------------------------------------------------------

    def _prefiltered(self, kind: ContractDef, day: Day) -> Found:
        backlog = _criterion(kind, "prefilter_backlog")
        pending = _criterion(kind, "pending_share")
        hours = int(backlog.params.get("hours", 6)) if backlog else 6
        stats = self.store.prefilter_stats(_iso(day.now - timedelta(hours=hours)))
        scored, waiting, late = stats.get("scored", 0), stats.get("pending", 0), stats.get(
            "backlog", 0
        )  # fmt: skip
        share = round(100 * waiting / scored) if scored else 0
        facts: dict[str, str] = {}
        if backlog is not None and late > int(backlog.params.get("max", 50)):
            facts[backlog.id] = (f"{late} postings fetched more than {hours} h ago are not "
                                 "scored yet")  # fmt: skip
        if pending is not None and share > int(pending.params.get("max", 25)):
            facts[pending.id] = f"{share} % of the scored postings wait for driving minutes"
        note = f"{scored} scored · {share} % wait for driving minutes"
        return {"scored": scored, "pending": waiting, "backlog": late}, facts, note

    # -- J3 -------------------------------------------------------------------------------------

    def _screened(self, kind: ContractDef, day: Day) -> Found | None:
        if not day.status.get("ranToday"):
            return None
        read = _counts(day.status, "screenedByScenario")
        crit = _criterion(kind, "reading_backlog")
        hours = int(crit.params.get("hours", 24)) if crit else 24
        before = _iso(day.now - timedelta(hours=hours))
        unread = {k: len(g.unread) for k, g in self._groups(day).items()}
        # a change of the profiles or wishes has everything read again: only what was never
        # read at all is late
        late = sum(1 for g in self._groups(day).values() for c in g.unread
                   if c.screen is None and c.first_seen < before)  # fmt: skip
        facts: dict[str, str] = {}
        if crit is not None and late > int(crit.params.get("max", 100)):
            facts[crit.id] = f"{late} postings listed more than {hours} h ago were never read"
        note = f"read {sum(read.values())} today · {sum(unread.values())} wait"
        fields = {"screened": self._by_label(day, read), "waiting": self._by_label(day, unread)}
        return fields, facts, note

    # -- J4 -------------------------------------------------------------------------------------

    def _selected(self, kind: ContractDef, day: Day) -> Found | None:
        if not day.status.get("ranToday"):
            return None
        groups = self._groups(day)
        passed = {k: len(g.ranked) for k, g in groups.items()}
        out = {k: len(g.rejected) for k, g in groups.items()}
        note = f"{sum(passed.values())} wait for the assessment · {sum(out.values())} sorted out"
        fields = {"passed": self._by_label(day, passed), "sorted_out": self._by_label(day, out)}
        return fields, {}, note

    # -- J5 -------------------------------------------------------------------------------------

    def _assessed(self, kind: ContractDef, day: Day) -> Found | None:
        if not day.status.get("ranToday"):
            return None
        assessed = int(day.status.get("autoToday") or 0)
        failed = int(day.status.get("failedToday") or 0)
        waiting = sum(len(g.ranked) for g in self._groups(day).values())
        facts: dict[str, str] = {}
        errors = _criterion(kind, "assess_errors")
        if errors is not None and failed > int(errors.params.get("max", 3)):
            facts[errors.id] = f"{failed} assessments failed today"
        started = _criterion(kind, "assess_started")
        hour = int(started.params.get("hour", 12)) if started else 12
        local = day.now.astimezone(self.matcher.tz)
        if started is not None and local.hour >= hour and assessed == 0 and waiting:
            facts[started.id] = f"nothing assessed by {hour}:00 though {waiting} candidates wait"
        note = f"assessed {assessed} today · {waiting} wait" + (
            f" · {failed} failed" if failed else ""
        )  # fmt: skip
        return {"assessed": assessed, "failed": failed, "waiting": waiting}, facts, note

    # -- J6 -------------------------------------------------------------------------------------

    def _suggested(self, kind: ContractDef, day: Day) -> Found | None:
        if not day.status.get("ranToday"):
            return None
        today = day.today.isoformat()
        since = (day.today - timedelta(days=WEEK - 1)).isoformat()
        week = [s for s in self.store.suggestions(since) if s["kind"] != "migrated"]
        on_day = sum(1 for s in week if s["day"] == today)
        pool = [r for r in self.store.suggestable(day.plan.maybe_fit)
                if scenario_of(r["places"]) in day.labels]  # fmt: skip
        got = Counter(str(s["scenario"]) for s in week)
        by_source = Counter(str(s["source"]) for s in week)
        facts: dict[str, str] = {}
        filled = _criterion(kind, "suggestions_filled")
        if filled is not None and pool:
            facts[filled.id] = f"{len(pool)} good postings are not on the Jobs page"
        fields = {"today": on_day, "scenarios": self._by_label(day, dict(got)),
                  "sources": dict(by_source)}  # fmt: skip
        return fields, facts, f"today {on_day} · seven days {len(week)}"

    # -- J9 -------------------------------------------------------------------------------------

    def _picked(self, kind: ContractDef, day: Day) -> Found | None:
        """The daily picks of last night. Nothing to check before their first night."""
        days: dict[str, Any] = read_state(self.matcher.vault).get("days") or {}
        if not days:
            return None
        night: dict[str, Any] = days.get(day.today.isoformat()) or {}
        hour = day.now.astimezone(self.matcher.tz).hour
        facts: dict[str, str] = {}
        why = str(night.get("error") or "the job did not run")
        moved_, made = _criterion(kind, "new_moved"), _criterion(kind, "picks_made")
        if (moved_ is not None and night.get("moved") is None
                and hour >= int(moved_.params.get("hour", 6))):  # fmt: skip
            facts[moved_.id] = f"what waited in New was not moved: {why}"
        if (made is not None and not night.get("done")
                and hour >= int(made.params.get("hour", 6))):  # fmt: skip
            facts[made.id] = f"the picks of the night are not finished: {why}"
        if not night.get("done") and not facts:
            return None  # the night is not over yet
        picks: list[dict[str, Any]] = night.get("picks") or []
        moved: list[int] = night.get("moved") or []
        fields = {
            "moved": [f"#{n}" for n in moved],
            "picks": [f"#{p['ticket']} {p['title']} at {p['company']} (fit {p['fit']})"
                      for p in picks],
        }  # fmt: skip
        note = f"{len(moved)} moved to Active · {len(picks)} picked"
        return fields, facts, " · ".join(x for x in (note, str(night.get("note") or "")) if x)
