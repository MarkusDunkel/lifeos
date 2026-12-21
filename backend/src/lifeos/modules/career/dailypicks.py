"""The daily picks: every night a few applications start without the owner.

One run a night (worker job ``daily-picks``), always in this order:

1. every application still in the column **New** moves to **Active**, where the writer takes it;
2. the next postings are picked and started as applications in **New**.

So a pick lies in New for a day. The owner deletes the ticket if he does not want it; without
his doing it is written the next night. A run that broke off goes on where it stopped: the day's
file says whether New was moved, so a fresh pick is never moved in the night it was made.

**Which postings.** Only a verdict of "apply", never a "maybe" to fill up. First the living
scenarios with ``apply_order: 1``, then 2, …; within one turn the fit decides. The order is
plain code. Before a posting is picked, its verdict must rest on the profiles and wishes as they
are now (:meth:`Matcher.basis`); an older one is assessed again first.

**What the model checks.** The rule cannot see that a posting is the same job as one already
applied to (another board, an agency for a known client) or that a sister company is meant. The
model reads the next candidates against the applications of the last months and only says which
of them to leave out; it never changes the order.

Nothing is learned from what the owner does with a pick. A posting that was picked once, or
whose application was abandoned, is only never picked again.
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
from lifeos.modules.applications.profile import ARCHIVE_DIR
from lifeos.modules.applications.service import Applications
from lifeos.modules.career.matcher import AGENT as MATCHER
from lifeos.modules.career.matcher import Matcher, scenario_of, tag
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.definitions import BlockDef

log = logging.getLogger("lifeos.career.dailypicks")

BLOCK = "daily-picks"
STATE_FILE = f"{STATE}/applications/daily-picks.json"
PER_DAY = 3
COMPANY_DAYS = 30  # one application per company in this many days
KNOWN_DAYS = 180  # the applications the model compares with
MODEL = "claude-opus-5-5"
EFFORT = "medium"
BATCH = 10  # candidates per check
MAX_REFRESH = 15  # older verdicts assessed again per night
MAX_FAILURES = 3  # assessments that may fail before the run gives up (a usage limit)
KEEP_DAYS = 60

Models = Callable[[AgentDef], Llm]


class PickCheck(BaseModel):
    n: int = Field(description="number of the candidate as in the list")
    clash: Literal["none", "same_job", "same_company"] = Field(
        description="same_job = the same position again; same_company = another position at the "
        "same employer; none = neither"
    )
    against: Literal["none", "application", "candidate"] = Field(
        default="none",
        description="whether it clashes with one of the applications or with an earlier "
        "candidate of the list (application, when both)",
    )
    reason: str = Field(default="", description="a few words: with which one it clashes and why")


class PickChecks(BaseModel):
    items: list[PickCheck] = Field(description="one entry per candidate in the list")


@dataclass(frozen=True)
class Pick:
    key: str
    scenario: str
    turn: int
    fit: int
    title: str
    company: str
    seen: str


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

    # -- the night ------------------------------------------------------------------------------

    def run(self) -> list[str]:
        """One night. Raises when something broke: the job is tried again, and goes on."""
        block = self.matcher.definitions.block(BLOCK)
        if block is None:
            return []
        today = self._today()
        state = read_state(self.vault)
        days: dict[str, Any] = state.setdefault("days", {})
        day: dict[str, Any] = days.setdefault(today.isoformat(), {"moved": None, "picks": []})
        events: list[str] = []
        try:
            if day["moved"] is None:
                moved = self.applications.activate_new()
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

    def _fill(self, block: BlockDef, state: dict[str, Any], day: dict[str, Any],
              events: list[str]) -> None:  # fmt: skip
        wanted = max(int(block.setting("per_day", PER_DAY)), 0)
        left_out: set[str] = set()  # this night only
        refreshed = failures = 0
        while len(day["picks"]) < wanted:
            batch = self._next(state, left_out)[:BATCH]
            if not batch:
                day["note"] = "no further posting with a verdict of apply"
                return
            stale = self._stale(batch)
            if stale:
                key = stale[0]
                if refreshed >= MAX_REFRESH:
                    left_out.update(stale)
                    continue
                try:
                    self._assess(key)
                    refreshed += 1
                except Exception as exc:
                    log.exception("assessing %s again failed", key)
                    failures += 1
                    if failures >= MAX_FAILURES:
                        raise
                    left_out.add(key)
                    events.append(f"{key} left out, assessing it again failed: {exc}")
                continue
            for pick, check in self._checked(block, batch):
                left_out.add(pick.key)
                if check is not None:
                    if check.clash == "same_job" and check.against == "application":
                        state.setdefault("same", {})[pick.key] = check.reason
                    events.append(f"{pick.title} at {pick.company} left out: {check.reason}")
                    continue
                if len(day["picks"]) < wanted:
                    self._start(pick, state, day)
                    events.append(f"picked {pick.title} at {pick.company} ({pick.scenario}, "
                                  f"fit {pick.fit})")  # fmt: skip

    def _start(self, pick: Pick, state: dict[str, Any], day: dict[str, Any]) -> None:
        label = self._labels().get(pick.scenario, pick.scenario)
        # noted first: a posting is never picked twice, whatever happens while it starts
        state.setdefault("picked", []).append(pick.key)
        self._save(state)
        try:
            started = self.applications.start(posting_key=pick.key,
                                              picked=f"{label}, fit {pick.fit}")  # fmt: skip
        except Exception:
            if not (self.store.entry(pick.key) or {}).get("application"):
                state["picked"].remove(pick.key)
            raise
        day["picks"].append({"key": pick.key, "ticket": started["issue"], "title": pick.title,
                             "company": pick.company, "scenario": pick.scenario,
                             "fit": pick.fit})  # fmt: skip
        self._save(state)

    # -- the candidates ---------------------------------------------------------------------------

    def ranked(self) -> list[Pick]:
        """Every open posting with a verdict of apply, in the order they are picked."""
        turns = {s.key: s.apply_order or 10**6 for s in self.matcher.fit.scenarios()}
        found: list[Pick] = []
        for r in self.store.appliable():
            scenario = scenario_of(r["places"])
            if scenario in turns:
                found.append(Pick(f"{r['source']}:{r['id']}", scenario, turns[scenario],
                                  int(r["fit"] or 0), str(r["title"] or ""),
                                  str(r["company"] or ""), str(r["first_seen"] or "")))  # fmt: skip
        found.sort(key=lambda p: p.seen, reverse=True)  # the newest wins a tie
        return sorted(found, key=lambda p: (p.turn, -p.fit))

    def _next(self, state: dict[str, Any], left_out: set[str]) -> list[Pick]:
        never = {*state.get("picked", []), *state.get("same", {}), *left_out,
                 *(str(a.get("posting") or "") for a in self._abandoned())}  # fmt: skip
        return [p for p in self.ranked() if p.key not in never]

    def _stale(self, batch: list[Pick]) -> list[str]:
        basis = self.matcher.basis()
        records = self.matcher.load([p.key for p in batch])
        return [p.key for p in batch if (records.get(p.key) or {}).get("basis") != basis]

    def _assess(self, key: str) -> None:
        agent = self.matcher.configured(self._matcher_agent())
        self.matcher.assess(key, agent, self.models(agent), self.settings, kind="refresh")

    # -- the check --------------------------------------------------------------------------------

    def _checked(self, block: BlockDef,
                 batch: list[Pick]) -> list[tuple[Pick, PickCheck | None]]:  # fmt: skip
        """Every candidate with the reason to leave it out (None = it may be picked)."""
        days = max(int(block.setting("company_days", COMPANY_DAYS)), 0)
        known = self._known()
        since = (self._today() - timedelta(days=days)).isoformat()
        lines = [f"- {a['created']}: {a['title']} at {a['company']}"
                 + (" (abandoned by the owner)" if a.get("abandoned")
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
        running = [{"title": str(e.get("title") or ""), "company": str(e.get("company") or ""),
                    "created": str(e.get("created") or "")[:10], "posting": e.get("posting")}
                   for e in self.applications.index().values()]  # fmt: skip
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

    def _today(self) -> date:
        return self.matcher.clock().astimezone(self.matcher.tz).date()

    def _save(self, state: dict[str, Any]) -> None:
        state["days"] = dict(sorted(state["days"].items())[-KEEP_DAYS:])
        write_atomic(self.vault.resolve(STATE_FILE),
                     json.dumps(state, ensure_ascii=False, indent=1))  # fmt: skip
