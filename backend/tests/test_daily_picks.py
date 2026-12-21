"""The daily picks: New goes to Active, then the next applications start on their own."""
# ruff: noqa: F811 - the fixtures come from the tests of the job loops and of the board

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from test_applications_board import FakeGitHub, board, gh  # noqa: F401
from test_career_matcher import FakeLlm, verdict
from test_jobs_loops import NOW, city, m_agent, matcher, other, store, vault  # noqa: F401

from lifeos.agents.llm import LlmSettings
from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.applications.board import ACTIVE, NEW
from lifeos.modules.applications.profile import PERSONAL_FILE
from lifeos.modules.applications.service import Applications
from lifeos.modules.career.dailypicks import (
    STATE_FILE,
    DailyPicks,
    PickCheck,
    PickChecks,
    _company,
    picked_keys,
)
from lifeos.modules.career.jobroom import JobsRoom
from lifeos.modules.jobsearch.decisions import WISHES_FILE
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.contracts import GREEN, RED, State
from lifeos.modules.room.definitions import Definitions
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import RoomStore


class Checker:
    """The model of the check: everything is fine unless ``clash`` says otherwise. Asked for
    an assessment it answers ``again``."""

    def __init__(self) -> None:
        self.clash: dict[str, tuple[str, str]] = {}
        self.prompts: list[str] = []
        self.assessed = 0
        self.broken = 0
        self.again: Any = lambda: verdict("apply", 70)

    def research(self, *_: Any) -> Any:
        return FakeLlm([]).research("", "", 0, "")

    def parse(self, system: str, prompt: str, schema: type, effort: str) -> Any:
        if schema is not PickChecks:
            self.assessed += 1
            return FakeLlm([self.again()]).parse(system, prompt, schema, effort)
        if self.broken:
            self.broken -= 1
            raise RuntimeError("usage limit")
        self.prompts.append(prompt)
        items = []
        for line in prompt.split("<candidates>")[1].splitlines():
            if not line.startswith("["):
                continue
            n = int(line[1 : line.index("]")])
            hit = next((v for k, v in self.clash.items() if k in line), ("none", "none"))
            items.append(PickCheck(n=n, clash=hit[0], against=hit[1], reason="as said"))  # type: ignore[arg-type]
        return PickChecks(items=items), FakeLlm([verdict()]).parse("", "", schema, "")[1]


class Night:
    def __init__(self, vault: Vault, store: JobStore, gh: FakeGitHub, board: str) -> None:
        self.vault, self.store, self.gh = vault, store, gh
        self.m = matcher(vault, store)
        self.m.fit.refresh(5)
        self.now = NOW
        self.m.clock = lambda: self.now
        self.apps = Applications(vault, store, lambda: gh, "me/board", board)
        self.model = Checker()
        self.picks = DailyPicks(vault, store, self.m, self.apps, lambda _: self.model,  # type: ignore[arg-type,return-value]
                                LlmSettings())  # fmt: skip

    def assess(self, key: str, fit: int, rec: str = "apply") -> None:
        llm = FakeLlm([verdict(rec, fit)])
        self.m.assess(key, m_agent(self.vault), llm, LlmSettings())

    def columns(self) -> dict[str, str]:
        return {self.gh.issues[i["issue"]]["title"]: i["values"]["Status"]
                for i in self.gh.items.values()}  # fmt: skip

    def titles(self, status: str) -> set[str]:
        return {t.partition(" – ")[0] for t, s in self.columns().items() if s == status}

    def next_night(self) -> list[str]:
        self.now += timedelta(days=1)
        return self.picks.run()


@pytest.fixture
def night(vault: Vault, store: JobStore, gh: FakeGitHub, board: str) -> Night:
    path = vault.resolve(PERSONAL_FILE)
    text = path.read_text(encoding="utf-8")
    text = text.replace(
        "max_minutes: 20, share: 50}", "max_minutes: 20, share: 50, apply_order: 1}"
    )
    path.write_text(text, encoding="utf-8")
    store.add([other(f"n{i}", "Data Engineer", ["SQL", "Python"]) for i in range(5)]
              + [city("c1", "Data Engineer", ["SQL", "Python"])])  # fmt: skip
    return Night(vault, store, gh, board)


def test_the_turn_of_the_scenario_beats_the_fit_and_a_maybe_never_fills(night: Night) -> None:
    night.assess("board:c1", 95)  # a scenario without a turn: after all others
    night.assess("board:n0", 60)
    night.assess("board:n1", 80)
    night.assess("board:n2", 99, "maybe")
    assert [p.key for p in night.picks.ranked()] == ["board:n1", "board:n0", "board:c1"]
    events = night.picks.run()
    assert [e.partition(" (")[0] for e in events] == [
        "picked Data Engineer at board Co n1", "picked Data Engineer at board Co n0",
        "picked Data Engineer at board Co c1",
    ]  # fmt: skip
    assert set(night.columns().values()) == {NEW}
    entry = next(iter(night.apps.index().values()))
    assert entry["picked"] == "Near A, fit 80"
    assert "Picked automatically" in night.gh.issues["I1"]["body"]


