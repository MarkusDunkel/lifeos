"""The job search in control room v2: contracts about days (J1 to J6) and J7 per application."""
# ruff: noqa: F811 - the fixtures come from the tests of the job loops and of the room

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from test_career_matcher import FakeLlm, verdict
from test_jobs_loops import NOW, Models, Reader, city, matcher, store, vault  # noqa: F401
from test_room import Setup, setup  # noqa: F401

from lifeos.agents.llm import LlmSettings
from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.career.jobroom import JobsRoom
from lifeos.modules.career.matcher import configured
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.contracts import GREEN, GREY, RED
from lifeos.modules.room.definitions import DEFINITIONS_DIR, Definitions, write_defaults
from lifeos.modules.room.manager import RoomManager
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import RoomStore

DAY = "2026-12-01"


def put(room: Room, day: str = DAY, facts: dict[str, Any] | None = None) -> Any:
    return room.put_day("J1", day, fields={"new": {"board": 3}}, facts=facts or {},
                        note="board 3 new in 24 h")  # fmt: skip


def test_a_contract_about_days_keeps_one_state_per_day(setup: Setup) -> None:
    room = setup.room
    first = put(room)
    assert first is not None and (first.status, first.ticket) == (GREEN, 20261201)
    assert put(room).seq == first.seq  # nothing changed: no new version
    red = put(room, facts={"fresh": "devjobs: nothing new in 24 h"})
    assert (red.status, red.reason) == (RED, "devjobs: nothing new in 24 h")
    failed = [c for c in red.criteria if c["status"] == "failed"]
    assert [c["id"] for c in failed] == ["fresh"] and "PC" in failed[0]["fix"]
    assert room.put_day("J7", DAY, fields={}, facts={}) is None  # J7 is about applications

    chip = next(c for c in room.pipeline()["contracts"] if c["id"] == "J1")
    assert (chip["status"], chip["day"], chip["note"]) == (RED, DAY, "board 3 new in 24 h")
    rows = room.listing("J1")
    assert [(r["day"], r["status"]) for r in rows] == [(DAY, RED)]
    view = room.contract("J1", 20261201)
    assert view["subject"]["day"] == DAY and view["state"]["status"] == RED
    assert [h["status"] for h in view["history"]] == [GREEN, RED]
    red_one = room.reds()[0]
    assert red_one["subject"]["day"] == DAY and "process=jobs" in red_one["link"]

    # a day older than yesterday is not checked any more: grey, and no longer reported
    setup.clock.forward(3 * 24 * 60)
    chip = next(c for c in room.pipeline()["contracts"] if c["id"] == "J1")
    assert chip["status"] == GREY and "not checked since" in chip["note"]
    assert room.reds() == []


def test_a_red_day_is_reported_once_while_it_stays_red(setup: Setup) -> None:
    opened: list[str] = []

    def open_ticket(title: str, body: str) -> dict[str, Any]:
        opened.append(title)
        return {"url": f"https://example.test/issues/{len(opened)}", "number": len(opened)}

    manager = RoomManager(setup.room, open_ticket, lambda number: False)
    put(setup.room, facts={"fresh": "devjobs: nothing new in 24 h"})
    assert len(manager.run()) == 1 and opened == ["Control room: J1 Collected is red on 2026-12-01"]
    assert manager.run() == []
    setup.clock.forward(24 * 60)  # the next day: still red, the report holds
    put(setup.room, "2026-12-02", facts={"fresh": "devjobs: nothing new in 24 h"})
    assert manager.run() == []
    setup.clock.forward(24 * 60)  # green, then red again: a new finding
    put(setup.room, "2026-12-03")
    setup.clock.forward(24 * 60)
    put(setup.room, "2026-12-04", facts={"fresh": "board: nothing new in 24 h"})
    assert len(manager.run()) == 1


def jobs_room(vault: Vault, store: JobStore, m: Any, root: Path) -> tuple[Room, JobsRoom]:
    room = Room(RoomStore(Database.for_vault(vault)), definitions=Definitions(vault),
                clock=m.clock)  # fmt: skip
    return room, JobsRoom(room, store, m)


def test_the_day_of_the_job_search_is_checked(vault: Vault, store: JobStore, tmp_path) -> None:  # noqa: F811
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"]),
               city("c2", "Senior Data Engineer", ["SQL", "Python", "Airflow"])])  # fmt: skip
    m = matcher(vault, store)
    room, check = jobs_room(vault, store, m, tmp_path)
    # before the matcher's first round only collecting and scoring can be checked
    assert [s.contract for s in check.check()] == ["J1", "J2"]
    models = Models([verdict("apply", 90 - n) for n in range(9)], Reader({"Office Clerk": 5}))
    m.run(models, LlmSettings())
    states = {s.contract: s for s in check.check()}
    assert {k: s.status for k, s in states.items()} == dict.fromkeys(
        ("J1", "J2", "J3", "J4", "J5", "J6"), GREEN
    )
    assert states["J3"].fields["screened"] == {"Near A": 7, "Wider A": 0, "Flat": 2, "Remote": 0}
    assert states["J5"].note == "assessed 9 today · 0 wait"  # the clerk was the sample
    assert states["J6"].note == "today 9 · seven days 9"

    # a board that fell silent turns J1 red; the other contracts stay as they are
    store.add([city("q1", "Data Engineer", ["SQL"]).model_copy(update={"source": "quiet"})],
              at="2026-01-01T00:00:00+00:00")  # fmt: skip
    m.status = lambda: {**type(m).status(m), "failedToday": 9}  # type: ignore[method-assign]
    states = {s.contract: s for s in check.check()}
    assert states["J1"].status == RED and "quiet: nothing new in 24 h" in states["J1"].reason
    assert states["J5"].status == RED and states["J5"].reason == "9 assessments failed today"
    assert next(c for c in room.pipeline()["contracts"] if c["id"] == "J1")["status"] == RED


