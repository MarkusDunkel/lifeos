"""The daily picks: New goes to Active, then the next applications start on their own."""
# ruff: noqa: F811 - the fixtures come from the tests of the job loops and of the board

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from test_applications_board import FakeGitHub, board, gh  # noqa: F401
from test_career_matcher import FakeLlm, verdict
from test_jobs_loops import NOW, city, m_agent, matcher, other, store, vault  # noqa: F401

from lifeos.agents.llm import LlmSettings
from lifeos.core.db import Database
from lifeos.core.extract.text import front_matter
from lifeos.core.vault import Vault
from lifeos.modules.applications.board import ACTIVE, DECLINED, IN_REVIEW, NEW, NOT_NOW, SENT
from lifeos.modules.applications.profile import ARCHIVE_DIR
from lifeos.modules.applications.service import BOARD_STATE_FILE, Applications
from lifeos.modules.applications.sorting import Sorting, Wish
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
        """The postings in a column, by their short name (``n0``)."""
        return {t.partition(" – ")[0].removeprefix("board Co ")
                for t, s in self.columns().items() if s == status}  # fmt: skip

    def sort_out(self, name: str, column: str) -> None:
        """The owner moves a ticket, and the board watcher sees it."""
        item = next(i for i in self.apps.board().values() if f"Co {name} " in i.title)
        self.apps.move(item, column)
        path = self.vault.resolve(BOARD_STATE_FILE)
        seen = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        seen[item.item_id] = {"issue": item.number, "status": column,
                              "since": self.now.isoformat()}  # fmt: skip
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(seen), encoding="utf-8")

    def new(self) -> list[str]:
        """The postings in New from top to bottom, by their short name."""
        return [i.title.partition(" – ")[0].removeprefix("board Co ")
                for i in self.apps.board().values() if i.status == NEW]  # fmt: skip

    def drag_up(self, name: str) -> None:
        """The owner drags a ticket to the top of its column."""
        item = next(i for i in self.apps.board().values() if f"Co {name} " in i.title)
        self.gh.place_item("", item.item_id, None)

    def state(self) -> dict[str, Any]:
        return json.loads(self.vault.resolve(STATE_FILE).read_text(encoding="utf-8"))

    def next_nights(self, days: int) -> list[str]:
        self.now += timedelta(days=days)
        return self.picks.run()

    def next_night(self) -> list[str]:
        self.now += timedelta(days=1)
        return self.picks.run()


@pytest.fixture
def night(vault: Vault, store: JobStore, gh: FakeGitHub, board: str) -> Night:
    store.add([other(f"n{i}", "Data Engineer", ["SQL", "Python"]) for i in range(8)]
              + [city("c1", "Data Engineer", ["SQL", "Python"])])  # fmt: skip
    return Night(vault, store, gh, board)


def test_the_board_gets_a_place_per_region_and_the_best(night: Night) -> None:
    night.assess("board:c1", 60)  # another region, and 10 points less
    for i in range(7):
        night.assess(f"board:n{i}", 90 - i)
    events = night.picks.run()
    assert [e.partition(" (")[0] for e in events] == [
        "picked Data Engineer at board Co n0", "picked Data Engineer at board Co c1",
        "picked Data Engineer at board Co n1", "picked Data Engineer at board Co n2",
        "picked Data Engineer at board Co n3", "picked Data Engineer at board Co n4",
    ]  # fmt: skip
    assert set(night.columns().values()) == {NEW}
    entry = next(iter(night.apps.index().values()))
    assert entry["picked"] == "Near A, fit 90"
    body = night.gh.issues["I1"]["body"]
    assert "Picked automatically" in body and NOT_NOW in body and DECLINED in body


def test_the_best_three_are_written_and_the_board_is_filled_again(night: Night) -> None:
    for i in range(8):
        night.assess(f"board:n{i}", 80 - i)
    night.picks.run()
    first = {f"n{i}" for i in range(6)}
    assert night.titles(NEW) == first
    assert night.picks.run() == []  # again the same night: nothing moves, nothing is added
    assert night.titles(NEW) == first and night.titles(ACTIVE) == set()
    night.next_night()
    assert night.titles(ACTIVE) == {"n0", "n1", "n2"}
    assert night.titles(NEW) == {"n3", "n4", "n5", "n6", "n7"}  # fewer than six is fine
    day = json.loads(night.vault.resolve(STATE_FILE).read_text(encoding="utf-8"))["days"]
    assert day["2026-12-01"]["note"].startswith("1 places stay empty")


def test_a_maybe_fills_up_but_is_never_written(night: Night) -> None:
    night.assess("board:n0", 60)
    night.assess("board:n1", 99, "maybe")
    night.assess("board:n2", 49, "maybe")  # below the least fit
    night.picks.run()
    assert set(night.columns()) == {"board Co n0 – Data Engineer",
                                    "Maybe: board Co n1 – Data Engineer"}  # fmt: skip
    assert "only written when you move it" in night.gh.issues["I2"]["body"]
    night.next_nights(3)
    assert night.titles(ACTIVE) == {"n0"} and night.titles(NEW) == {"Maybe: board Co n1"}


