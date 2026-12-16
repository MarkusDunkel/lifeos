"""The job search in control room v2: contracts about days (J1 to J6) and J7 per application."""
# ruff: noqa: F811 - the fixtures come from the tests of the job loops and of the room

from __future__ import annotations

from pathlib import Path
from typing import Any

from test_career_matcher import verdict
from test_jobs_loops import NOW, Models, city, matcher, screening, store, vault  # noqa: F401
from test_room import Setup, setup  # noqa: F401

from lifeos.agents.llm import LlmSettings, Usage
from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.career import wishes
from lifeos.modules.career.joblearning import JobLearned, JobLearning
from lifeos.modules.career.jobroom import JobsRoom
from lifeos.modules.career.matcher import configured
from lifeos.modules.jobsearch.decisions import WISHES_FILE
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.contracts import GREEN, GREY, RED
from lifeos.modules.room.definitions import DEFINITIONS_DIR, Definitions, write_defaults
from lifeos.modules.room.manager import RoomManager
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import RoomStore, Subject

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
    models = Models([verdict("apply", 90 - n) for n in range(5)],
                    [screening({1: 20, 2: 30, 3: 90, 4: 80, 5: 50, 6: 10}),
                     screening({1: 60, 2: 70})])  # fmt: skip
    m.run(models, LlmSettings(), per_tick=5)
    states = {s.contract: s for s in check.check()}
    assert {k: s.status for k, s in states.items()} == dict.fromkeys(
        ("J1", "J2", "J3", "J4", "J5", "J6"), GREEN
    )
    assert states["J4"].fields["assessed"]["Near A"] >= 1
    assert states["J5"].note == "assessed 5 of 5"
    assert states["J6"].note.startswith("today 3/3")

    # a board that fell silent turns J1 red; the other contracts stay as they are
    store.add([city("q1", "Data Engineer", ["SQL"]).model_copy(update={"source": "quiet"})],
              at="2026-01-01T00:00:00+00:00")  # fmt: skip
    m.status = lambda: {**type(m).status(m), "failedToday": 9}  # type: ignore[method-assign]
    states = {s.contract: s for s in check.check()}
    assert states["J1"].status == RED and "quiet: nothing new in 24 h" in states["J1"].reason
    assert states["J5"].status == RED and states["J5"].reason == "9 assessments failed today"
    assert next(c for c in room.pipeline()["contracts"] if c["id"] == "J1")["status"] == RED


def test_a_scenario_left_out_by_the_prescreen_turns_j3_red_only_late(
    vault: Vault, store: JobStore, tmp_path
) -> None:  # noqa: F811
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"])])
    m = matcher(vault, store)
    m.run(Models([verdict()], [screening({1: 60})]), LlmSettings(), per_tick=1)
    # a new posting waits while the prescreen has screened nothing today
    store.add([city("c2", "Senior Data Engineer", ["SQL", "Python", "Airflow"])])
    m.status = lambda: {**type(m).status(m), "screenedByScenario": {}}  # type: ignore[method-assign]
    room, check = jobs_room(vault, store, m, tmp_path)
    # in the morning the next rounds may still reach it
    assert check.check(("J3",))[0].status == GREEN
    m.clock = lambda: NOW.replace(hour=13)
    late = check.check(("J3",))[0]
    assert late.status == RED and "nothing screened today" in late.reason


def test_thresholds_and_settings_come_from_the_vault(vault: Vault, store: JobStore) -> None:  # noqa: F811
    write_defaults(vault)
    folder = vault.root / DEFINITIONS_DIR / "Job search"
    j5 = folder / "Contracts" / "J5 Assessed.md"
    j5.write_text(j5.read_text(encoding="utf-8").replace("{max: 3}", "{max: 20}"),
                  encoding="utf-8")  # fmt: skip
    selection = folder / "Blocks" / "Selection.md"
    selection.write_text(selection.read_text(encoding="utf-8").replace(
        "suggestions_per_day:\n", "suggestions_per_day: 9\n"), encoding="utf-8")  # fmt: skip
    prescreen = folder / "Blocks" / "Prescreen.md"
    prescreen.write_text(prescreen.read_text(encoding="utf-8").replace(
        "model:\n", "model: tiny-model\n", 1), encoding="utf-8")  # fmt: skip
    m = matcher(vault, store)
    plan = m.plan()
    assert plan is not None and (plan.suggestions, plan.assessments) == (9, 5)
    from lifeos.agents.config import load_config

    agent = configured(load_config(vault).agents["job-matcher"], m.definitions)
    assert agent.raw["models"]["screen"] == "tiny-model"
    m.run(Models([verdict() for _ in range(5)], []), LlmSettings(), per_tick=1)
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
    assert found.status == GREEN and found.note.startswith("not suggested")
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