def test_postings_nobody_read_for_a_day_turn_j3_red(
    vault: Vault, store: JobStore, tmp_path
) -> None:  # noqa: F811
    m = matcher(vault, store)
    m.run(Models([verdict() for _ in range(9)]), LlmSettings())
    room, check = jobs_room(vault, store, m, tmp_path)
    new = [city(f"c{n}", "Data Engineer", ["SQL"]) for n in range(51)]
    store.add(new, at=(NOW - timedelta(hours=2)).isoformat())
    m.fit.refresh(5)
    assert check.check(("J3",))[0].status == GREEN  # they came just now
    m.clock = lambda: NOW + timedelta(hours=14)  # the same day, a day later for nobody
    assert check.check(("J3",))[0].status == GREEN
    store.add([p.model_copy(update={"id": f"old{p.id}", "company": f"Old {p.id}"}) for p in new],
              at=(NOW - timedelta(hours=30)).isoformat())  # fmt: skip
    m.fit.refresh(5)
    late = check.check(("J3",))[0]
    assert late.status == RED and "51 postings listed more than 24 h ago" in late.reason


def test_thresholds_and_settings_come_from_the_vault(vault: Vault, store: JobStore) -> None:  # noqa: F811
    write_defaults(vault)
    folder = vault.root / DEFINITIONS_DIR / "Job search"
    j5 = folder / "Contracts" / "J5 Assessed.md"
    j5.write_text(j5.read_text(encoding="utf-8").replace("{max: 3}", "{max: 20}"),
                  encoding="utf-8")  # fmt: skip
    selection = folder / "Blocks" / "Selection.md"
    selection.write_text(selection.read_text(encoding="utf-8").replace(
        "maybe_fit:\n", "maybe_fit: 65\n"), encoding="utf-8")  # fmt: skip
    prescreen = folder / "Blocks" / "Prescreen.md"
    prescreen.write_text(prescreen.read_text(encoding="utf-8").replace(
        "model:\n", "model: tiny-model\n", 1), encoding="utf-8")  # fmt: skip
    m = matcher(vault, store)
    plan = m.plan()
    assert plan is not None and (plan.maybe_fit, plan.samples) == (65, 1)
    from lifeos.agents.config import load_config

    agent = configured(load_config(vault).agents["job-matcher"], m.definitions)
    assert agent.raw["models"]["screen"] == "tiny-model"
    m.run(lambda agent: Reader(default=5) if agent.model == "tiny-model" else FakeLlm([verdict()]),
          LlmSettings())  # fmt: skip
    m.status = lambda: {**type(m).status(m), "failedToday": 9}  # type: ignore[method-assign]
    room, check = jobs_room(vault, store, m, vault.root)
    assert {s.contract: s.status for s in check.check(("J5",))} == {"J5": GREEN}


class FakeJobs:
    def __init__(self) -> None:
        self.suggested: dict[str, dict[str, Any]] = {}

    def suggestion(self, key: str) -> dict[str, Any] | None:
        return self.suggested.get(key)


def test_an_application_from_the_pool_writes_j7(setup: Setup) -> None:
    jobs = FakeJobs()
    jobs.suggested["board:1"] = {"day": DAY, "scenario": "near-a", "kind": "regular"}
    setup.applications.jobs = jobs  # type: ignore[attr-defined]
    for number, key in ((7, "board:1"), (8, "board:2"), (9, "manual:20261201")):
        entry = setup.applications.add(number)
        entry["posting"] = key
        setup.rooms.started(number, entry)
    suggested, found = setup.room.current("J7", 7), setup.room.current("J7", 8)
    assert suggested.status == GREEN and suggested.fields["suggestion"]["scenario"] == "near-a"
    assert found.status == GREEN and found.note.startswith("never on the suggestions page")
    assert setup.room.store.current("J7", 9) is None  # pasted by hand: never in the pool
    chip = next(c for c in setup.room.pipeline()["contracts"] if c["id"] == "J7")
    assert chip["counts"] == {GREEN: 2, GREY: 1}


def test_applications_started_before_get_j7_once(setup: Setup) -> None:
    setup.applications.jobs = FakeJobs()  # type: ignore[attr-defined]
    entry = setup.applications.add(7)
    setup.rooms.started(7, entry)
    assert setup.room.store.current("J7", 7) is None
    entry["posting"] = "board:1"
    setup.rooms.backfill()
    assert setup.room.current("J7", 7).status == GREEN