def test_what_the_owner_started_himself_is_written_on_top(night: Night) -> None:
    for i in range(6):
        night.assess(f"board:n{i}", 80 - i)
    night.picks.run()
    night.apps.start("board:n7")
    night.next_night()
    assert night.titles(ACTIVE) == {"n0", "n1", "n7"}  # it counts as one of the three


def test_the_owners_order_decides_what_is_written(night: Night) -> None:
    for i in range(7):
        night.assess(f"board:n{i}", 80 - i)
    night.assess("board:n7", 60, "maybe")
    night.picks.run()
    assert night.new() == ["n0", "n1", "n2", "n3", "n4", "n5"]
    night.drag_up("n4")
    night.drag_up("n5")
    night.next_night()
    assert night.titles(ACTIVE) == {"n5", "n4", "n0"}
    assert night.new() == ["n1", "n2", "n3", "n6", "Maybe: board Co n7"]  # in order again


def test_only_as_many_are_written_as_there_is_room_to_send(night: Night) -> None:
    for i in range(8):
        night.assess(f"board:n{i}", 80 - i)
    night.picks.run()
    night.next_night()
    night.sort_out("n0", IN_REVIEW)
    night.sort_out("n1", IN_REVIEW)
    night.sort_out("n2", SENT)  # one of three is out: room for one
    night.drag_up("n6")
    night.drag_up("n7")
    night.next_night()
    assert night.titles(ACTIVE) == {"n7"}
    assert night.new()[:2] == ["n6", "n3"]  # he put them there: they keep their place
    night.next_night()
    assert night.titles(ACTIVE) == {"n7"} and night.new()[:2] == ["n6", "n3"]
    assert "3 not written: 3 lie in" in str(night.state()["days"]["2026-12-03"]["note"])
    night.sort_out("n7", SENT)
    night.next_night()
    assert night.titles(ACTIVE) == {"n6"}


def test_a_maybe_is_written_when_the_owner_pulls_it_up(night: Night) -> None:
    night.assess("board:n0", 80)
    night.assess("board:n1", 60, "maybe")
    night.assess("board:n2", 55, "maybe")
    night.picks.run()
    night.drag_up("n2")
    night.next_night()
    assert night.titles(ACTIVE) == {"n0", "Maybe: board Co n2"}


def test_what_is_left_competes_again_and_keeps_its_ticket(night: Night) -> None:
    for i in range(6):
        night.assess(f"board:n{i}", 70 - i)
    night.picks.run()
    ticket = next(n for n, i in night.apps.board().items() if "Co n5 " in i.title)
    night.assess("board:n6", 90)
    night.assess("board:n7", 89)
    night.store.add([other(f"m{i}", "Data Engineer", ["SQL", "Python"]) for i in range(2)])
    night.m.fit.refresh(5)
    night.assess("board:m0", 88)
    night.assess("board:m1", 87)
    events = night.next_night()
    assert night.new() == ["n6", "n7", "m0", "m1", "n3", "n4"]
    assert f"#{ticket} back to the pool: others are better" in events
    assert night.gh.issues[f"I{ticket}"]["state"] == "CLOSED"
    assert night.store.entry("board:n5").get("application") is None  # type: ignore[union-attr]
    assert night.apps.reconcile(set(night.gh.items)) == []  # it is not taken for deleted
    for name in ("n0", "n1", "n2"):
        night.sort_out(name, SENT)
    night.next_night()
    assert "n5" in night.new() and str(ticket) in night.apps.index()
    assert night.gh.issues[f"I{ticket}"]["state"] == "OPEN"
    assert len([i for i in night.gh.issues.values() if "Co n5 " in i["title"]]) == 1


def test_the_owner_can_start_what_was_parked(night: Night) -> None:
    night.assess("board:n0", 80)
    night.assess("board:n1", 70)
    night.picks.run()
    for name in ("n0", "n1"):
        night.apps.park(next(i for i in night.apps.board().values() if f"Co {name} " in i.title))
    assert night.new() == []
    started = night.apps.start("board:n1")
    assert night.new() == ["n1"] and len(night.gh.issues) == 2
    assert "picked" not in night.apps.index()[str(started["issue"])]
    night.gh.archived.clear()  # the other ticket was deleted on GitHub: a new one is made
    night.apps.start("board:n0")
    assert night.new() == ["n0", "n1"] and len(night.gh.issues) == 3


def test_not_now_comes_back_after_two_weeks_declined_never(night: Night) -> None:
    for i in range(3):
        night.assess(f"board:n{i}", 80 - i)
    night.picks.run()
    night.sort_out("n0", NOT_NOW)
    night.sort_out("n1", DECLINED)
    night.next_night()
    assert night.titles(ACTIVE) == {"n2"} and night.titles(NEW) == set()
    night.next_nights(12)
    assert night.titles(NOT_NOW) == {"n0"}
    [event] = night.next_nights(1)
    assert event.startswith("picked Data Engineer at board Co n0")
    assert night.titles(NEW) == {"n0"} and night.titles(DECLINED) == {"n1"}
    assert len(night.gh.items) == 3  # the same ticket, not a second one


