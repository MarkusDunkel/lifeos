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
from lifeos.modules.career.selection import slots
from lifeos.modules.jobsearch.store import COUNTED, JobStore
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
    shares: dict[str, float]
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
                   status=self.matcher.status(), shares=self.matcher.shares(),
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
        return {day.label(k): counts.get(k, 0) for k in day.shares}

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
        if day.plan.screen <= 0:
            return {}, {}, "the prescreen is switched off: the prefilter's fit decides"
        screened = _counts(day.status, "screenedByScenario")
        groups = self._groups(day)
        waiting = {k: len(g.unscreened) for k, g in groups.items()}
        crit = _criterion(kind, "screened_scenarios")
        facts: dict[str, str] = {}
        # the prescreen works through the scenarios over several rounds: a scenario left out
        # is a fault once the day's places are used, or when the day is well under way
        hour = int(crit.params.get("hour", 12)) if crit else 12
        used_up = sum(screened.values()) >= day.plan.screen
        late = day.now.astimezone(self.matcher.tz).hour >= hour
        missed = [day.label(k) for k, share in day.shares.items()
                  if share > 0 and waiting.get(k, 0) and not screened.get(k)]  # fmt: skip
        if crit is not None and missed and (used_up or late):
            facts[crit.id] = "nothing screened today though postings wait: " + ", ".join(missed)
        note = f"screened {sum(screened.values())} of {day.plan.screen}"
        fields = {"screened": self._by_label(day, screened),
                  "waiting": self._by_label(day, waiting)}  # fmt: skip
        return fields, facts, note

    # -- J4 -------------------------------------------------------------------------------------

    def _selected(self, kind: ContractDef, day: Day) -> Found | None:
        if not day.status.get("ranToday"):
            return None
        used = _counts(day.status, "autoByScenario")
        samples = _counts(day.status, "samplesByScenario")
        groups = self._groups(day)
        regular = day.plan.assessments - day.plan.sample_slots()
        done = {k: used.get(k, 0) - samples.get(k, 0) for k in day.shares}
        available = {k: done[k] + len(groups[k].ranked if k in groups else []) for k in done}
        places = slots(regular, day.shares, available)
        crit = _criterion(kind, "places_used")
        facts: dict[str, str] = {}
        if crit is not None and sum(done.values()) >= regular:
            left_out = [day.label(k) for k, share in day.shares.items()
                        if share > 0 and places.get(k, 0) > 0 and done.get(k, 0) == 0]  # fmt: skip
            if left_out:
                facts[crit.id] = "no assessment today though candidates wait: " + ", ".join(
                    left_out
                )
        note = " · ".join(f"{day.label(k)} {done.get(k, 0)}/{places.get(k, 0)}"
                          for k in day.shares if places.get(k, 0) or done.get(k, 0))  # fmt: skip
        fields = {"assessed": self._by_label(day, done), "places": self._by_label(day, places)}
        return fields, facts, note or "no places today"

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
        note = f"assessed {assessed} of {day.plan.assessments}" + (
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
        on_day = sum(1 for s in week if s["day"] == today and s["kind"] in COUNTED)
        pool = [r for r in self.store.suggestable() if scenario_of(r["places"]) in day.shares]
        waiting = Counter(scenario_of(r["places"]) for r in pool)
        waiting_by_source = Counter(str(r["source"]) for r in pool)
        got = Counter(str(s["scenario"]) for s in week)
        by_source = Counter(str(s["source"]) for s in week)
        whole = sum(day.shares.values()) or 1.0
        total = len(week)
        facts: dict[str, str] = {}

        filled = _criterion(kind, "suggestions_filled")
        if filled is not None and on_day < day.plan.suggestions and pool:
            facts[filled.id] = (f"{on_day} of {day.plan.suggestions} places filled today though "
                                f"{len(pool)} assessed postings wait")  # fmt: skip

        shares: dict[str, str] = {}
        crit = _criterion(kind, "scenario_share")
        tolerance = int(crit.params.get("tolerance", 10)) if crit else 10
        short: list[str] = []
        for key, share in day.shares.items():
            target = round(100 * share / whole)
            real = round(100 * got.get(key, 0) / total) if total else 0
            shares[day.label(key)] = f"{real} % ({target} %)"
            if total and real < target - tolerance and waiting.get(key):
                short.append(f"{day.label(key)} {real} % of {target} % though "
                             f"{waiting[key]} wait")  # fmt: skip
        if crit is not None and short and total >= int(crit.params.get("min", 14)):
            facts[crit.id] = "short of its share over seven days: " + "; ".join(short)

        watch = _criterion(kind, "source_share")
        sources: dict[str, str] = {}
        low: list[str] = []
        least = int(watch.params.get("min", 25)) if watch else 25
        for source in sorted(set(by_source) | set(waiting_by_source)):
            real = round(100 * by_source.get(source, 0) / total) if total else 0
            sources[source] = f"{real} %"
            if real < least and waiting_by_source.get(source):
                low.append(f"{source} {real} %")
        if watch is not None and low and total >= int(watch.params.get("suggestions", 14)):
            facts[watch.id] = f"below {least} % of the suggestions of seven days: " + ", ".join(low)

        note = f"today {on_day}/{day.plan.suggestions} · seven days {total}"
        fields = {"today": on_day, "scenarios": shares, "sources": sources}
        return fields, facts, note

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