def test_a_new_choice_makes_j8_due_but_a_registered_old_one_does_not(setup: Setup) -> None:
    setup.applications.jobs = FakeJobs()  # type: ignore[attr-defined]
    entry = setup.applications.add(7)
    entry["posting"] = "board:1"
    setup.rooms.started(7, entry)
    due = setup.room.learning_due("J8")
    assert [s.ticket for s in due] == [7] and due[0].fields["posting"] == "board:1"
    old = setup.applications.add(8)
    setup.rooms.started(8, old)  # no posting yet: no J7
    old["posting"] = "board:2"
    setup.rooms.backfill()
    assert setup.room.current("J7", 8).status == GREEN
    assert setup.room.store.current("J8", 8) is None  # registered later: nothing new to learn
    assert setup.room.learning_due() == []  # C5 is not touched


CLAIMED = """# Wishes

## Anspruch

- Senior roles with technical responsibility.

## Place

- Near Home A.

## Gelernt aus Bewerbungen

- old finding
"""


class Learner:
    def __init__(self, section: str) -> None:
        self.section, self.prompts = section, []

    def parse(self, system: str, prompt: str, schema: type, effort: str) -> tuple[Any, Usage]:
        self.prompts.append(prompt)
        return JobLearned(summary="Prefers platform work.", section=self.section,
                          changes=["new tendency"]), Usage(0, 0, 1200)  # fmt: skip


def test_job_learning_rewrites_only_its_section(vault: Vault, store: JobStore, tmp_path) -> None:
    vault.resolve(WISHES_FILE).write_text(CLAIMED, encoding="utf-8")
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"]),
               city("c2", "Senior Data Engineer", ["SQL", "Python", "Airflow"])])  # fmt: skip
    m = matcher(vault, store)
    m.run(Models([verdict("apply", 90 - n) for n in range(5)],
                 [screening({1: 20, 2: 30, 3: 90, 4: 80, 5: 50, 6: 10}),
                  screening({1: 60, 2: 70})]), LlmSettings(), per_tick=5)  # fmt: skip
    suggested = [s for s in store.suggestions() if s["scenario"]]
    chosen = f"{suggested[0]['source']}:{suggested[0]['id']}"
    others = sum(1 for s in suggested[1:] if s["scenario"] == suggested[0]["scenario"])
    room, _ = jobs_room(vault, store, m, tmp_path)
    room.subject(Subject(ticket=7, process="applications"))
    room.learn_due(7, {"posting": chosen, "ticket": {"number": 7}}, contract="J8")
    before = m.version()
    learner = Learner("- prefers platform work\n## Anspruch\n- lower is fine")
    commits: list[tuple[list[str], str]] = []
    learning = JobLearning(vault, room, store, m, lambda _: learner,  # type: ignore[arg-type,return-value]
                           commit=lambda paths, text: commits.append((paths, text)))  # fmt: skip
    [event] = learning.run_due()
    assert "section rewritten" in event and "J8 is green" in event
    text = vault.resolve(WISHES_FILE).read_text(encoding="utf-8")
    # the claim stays as the owner wrote it; a heading in the answer cannot open a section
    assert wishes.section(text, wishes.CLAIM) == "- Senior roles with technical responsibility."
    assert wishes.section(text) == "- prefers platform work\n### Anspruch\n- lower is fine"
    assert "## Place\n\n- Near Home A." in text and "old finding" not in text
    assert "<claim>\n- Senior roles" in learner.prompts[0] and "old finding" in learner.prompts[0]
    state = room.current("J8", 7)
    assert state.status == GREEN and state.fields["compared"] == others
    assert commits and commits[0][0] == [WISHES_FILE]
    assert commits[0][1].startswith("agent(job-learning): learned from ")
    assert m.version() == before  # the learned section does not make the prescreen void
    assert room.learning_due("J8") == []


def test_a_posting_gone_turns_j8_red(setup: Setup, vault: Vault, store: JobStore) -> None:
    room = setup.room
    room.learn_due(7, {"posting": "board:none", "ticket": {"number": 7}}, contract="J8")
    setup.applications.add(7)
    room.subject(Subject(ticket=7, process="applications"))
    learning = JobLearning(vault, room, store, matcher(vault, store), lambda agent: Learner(""))  # type: ignore[arg-type,return-value]
    assert learning.run_due() == ["#7 job learning: the posting is not in the pool any more"]
    assert room.current("J8", 7).status == RED