def test_a_pick_lies_in_new_for_a_day(night: Night) -> None:
    for i in range(5):
        night.assess(f"board:n{i}", 80 - i)
    night.picks.run()
    first = {"board Co n0", "board Co n1", "board Co n2"}
    assert night.titles(NEW) == first
    assert night.picks.run() == []  # again the same night: nothing moves, nothing is added
    assert night.titles(NEW) == first and night.titles(ACTIVE) == set()
    night.next_night()
    assert night.titles(ACTIVE) == first
    assert night.titles(NEW) == {"board Co n3", "board Co n4"}  # fewer than three is fine
    day = json.loads(night.vault.resolve(STATE_FILE).read_text(encoding="utf-8"))["days"]
    assert day["2026-12-01"]["note"].startswith("no further posting")


def test_a_deleted_pick_does_not_come_back(night: Night) -> None:
    night.assess("board:n0", 80)
    night.picks.run()
    number = int(next(iter(night.apps.index())))
    assert night.apps.forget(number, "was deleted on GitHub")
    assert [p.key for p in night.picks.ranked()] == ["board:n0"]  # free again for the owner
    night.gh.items.clear()
    assert night.next_night() == []
    assert picked_keys(night.vault) == {"board:n0"}
    # one the owner had started himself and deleted is not picked either
    night.assess("board:n1", 70)
    started = night.apps.start("board:n1")
    night.apps.forget(started["issue"], "was deleted on GitHub")
    night.gh.items.clear()
    assert night.next_night() == []


def test_the_same_job_is_left_out_for_good_the_same_company_for_now(night: Night) -> None:
    for i in range(4):
        night.assess(f"board:n{i}", 80 - i)
    night.model.clash = {"board Co n0": ("same_job", "application"),
                         "board Co n1": ("same_company", "candidate")}  # fmt: skip
    night.picks.run()
    assert night.titles(NEW) == {"board Co n2", "board Co n3"}
    night.model.clash = {}
    night.next_night()
    assert night.titles(NEW) == {"board Co n1"}


def test_one_application_per_company_even_if_the_model_misses_it(night: Night) -> None:
    for key in ("devjobs:a1", "devjobs:a2"):  # both at ACME
        night.assess(key, 80)
    night.picks.run()
    assert len(night.columns()) == 1
    assert _company("ACME Ges.m.b.H.") == _company("Acme GmbH & Co KG") == "acme"


def test_an_old_verdict_is_assessed_again_before_it_counts(night: Night) -> None:
    night.assess("board:n0", 90)
    night.assess("board:n1", 80)
    night.vault.resolve(WISHES_FILE).write_text("# Wishes\n\n- Other.\n", encoding="utf-8")
    answers = iter([verdict("maybe", 40), verdict("apply", 75)])
    night.model.again = lambda: next(answers)
    night.picks.run()
    assert night.model.assessed == 2
    assert night.titles(NEW) == {"board Co n1"}


def test_a_broken_night_goes_on_where_it_stopped(night: Night) -> None:
    night.assess("board:n0", 80)
    night.apps.start("board:n1")
    night.model.broken = 1
    with pytest.raises(RuntimeError):
        night.picks.run()
    assert night.titles(ACTIVE) == {"board Co n1"}
    room = Room(RoomStore(Database.for_vault(night.vault)), definitions=Definitions(night.vault))
    check = JobsRoom(room, night.store, night.m)
    [red] = check.check(("J9",))
    assert red.status == RED and "usage limit" in red.reason
    night.picks.run()
    assert night.titles(NEW) == {"board Co n0"} and night.titles(ACTIVE) == {"board Co n1"}
    [state] = check.check(("J9",))
    assert state.status == GREEN and state.note.startswith("1 moved to Active · 1 picked")


def test_before_the_first_night_there_is_nothing_to_check(night: Night) -> None:
    room = Room(RoomStore(Database.for_vault(night.vault)), definitions=Definitions(night.vault))
    assert JobsRoom(room, night.store, night.m).check(("J9",)) == []


def test_a_state_of_a_contract_that_is_gone_disturbs_nobody(night: Night) -> None:
    store = RoomStore(Database.for_vault(night.vault))
    store.write(State("J8", 7, status="running", deadline="2026-01-01T00:00:00+00:00"), "2026")
    room = Room(store, definitions=Definitions(night.vault))
    assert room.sweep() == [] and room.reds() == []