def test_a_posting_that_went_offline_does_not_come_back(night: Night) -> None:
    night.assess("board:n0", 80)
    night.picks.run()
    night.sort_out("n0", NOT_NOW)
    night.store.db.connect().execute("UPDATE job_postings SET gone_at = 'x' WHERE id = 'n0'")
    assert night.next_nights(20) == [] and night.titles(NOT_NOW) == {"n0"}


def test_a_deleted_pick_counts_like_not_now(night: Night) -> None:
    night.assess("board:n0", 80)
    night.picks.run()
    number = int(next(iter(night.apps.index())))
    assert night.apps.forget(number, "was deleted on GitHub")
    front = next((night.vault.root / ARCHIVE_DIR).glob("*/Application.md"))
    left = str(front_matter(front.read_text(encoding="utf-8"))["abandoned"])[:10]
    night.gh.items.clear()
    night.now = datetime.fromisoformat(f"{left}T09:00:00+00:00")
    assert night.picks.run() == [] and picked_keys(night.vault) == {"board:n0"}
    assert night.next_nights(13) == []
    [event] = night.next_nights(1)
    assert event.startswith("picked Data Engineer at board Co n0")


def test_what_was_sorted_out_does_not_block_the_company(night: Night) -> None:
    night.assess("devjobs:a1", 80)  # ACME
    night.picks.run()
    item = next(iter(night.apps.board().values()))
    night.apps.move(item, DECLINED)
    night.assess("devjobs:a2", 70)  # another posting of ACME
    night.next_night()
    assert "Data Engineer at ACME (set aside by the owner)" in night.model.prompts[-1]
    assert night.titles(NEW) == {"ACME"}


def test_the_same_job_is_left_out_for_good_the_same_company_for_now(night: Night) -> None:
    for i in range(4):
        night.assess(f"board:n{i}", 80 - i)
    night.model.clash = {"board Co n0": ("same_job", "application"),
                         "board Co n1": ("same_company", "candidate")}  # fmt: skip
    night.picks.run()
    assert night.titles(NEW) == {"n2", "n3"}
    night.model.clash = {}
    night.next_night()
    assert night.titles(NEW) == {"n1"}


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
    assert night.titles(NEW) == {"n1"}


def test_what_lies_in_new_is_looked_at_again_after_a_change(night: Night) -> None:
    night.assess("board:n0", 90)
    night.assess("board:n1", 80)
    night.picks.run()
    night.vault.resolve(WISHES_FILE).write_text("# Wishes\n\n- Other.\n", encoding="utf-8")
    answers = iter([verdict("no", 20), verdict("apply", 75)])
    night.model.again = lambda: next(answers)
    events = night.next_night()
    assert events[0].endswith("set aside: the AI now says no, fit 20")
    assert night.titles(NOT_NOW) == {"n0"} and night.titles(ACTIVE) == {"n1"}


class Reads:
    """The small model that reads the owner's comments."""

    def __init__(self, **wishes: str) -> None:
        self.wishes, self.calls = wishes, 0

    def parse(self, system: str, prompt: str, schema: type, effort: str) -> Any:
        self.calls += 1
        wish = next((w for k, w in self.wishes.items() if f"Co {k} " in prompt), "nothing")
        return Wish(wish=wish), None  # type: ignore[arg-type]


def test_a_comment_in_plain_words_moves_the_ticket(night: Night) -> None:
    for i in range(3):
        night.assess(f"board:n{i}", 80 - i)
    night.picks.run()
    said: dict[int, list[dict[str, Any]]] = {}
    reads = Reads(n0="never", n1="not_now")
    sorting = Sorting(night.vault, night.apps, lambda: reads,  # type: ignore[arg-type,return-value]
                      lambda item: said.get(item.number, []))  # fmt: skip
    items = list(night.apps.board().values())
    assert sorting.run(items) == [] and reads.calls == 0  # nobody said anything
    said = {i.number: [{"text": "please not this one any more"}] for i in items}
    assert len(sorting.run(items)) == 2
    assert night.titles(DECLINED) == {"n0"} and night.titles(NOT_NOW) == {"n1"}
    assert night.titles(NEW) == {"n2"}
    sorting.run(list(night.apps.board().values()))
    assert reads.calls == 3  # every comment is read once


def test_a_broken_night_goes_on_where_it_stopped(night: Night) -> None:
    night.assess("board:n0", 80)
    night.apps.start("board:n1")
    night.model.broken = 1
    with pytest.raises(RuntimeError):
        night.picks.run()
    assert night.titles(ACTIVE) == {"n1"}
    room = Room(RoomStore(Database.for_vault(night.vault)), definitions=Definitions(night.vault))
    check = JobsRoom(room, night.store, night.m)
    [red] = check.check(("J9",))
    assert red.status == RED and "usage limit" in red.reason
    night.picks.run()
    assert night.titles(NEW) == {"n0"} and night.titles(ACTIVE) == {"n1"}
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
