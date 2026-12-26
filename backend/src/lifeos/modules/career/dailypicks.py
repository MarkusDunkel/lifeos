"""The daily picks: every night the best of the board are written, and the board is filled.

One run a night (worker job ``daily-picks``), always in this order:

1. **Look again.** A pick in the column **New** whose verdict rests on other profiles or wishes
   is assessed again; one that is no longer good goes to **Not now**.
2. **Write.** The best ``write_per_day`` picks in New move to **Active**, where the writer takes
   them; an application the owner started himself moves on top. A "maybe" never moves by itself.
3. **Fill.** New is filled up to ``board_places``: a place for every region, the rest for the
   best (:mod:`lifeos.modules.career.selection`).

A run that broke off goes on where it stopped: the day's file says whether step 2 is done, so a
fresh pick is never moved in the night it was made.

**What the owner sorts out.** A ticket in **Declined** never comes back. One in **Not now**, or
one he deleted, stays away for ``away_days`` and then competes again like every other posting.
Nothing is learned from it.

**What the model checks.** The rule cannot see that a posting is the same job as one already
applied to (another board, an agency for a known client) or that a sister company is meant. The
model reads the chosen candidates against the applications of the last months and only says
which of them to leave out.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from lifeos.agents.config import AgentDef, load_config
from lifeos.agents.llm import Llm, LlmSettings
from lifeos.core.extract.text import front_matter
from lifeos.core.vault import STATE, Vault, write_atomic
from lifeos.modules.applications.board import ACTIVE, DECLINED, NEW, NOT_NOW, BoardItem
from lifeos.modules.applications.profile import ARCHIVE_DIR
from lifeos.modules.applications.service import BOARD_STATE_FILE, Applications
from lifeos.modules.career.matcher import AGENT as MATCHER
from lifeos.modules.career.matcher import Matcher, Plan, scenario_of, tag
from lifeos.modules.career.selection import best_first, choose
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.definitions import BlockDef

log = logging.getLogger("lifeos.career.dailypicks")

BLOCK = "daily-picks"
STATE_FILE = f"{STATE}/applications/daily-picks.json"
WRITE_PER_DAY = 3
BOARD_PLACES = 6
AWAY_DAYS = 14  # what the owner set aside stays away this long
COMPANY_DAYS = 30  # one application per company in this many days
KNOWN_DAYS = 180  # the applications the model compares with
MODEL = "claude-opus-5-5"
EFFORT = "medium"
MAX_REFRESH = 25  # older verdicts assessed again per night
MAX_FAILURES = 3  # assessments that may fail before the run gives up (a usage limit)
MAX_CHECKS = 12  # calls of the check per night
KEEP_DAYS = 60

Models = Callable[[AgentDef], Llm]


class PickCheck(BaseModel):
    n: int = Field(description="number of the candidate as in the list")
    clash: Literal["none", "same_job", "same_company"] = Field(
        description="same_job = the same position again; same_company = another position at the "
        "same employer; none = neither"
    )
    against: Literal["none", "application", "set_aside", "candidate"] = Field(
        default="none",
        description="what it clashes with: an application, one the owner set aside, or an "
        "earlier candidate of the list (application, when several)",
    )
    reason: str = Field(default="", description="a few words: with which one it clashes and why")


class PickChecks(BaseModel):
    items: list[PickCheck] = Field(description="one entry per candidate in the list")


@dataclass(frozen=True)
class Pick:
    key: str
    scenario: str
    region: str
    fit: int
    score: float  # the fit plus the points of the scenario
    maybe: bool
    title: str
    company: str
    seen: str
    item: BoardItem | None = None  # its ticket, when it was on the board before


def read_state(vault: Vault) -> dict[str, Any]:
    try:
        found: Any = json.loads(vault.resolve(STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, Any]", found) if isinstance(found, dict) else {}


def picked_keys(vault: Vault) -> set[str]:
    """Every posting the daily picks ever started an application for."""
    picked: list[Any] = read_state(vault).get("picked") or []
    return {str(k) for k in picked}


def _company(name: str) -> str:
    """A company name for comparison: without its legal form and punctuation."""
    text = re.sub(r"\b(gmbh|ges\.?\s?m\.?\s?b\.?\s?h|ag|kg|og|se|co|e\.?\s?u)\b\.?", " ",
                  name.casefold())  # fmt: skip
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


class DailyPicks:
    def __init__(self, vault: Vault, store: JobStore, matcher: Matcher,
                 applications: Applications, models: Models,
                 settings: LlmSettings) -> None:  # fmt: skip
        self.vault, self.store, self.matcher = vault, store, matcher
        self.applications, self.models, self.settings = applications, models, settings
        self._left = {"refresh": MAX_REFRESH, "failures": MAX_FAILURES}  # of this night

    # -- the night ------------------------------------------------------------------------------

    def run(self) -> list[str]:
        """One night. Raises when something broke: the job is tried again, and goes on."""
        block = self.matcher.definitions.block(BLOCK)
        if block is None:
            return []
        state = read_state(self.vault)
        days: dict[str, Any] = state.setdefault("days", {})
        day: dict[str, Any] = days.setdefault(
            self._today().isoformat(), {"moved": None, "picks": []}
        )
        events: list[str] = []
        self._left = {"refresh": MAX_REFRESH, "failures": MAX_FAILURES}
        try:
            if day["moved"] is None:
                events += self._look_again()
                moved = self._write(int(block.setting("write_per_day", WRITE_PER_DAY)))
                day["moved"] = moved
                self._save(state)
                events += [f"#{n} moved to Active" for n in moved]
            self._fill(block, state, day, events)
        except Exception as exc:
            day["error"] = f"{type(exc).__name__}: {exc}"[:300]
            self._save(state)
            raise
        day.pop("error", None)
        day["done"] = self.matcher.clock().isoformat(timespec="seconds")
        self._save(state)
        return events

    # -- what lies in New -------------------------------------------------------------------------

    def waiting(self) -> tuple[list[Pick], list[BoardItem]]:
        """The tickets in New: the picks, and what the owner started himself."""
        index = self.applications.index()
        picks: list[Pick] = []
        own: list[BoardItem] = []
        for number, item in sorted(self.applications.board().items()):
            if item.status != NEW or item.state != "OPEN":
                continue
            entry = index[str(number)]
            if entry.get("picked"):
                picks.append(self._pick_of(entry, item))
            else:
                own.append(item)
        return picks, own

    def _pick_of(self, entry: dict[str, Any], item: BoardItem) -> Pick:
        """The pick behind a ticket, by its verdict of today."""
        key = str(entry.get("posting") or "")
        row = self.store.row(key) or {}
        verdict = self._verdict(key)
        scenario = scenario_of(row.get("places"))
        fit = int(verdict.get("fit") or 0)
        return Pick(key, scenario, self._regions().get(scenario, scenario), fit,
                    fit + self.matcher.points().get(scenario, 0.0),
                    verdict.get("recommendation") != "apply", str(entry.get("title") or ""),
                    str(entry.get("company") or ""), str(row.get("first_seen") or ""),
                    item)  # fmt: skip

    def _verdict(self, key: str) -> dict[str, Any]:
        record: dict[str, Any] = self.matcher.load([key]).get(key) or {}
        return cast("dict[str, Any]", record.get("assessment") or {})

    def _look_again(self) -> list[str]:
        """Picks whose verdict rests on other profiles or wishes: assess them again and set
        aside what is no longer good."""
        events: list[str] = []
        picks, _ = self.waiting()
        again = set(self._stale(picks))
        for pick in picks:
            if pick.key not in again or not self._assess(pick.key, events):
                continue
            verdict = self.matcher.load([pick.key])[pick.key]["assessment"]
            if not self._good(verdict) and pick.item is not None:
                self.applications.move(pick.item, NOT_NOW)
                events.append(f"#{pick.item.number} set aside: the AI now says "
                              f"{verdict['recommendation']}, fit {verdict['fit']}")  # fmt: skip
        return events

    def _good(self, verdict: dict[str, Any]) -> bool:
        said = verdict.get("recommendation")
        return said == "apply" or (
            said == "maybe" and int(verdict.get("fit") or 0) >= self._plan().maybe_fit
        )

    def _write(self, count: int) -> list[int]:
        picks, own = self.waiting()
        best = [p for p in best_first(picks) if not p.maybe][: max(count, 0)]
        items = own + [p.item for p in best if p.item is not None]
        for item in sorted(items, key=lambda i: i.number):
            self.applications.move(item, ACTIVE)
        return sorted(i.number for i in items)

    # -- filling the board ------------------------------------------------------------------

    def _fill(self, block: BlockDef, state: dict[str, Any], day: dict[str, Any],
              events: list[str]) -> None:  # fmt: skip
        places = max(int(block.setting("board_places", BOARD_PLACES)), 0)
        away = max(int(block.setting("away_days", AWAY_DAYS)), 0)
        left_out: set[str] = set()  # this night only
        for _ in range(MAX_CHECKS):
            there, own = self.waiting()
            free = places - len(there) - len(own)
            if free <= 0:
                return
            candidates = [p for p in self.candidates(state, away) if p.key not in left_out]
            batch = choose(candidates, free, {p.region for p in there})
            if not batch:
                day["note"] = f"{free} places stay empty: no further good posting"
                return
            stale = self._stale(batch)
            if stale:  # the order may change with the new verdicts: choose again
                for key in stale:
                    if not self._assess(key, events):
                        left_out.add(key)
                continue
            for pick, check in self._checked(block, batch):
                if check is None:
                    self._start(pick, state, day)
                    events.append(f"picked {pick.title} at {pick.company} ({pick.scenario}, "
                                  f"fit {pick.fit}{', maybe' if pick.maybe else ''})")  # fmt: skip
                    continue
                left_out.add(pick.key)
                if check.clash == "same_job" and check.against == "application":
                    state.setdefault("same", {})[pick.key] = check.reason
                events.append(f"{pick.title} at {pick.company} left out: {check.reason}")
        day["note"] = "stopped after many candidates were left out; the next night goes on"

    def _start(self, pick: Pick, state: dict[str, Any], day: dict[str, Any]) -> None:
        label = self._labels().get(pick.scenario, pick.scenario)
        why = f"{label}, fit {pick.fit}{', maybe' if pick.maybe else ''}"
        if pick.item is not None:
            self.applications.bring_back(pick.item, why)
            ticket = pick.item.number
        else:
            ticket = self.applications.start(posting_key=pick.key, picked=why,
                                             maybe=pick.maybe)["issue"]  # fmt: skip
        picked: list[str] = state.setdefault("picked", [])
        if pick.key not in picked:
            picked.append(pick.key)
        day["picks"].append({"key": pick.key, "ticket": ticket, "title": pick.title,
                             "company": pick.company, "scenario": pick.scenario,
                             "fit": pick.fit, "maybe": pick.maybe,
                             "again": pick.item is not None})  # fmt: skip
        self._save(state)

    # -- the candidates ---------------------------------------------------------------------------

    def candidates(self, state: dict[str, Any], away: int = AWAY_DAYS) -> list[Pick]:
        """Every posting that may go on the board: good verdicts without an application, and
        what the owner set aside long enough ago."""
        regions, points = self._regions(), self.matcher.points()
        never = {*state.get("same", {}), *self._resting(away)}
        found: list[Pick] = []
        for r in self.store.appliable(self._plan().maybe_fit):
            key, scenario = f"{r['source']}:{r['id']}", scenario_of(r["places"])
            if scenario not in points or key in never:
                continue
            fit = int(r["fit"] or 0)
            found.append(Pick(key, scenario, regions[scenario], fit, fit + points[scenario],
                              r["recommendation"] != "apply", str(r["title"] or ""),
                              str(r["company"] or ""), str(r["first_seen"] or "")))  # fmt: skip
        return found + self._rested(away)

    def _resting(self, away: int) -> set[str]:
        """Postings whose ticket the owner deleted less than ``away`` days ago."""
        since = (self._today() - timedelta(days=away)).isoformat()
        return {str(a["posting"]) for a in self._abandoned()
                if a.get("posting") and str(a["left"]) > since}  # fmt: skip

    def _rested(self, away: int) -> list[Pick]:
        """Tickets that have been in Not now for ``away`` days, still online and still good."""
        since = (self.matcher.clock() - timedelta(days=away)).isoformat()
        index, moved = self.applications.index(), self._column_since()
        out: list[Pick] = []
        for number, item in self.applications.board().items():
            if item.status != NOT_NOW or not moved.get(number) or moved[number] > since:
                continue
            pick = self._pick_of(index[str(number)], item)
            row = self.store.row(pick.key)
            verdict = self._verdict(pick.key)
            if row and not row.get("gone_at") and row.get("reach") and self._good(verdict):
                out.append(pick)
        return out

    def _column_since(self) -> dict[int, str]:
        """Since when every ticket is in its column, as the board watcher saw it."""
        try:
            found: Any = json.loads(
                self.vault.resolve(BOARD_STATE_FILE).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return {}
        rows = cast("dict[str, dict[str, Any]]", found).values()
        return {int(r["issue"]): str(r.get("since") or "") for r in rows
                if r.get("status") == NOT_NOW}  # fmt: skip

    def _stale(self, batch: list[Pick]) -> list[str]:
        basis = self.matcher.basis()
        records = self.matcher.load([p.key for p in batch])
        return [p.key for p in batch if (records.get(p.key) or {}).get("basis") != basis]

    def _assess(self, key: str, events: list[str]) -> bool:
        """Assess a posting again; False when it did not work or enough were assessed."""
        if self._left["refresh"] <= 0:
            return False
        self._left["refresh"] -= 1
        agent = self.matcher.configured(self._matcher_agent())
        try:
            self.matcher.assess(key, agent, self.models(agent), self.settings, kind="refresh")
        except Exception as exc:
            log.exception("assessing %s again failed", key)
            self._left["failures"] -= 1
            if self._left["failures"] <= 0:
                raise
            events.append(f"{key} left out, assessing it again failed: {exc}")
            return False
        return True

    # -- the check --------------------------------------------------------------------------------

    def _checked(self, block: BlockDef,
                 batch: list[Pick]) -> list[tuple[Pick, PickCheck | None]]:  # fmt: skip
        """Every candidate with the reason to leave it out (None = it may be picked)."""
        days = max(int(block.setting("company_days", COMPANY_DAYS)), 0)
        own = {p.key for p in batch}  # a ticket that comes back does not clash with itself
        known = [a for a in self._known() if a.get("posting") not in own]
        since = (self._today() - timedelta(days=days)).isoformat()
        lines = [f"- {a['created']}: {a['title']} at {a['company']}"
                 + (" (set aside by the owner)" if a.get("abandoned")
                    else " [recent]" if a["created"] >= since else "")
                 for a in known]  # fmt: skip
        listing: list[str] = []
        for n, p in enumerate(batch, 1):
            posting = self.store.posting(p.key)
            text = " ".join(posting.description.split())[:900] if posting else ""
            place = posting.place() if posting else ""
            listing.append(f"[{n}] {p.title} – {p.company} – {place}\n{text}")
        agent = replace(self._matcher_agent(), model=str(block.setting("model", MODEL)))
        answer, _ = self.models(agent).parse(
            self.matcher.definitions.prompt(BLOCK),
            tag("applications", "\n".join(lines) or "(none yet)") + "\n\n"
            + tag("candidates", "\n\n".join(listing)),
            PickChecks, str(block.setting("effort", EFFORT)),
        )  # fmt: skip
        said = {i.n: i for i in cast(PickChecks, answer).items}
        if any(n not in said for n in range(1, len(batch) + 1)):
            raise ValueError("the check of the candidates is incomplete")
        recent = {_company(a["company"]) for a in known
                  if a["created"] >= since and not a.get("abandoned")}  # fmt: skip
        out: list[tuple[Pick, PickCheck | None]] = []
        for n, p in enumerate(batch, 1):
            check = said[n]
            if check.clash == "none" and _company(p.company) in recent:  # the net under it
                check = PickCheck(n=n, clash="same_company", against="application",
                                  reason=f"already an application to {p.company}")  # fmt: skip
            if check.clash == "none":
                recent.add(_company(p.company))
                out.append((p, None))
            else:
                if not check.reason.strip():
                    check.reason = check.clash.replace("_", " ")
                out.append((p, check))
        return out

    def _known(self) -> list[dict[str, Any]]:
        """The applications of the last months, newest first, with the abandoned ones."""
        since = (self._today() - timedelta(days=KNOWN_DAYS)).isoformat()
        # what he sorted out on the board is no application: the company stays free
        aside = {n for n, i in self.applications.board().items() if i.status in (NOT_NOW, DECLINED)}
        running = [{"title": str(e.get("title") or ""), "company": str(e.get("company") or ""),
                    "created": str(e.get("created") or "")[:10], "posting": e.get("posting"),
                    "abandoned": int(n) in aside}
                   for n, e in self.applications.index().items()]  # fmt: skip
        rows: list[dict[str, Any]] = [*running, *self._abandoned()]
        rows = [a for a in rows if str(a["created"]) >= since]
        return sorted(rows, key=lambda a: a["created"], reverse=True)

    def _abandoned(self) -> list[dict[str, Any]]:
        """The applications the owner deleted (their folders lie in the archive)."""
        root = self.vault.resolve(ARCHIVE_DIR)
        out: list[dict[str, Any]] = []
        for path in sorted(root.glob("*/Application.md")) if root.is_dir() else []:
            try:
                front = front_matter(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"title": str(front.get("position") or ""),
                        "company": str(front.get("company") or ""),
                        "created": str(front.get("created") or "")[:10],
                        "left": str(front.get("abandoned") or "")[:10],
                        "posting": front.get("posting"), "abandoned": True})  # fmt: skip
        return out

    # -- helpers --------------------------------------------------------------------------------

    def _matcher_agent(self) -> AgentDef:
        """The job matcher's access to the models (its billing)."""
        agent = load_config(self.vault).agents.get(MATCHER)
        if agent is None:
            raise LookupError(f"no agent {MATCHER!r}: its billing is used for the daily picks")
        return agent

    def _labels(self) -> dict[str, str]:
        return {s.key: s.label for s in self.matcher.fit.scenarios()}

    def _regions(self) -> dict[str, str]:
        return {s.key: s.region or s.key for s in self.matcher.fit.scenarios()}

    def _plan(self) -> Plan:
        return self.matcher.plan() or Plan()

    def _today(self) -> date:
        return self.matcher.clock().astimezone(self.matcher.tz).date()

    def _save(self, state: dict[str, Any]) -> None:
        state["days"] = dict(sorted(state["days"].items())[-KEEP_DAYS:])
        write_atomic(self.vault.resolve(STATE_FILE),
                     json.dumps(state, ensure_ascii=False, indent=1))  # fmt: skip
