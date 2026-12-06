from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from test_calendar import FakeCalendar

from lifeos.agents.llm import LlmSettings, Usage
from lifeos.connectors.google.sync import CalendarSync
from lifeos.core.vault import Vault
from lifeos.modules.planning import goals as g
from lifeos.modules.planning.journal import Entry, Journal
from lifeos.modules.planning.plan import (
    DONE,
    PARTIAL,
    PLAN_FILE,
    REMOVED,
    SKIPPED,
    Block,
    Busy,
    event_body,
    free_windows,
    titled,
    validate,
)
from lifeos.modules.planning.planner import (
    AGENT,
    QUEUE_FILE,
    PlannedBlock,
    Planner,
    PlanResult,
    RuleProposal,
    WishAnswer,
    task_list,
)

TZ = ZoneInfo("Europe/Vienna")
# Monday 2026-11-23, 19:00 in Vienna
NOW = datetime(2026, 11, 23, 19, 0, tzinfo=TZ).timestamp()

GOALS = """# Ziele

Einleitung bleibt.

## Kontingente

| Ziel | Kategorie | Menge | Einheit | Priorität | Notiz |
|---|---|---|---|---|---|
| Programmieren | programming | 8 | h/Woche | hoch | LifeOS |
| Uni | uni | auto | h/Woche | hoch | |
| Sport | sport | 6 | x/Woche | mittel | 45 min |

## Regeln

- Arbeit 8–17 Uhr
- Mittagspause 12–13

## Sonstiges

Bleibt auch.
"""

AGENT_FILE = f"""---
name: {AGENT}
title: Tagesplaner
runner: job
daily_limit: 3
---

## Regeln

1. Be kind.
"""


class FakeLlm:
    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.prompts: list[str] = []

    def research(self, *a, **k):  # pragma: no cover - not used
        raise AssertionError

    def parse(self, system, prompt, schema, effort, images=None):
        self.prompts.append(prompt)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, Usage(0, 0, 1000)


A, B = "Programmieren", "Sport"  # the goals of the two blocks most tests plan


def block(day: str, start: str, end: str, goal: str = A, **kw):
    return PlannedBlock(date=day, start=start, end=end, goal=goal, category="", **kw)


@pytest.fixture
def vault(vault_root: Path) -> Vault:
    kb = vault_root / "ready" / "knowledge" / "Planning"
    kb.mkdir(parents=True)
    (kb / "Goals.md").write_text(GOALS, encoding="utf-8")
    (vault_root / "agents").mkdir()
    (vault_root / "agents" / f"{AGENT}.md").write_text(AGENT_FILE, encoding="utf-8")
    return Vault.open(vault_root)


@pytest.fixture
def fake() -> FakeCalendar:
    f = FakeCalendar()
    f.add("primary", "Dentist", "2026-11-24T09:00:00+01:00", "2026-11-24T10:00:00+01:00")
    return f


@pytest.fixture
def planner(vault: Vault, fake: FakeCalendar) -> Planner:
    clock = lambda: NOW  # noqa: E731
    cal = CalendarSync(vault, lambda: fake, "Europe/Vienna", clock=clock)
    cal.set_inputs([{"id": "primary", "label": "Privat"}])
    study = [
        {"name": "BWL", "progress": {"nextExam": "2026-12-01T08:00", "examInDays": 7.5,
                                      "minutesPerDay": 30, "readiness": 40}},
    ]  # fmt: skip
    return Planner(vault, "Europe/Vienna", cal, lambda: study, clock=clock)


def plan_events(fake: FakeCalendar, planner: Planner) -> list[dict[str, Any]]:
    target = planner.calendar.config()["target"]
    return [
        e
        for e in fake.items[target].values()
        if e.get("extendedProperties", {}).get("private", {}).get("lifeos_kind") == "plan"
    ]


# -- goals ----------------------------------------------------------------------------------


def test_goals_parse_and_render_roundtrip():
    goals, rules = g.parse(GOALS)
    assert [(x.name, x.amount, x.unit) for x in goals] == [
        ("Programmieren", 8.0, "hours"),
        ("Uni", None, "hours"),
        ("Sport", 6.0, "sessions"),
    ]
    assert "Mittagspause" in rules
    goals[0].amount = 10
    text = g.render(GOALS, goals, "- Nur noch eine Regel")
    assert "Einleitung bleibt." in text and "Bleibt auch." in text
    again, rules2 = g.parse(text)
    assert again[0].amount == 10 and again[1].auto and rules2 == "- Nur noch eine Regel"


def test_render_into_empty_file_uses_template():
    text = g.render("", [g.Goal("Lesen", 2, g.HOURS)], "- abends")
    goals, rules = g.parse(text)
    assert goals[0].name == "Lesen" and rules == "- abends"


def work_goals() -> list[g.Goal]:
    return [
        g.Goal("Sport", 6, g.SESSIONS),
        g.Goal("LifeOS", 20, g.PERCENT, group="Arbeit"),
        g.Goal("Arbeit", 30, g.HOURS),
        g.Goal("Uni", None, g.HOURS, group="Arbeit"),
        g.Goal("Bewerben", 60, g.PERCENT, group="Arbeit"),
        g.Goal("Portfolio", 20, g.PERCENT, group="Arbeit"),
    ]


def test_groups_split_percentages_of_what_fixed_members_leave():
    rows = {r["name"]: r for r in g.resolve(work_goals(), auto_hours=6)}
    assert rows["Arbeit"]["isGroup"] and rows["Arbeit"]["target"] == 30
    assert rows["Uni"]["target"] == 6  # auto
    # 24 h left for 20 / 60 / 20 %
    assert (rows["LifeOS"]["target"], rows["Bewerben"]["target"]) == (4.8, 14.4)
    assert rows["Arbeit"]["warnings"] == [] and rows["Sport"]["targetUnit"] == "sessions"
    order = [r["name"] for r in g.resolve(work_goals(), 6)]
    assert order == ["Sport", "Arbeit", "LifeOS", "Uni", "Bewerben", "Portfolio"]


def test_group_warnings_and_scaling():
    goals = work_goals()
    goals[4].amount = 100  # 140 %
    rows = {r["name"]: r for r in g.resolve(goals, auto_hours=40)}
    assert any("more than 30 h" in w for w in rows["Arbeit"]["warnings"])
    assert any("scaled down" in w for w in rows["Arbeit"]["warnings"])
    assert rows["LifeOS"]["target"] == 0  # nothing left after 40 h of study
    goals[4].amount = 10
    rows = {r["name"]: r for r in g.resolve(goals, auto_hours=0)}
    assert any("only 50 %" in w for w in rows["Arbeit"]["warnings"])


def test_groups_roundtrip_through_markdown():
    text = g.render(GOALS, work_goals(), "- r")
    assert "| Ziel | Gruppe | Menge | Einheit |" in text and "| LifeOS | Arbeit | 20 | % |" in text
    assert text.index("| Arbeit |") < text.index("| LifeOS |")  # members under their group
    again, _ = g.parse(text)
    assert {x.name: (x.group, x.unit) for x in again}["Uni"] == ("Arbeit", "hours")


def test_auto_study_hours_from_upcoming_exams():
    hours, exams = g.auto_study_hours(
        [
            {"name": "A", "progress": {"nextExam": "x", "examInDays": 5, "minutesPerDay": 40}},
            {"name": "B", "progress": {"nextExam": "y", "examInDays": -1, "minutesPerDay": 90}},
            {"name": "C", "progress": {}},
        ]
    )
    assert hours == 4.5  # 40 min × 7 = 280 min
    assert [e["subject"] for e in exams] == ["A"]


# -- free time and validation ----------------------------------------------------------------


def test_free_windows_skip_busy_and_short_gaps():
    d = date(2026, 11, 24)
    busy = [
        Busy(datetime(2026, 11, 24, 9, 0, tzinfo=TZ), datetime(2026, 11, 24, 10, 0, tzinfo=TZ), "a", "x"),  # noqa: E501
        Busy(datetime(2026, 11, 24, 10, 10, tzinfo=TZ), datetime(2026, 11, 24, 12, 0, tzinfo=TZ), "b", "x"),  # noqa: E501
    ]  # fmt: skip
    windows = [(f"{s:%H:%M}", f"{e:%H:%M}") for s, e in free_windows(d, busy, TZ)]
    assert windows == [("06:00", "09:00"), ("12:00", "23:00")]


def test_validate_rejects_clashes_past_and_overlaps():
    busy = [Busy(datetime(2026, 11, 24, 9, 0, tzinfo=TZ), datetime(2026, 11, 24, 10, 0, tzinfo=TZ), "Dentist", "x")]  # fmt: skip  # noqa: E501
    freeze = datetime(2026, 11, 23, 19, 0, tzinfo=TZ)
    blocks = [
        Block("1", "2026-11-24", "08:30", "09:30", "p", "P", "clash"),
        Block("2", "2026-11-23", "10:00", "11:00", "p", "P", "past"),
        Block("3", "2026-11-24", "10:00", "11:00", "p", "P", "ok"),
        Block("4", "2026-11-24", "10:30", "11:30", "p", "P", "overlap"),
        Block("5", "2026-11-24", "12:00", "11:00", "p", "P", "backwards"),
    ]
    ok, errors = validate(blocks, busy, [], TZ, freeze, date(2026, 11, 29))
    assert [b.title for b in ok] == ["ok"]
    assert len(errors) == 4 and any("Dentist" in e for e in errors)


# -- planner runs ----------------------------------------------------------------------------


def test_run_writes_valid_blocks_and_retries_rejected_ones(planner, fake, vault):
    wish = planner.journal.add_wish("2026-11-24", "Morgen erst ab 10", datetime.now(TZ))
    first = PlanResult(
        blocks=[block("2026-11-24", "08:30", "09:30")],
        summary="first",
    )
    fixed = PlanResult(
        blocks=[
            block("2026-11-24", "10:00", "11:30"),
            block("2026-11-24", "17:00", "17:45", goal="Sport"),
        ],
        wishes=[WishAnswer(id=wish["id"], done=True, how="Start um 10")],
        summary="Dienstag ab 10.",
    )
    llm = FakeLlm([first, fixed])
    outcome = planner.run(lambda agent: llm, LlmSettings(), "wish")
    assert outcome.status == "ok", outcome.message
    assert "<rejected>" in llm.prompts[1] and "Dentist" in llm.prompts[1]
    assert "BWL: exam 2026-12-01" in llm.prompts[0] and "Morgen erst ab 10" in llm.prompts[0]
    assert "free: 06:00–09:00, 10:00–23:00" in llm.prompts[0]  # Tuesday around the dentist

    events = plan_events(fake, planner)
    # a block is titled with its goal and has no text: what to do is the owner's to write
    assert sorted((e["summary"], e["description"]) for e in events) == [(A, ""), (B, "")]
    blocks = planner.plans.blocks()
    assert {b.category for b in blocks} == {"programmieren", "sport"}
    assert all(b.gid for b in blocks)
    assert planner.journal.wishes()[0]["status"] == "done"
    assert planner.plans.load()["summary"] == "Dienstag ab 10."


def test_second_run_moves_kept_blocks_and_deletes_dropped_ones(planner, fake):
    llm = FakeLlm([
        PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", A),
                           block("2026-11-25", "10:00", "11:00", B)], summary="1"),
    ])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    a, b = planner.plans.blocks()
    fake.calls.clear()
    llm2 = FakeLlm([
        PlanResult(blocks=[block("2026-11-24", "13:00", "14:00", A, id=a.id)], summary="2"),
    ])  # fmt: skip
    planner.run(lambda agent: llm2, LlmSettings())
    assert fake.calls == [f"patch {A}", f"delete {B}"]
    [kept] = planner.plans.blocks()
    assert kept.id == a.id and kept.start == "13:00" and kept.gid == a.gid


def test_plan_events_no_block_stands_for_are_removed(planner, fake):
    """A run cut off between writing to Google and saving leaves events behind."""
    a, b = _two_blocks(planner)
    target = planner.calendar.config()["target"]
    lost = Block("b-lost", "2026-11-25", "10:00", "11:00", "sport", B, B)
    gid = fake.insert_event(target, event_body(lost, TZ))["id"]
    mine = fake.insert_event(target, {  # an appointment the owner made by hand stays
        "summary": "Own", "start": {"dateTime": "2026-11-26T10:00:00+01:00"},
        "end": {"dateTime": "2026-11-26T11:00:00+01:00"},
    })["id"]  # fmt: skip
    again = [block("2026-11-24", "10:00", "11:00", A, id=a.id),
             block("2026-11-25", "10:00", "11:00", B, id=b.id)]  # fmt: skip
    out = planner.run(lambda agent: FakeLlm([PlanResult(blocks=again, summary="2")]), LlmSettings())
    assert out.status == "ok" and "-1)" in out.message
    assert gid not in fake.items[target] and mine in fake.items[target]
    assert {a.gid, b.gid} <= set(fake.items[target])


def test_owner_changes_in_google_win(planner, fake):
    llm = FakeLlm([
        PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", A),
                           block("2026-11-25", "10:00", "11:00", B)], summary="1"),
    ])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    a, b = planner.plans.blocks()
    target = planner.calendar.config()["target"]
    fake.items[target][a.gid]["start"] = {"dateTime": "2026-11-24T15:00:00+01:00"}
    fake.items[target][a.gid]["end"] = {"dateTime": "2026-11-24T16:00:00+01:00"}
    del fake.items[target][b.gid]

    llm2 = FakeLlm([PlanResult(blocks=[block("2026-11-24", "15:00", "16:00", A, id=a.id)],
                               summary="2")])  # fmt: skip
    planner.run(lambda agent: llm2, LlmSettings())
    assert f"moved by you: {A}" in llm2.prompts[0] and "removed by you" in llm2.prompts[0]
    by_id = {x.id: x for x in planner.plans.blocks()}
    assert by_id[a.id].start == "15:00" and by_id[b.id].status == REMOVED


def test_daily_limit_and_missing_agent(planner, vault):
    for _ in range(3):
        planner.run(lambda agent: FakeLlm([PlanResult(blocks=[], summary="")]), LlmSettings())
    assert planner.run(lambda agent: FakeLlm([]), LlmSettings()).status == "skipped"
    (vault.root / "agents" / f"{AGENT}.md").unlink()
    assert "no agents/" in planner.run(lambda agent: FakeLlm([]), LlmSettings()).message


def test_model_failure_keeps_the_queue(planner):
    planner.enqueue("wish")
    out = planner.run(lambda agent: FakeLlm([RuntimeError("boom")]), LlmSettings(), "wish")
    assert out.status == "error"
    assert [q["reason"] for q in planner.queue()] == ["wish"]


def test_targets_count_past_blocks(planner):
    planner.plans.save(
        [
            Block("1", "2026-11-23", "08:00", "10:00", "programming", "Programmieren", "a", status=DONE),  # noqa: E501
            Block("2", "2026-11-23", "10:00", "11:00", "programming", "Programmieren", "b", status=SKIPPED),  # noqa: E501
            Block("3", "2026-11-23", "17:00", "17:45", "sport", "Sport", "c"),
            Block("4", "2026-11-25", "08:00", "09:00", "programming", "Programmieren", "d"),
            Block("5", "2026-11-23", "11:00", "12:00", "programming", "Programmieren", "e"),
            Block("6", "2026-11-23", "12:00", "13:00", "programming", "Programmieren", "f", status=PARTIAL, minutes_done=30),  # noqa: E501
            Block("7", "2026-11-26", "08:00", "09:00", "programming", "Programmieren", "g", status=DONE),  # noqa: E501
            Block("8", "2026-11-26", "17:00", "17:45", "sport", "Sport", "h", status=DONE),
            Block("9", "2026-11-27", "17:00", "17:45", "sport", "Sport", "i"),
        ]
    )  # fmt: skip
    t = {x["name"]: x for x in planner.targets()}
    # only checked-off blocks are done (also one checked off ahead of its time); the past
    # block nobody checked off (5) counts nowhere and stays in "remaining"
    assert t["Programmieren"]["done"] == 3.5 and t["Programmieren"]["planned"] == 1
    assert t["Programmieren"]["remaining"] == 4.5
    assert t["Sport"]["done"] == 1 and t["Sport"]["planned"] == 1
    assert t["Uni"]["target"] == 3.5  # 30 min × 7


def test_calendar_change_queues_a_replan(planner, fake):
    planner.calendar.sync()
    assert planner.notice_calendar() is False  # first look only remembers
    planner.run(lambda agent: FakeLlm([PlanResult(blocks=[], summary="")]), LlmSettings())
    assert planner.notice_calendar() is False
    fake.add("primary", "New meeting", "2026-11-26T14:00:00+01:00", "2026-11-26T15:00:00+01:00")
    planner.calendar.sync()
    assert planner.notice_calendar() is True
    assert planner.due_from_queue() is None  # just planned: calendar changes wait


# -- journal ----------------------------------------------------------------------------------


def test_journal_roundtrip_is_readable_markdown(vault):
    j = Journal(vault)
    j.write(Entry("2026-11-23", mood=4, energy=2, complaints=["Headache", "Back pain"],
                  good="Viel geschafft", bad="Zu spät los", notes=""))  # fmt: skip
    text = j.entry_path("2026-11-23").read_text(encoding="utf-8")
    assert "beschwerden:\n- Headache\n- Back pain" in text and "## Gut\n\nViel geschafft" in text
    assert "Montag, 23.11.2026" in text
    e = j.read("2026-11-23")
    assert (e.mood, e.complaints, e.bad) == (4, ["Headache", "Back pain"], "Zu spät los")


def test_journal_reads_entries_with_the_scales_of_older_versions(vault):
    j = Journal(vault)
    path = j.entry_path("2026-11-20")
    path.parent.mkdir(parents=True)
    path.write_text(
        "---\ndatum: 2026-11-20\nstimmung: 3\nschlaf: 6.5\nschmerz: 4\nschmerz_ort: Knie\n"
        "---\n\n## Gut\n\nok\n",
        encoding="utf-8",
    )
    e = j.read("2026-11-20")
    assert (e.mood, e.complaints, e.good) == (3, [], "ok")


def test_complaint_options_come_from_the_agent_file(planner, vault):
    assert planner.complaint_options() == []
    path = vault.root / "agents" / f"{AGENT}.md"
    text = path.read_text(encoding="utf-8")
    text = text.replace("daily_limit: 3", "daily_limit: 3\ncomplaints: [Headache, Back pain]")
    path.write_text(text, encoding="utf-8")
    assert planner.complaint_options() == ["Headache", "Back pain"]


def test_journal_complaints_reach_the_planner(planner):
    planner.journal.write(Entry("2026-11-23", energy=2, complaints=["Headache"]))
    llm = FakeLlm([PlanResult(blocks=[], summary="")])
    planner.run(lambda agent: llm, LlmSettings())
    assert "- 2026-11-23: energy 2, complaints Headache" in llm.prompts[0]


# -- API ----------------------------------------------------------------------------------------


def test_planning_api(client, settings):
    root = settings.vault_root
    (root / "ready" / "knowledge" / "Planning").mkdir(parents=True, exist_ok=True)
    r = client.get("/api/planning/goals").json()
    assert r["goals"] == [] and r["revision"] is None
    saved = client.put("/api/planning/goals", json={
        "goals": [{"name": "Sport", "amount": 6, "unit": "sessions"},
                  {"name": "Uni", "amount": None}],
        "rules": "- Arbeit 8–17", "revision": None,
    }).json()  # fmt: skip
    assert [x["name"] for x in saved["goals"]] == ["Sport", "Uni"]
    assert saved["goals"][1]["auto"] is True
    assert (
        client.put("/api/planning/goals", json={"goals": [], "revision": None}).status_code == 409
    )

    # a group inside a group (or a circle) is refused: the shares would have no base
    nested = client.put("/api/planning/goals", json={
        "goals": [{"name": "Work", "group": "Code", "amount": 30},
                  {"name": "Code", "group": "Work", "amount": 30, "unit": "percent"}],
        "revision": saved["revision"],
    })  # fmt: skip
    assert nested.status_code == 400 and "cannot be inside" in nested.json()["detail"]

    day = client.put(
        "/api/planning/journal/2026-11-23",
        json={"mood": 4, "good": "ok", "complaints": ["Headache"]},
    ).json()
    assert day["mood"] == 4 and day["complaints"] == ["Headache"]
    assert client.put("/api/planning/journal/2026-11-23", json={"mood": 9}).status_code == 422

    wish = client.post("/api/planning/wishes", json={"day": "2026-11-24", "text": "frei"}).json()
    status = client.get("/api/planning/status").json()
    assert [q["reason"] for q in status["queue"]] == ["goals changed", "wish"]
    # no agents/calendar-planner.md in this vault: said in its own field, not only by limit 0
    assert status["configured"] is False and status["dailyLimit"] == 0
    view = client.get("/api/planning/day/2026-11-24").json()
    assert view["wishes"][0]["id"] == wish["id"] and view["blocks"] == []
    assert len(client.get("/api/planning/week").json()["days"]) == 7


def test_checkin_updates_block_and_appends_log(client, settings):
    vault = Vault.open(settings.vault_root)
    from lifeos.modules.planning.plan import PlanStore

    PlanStore(vault, settings.timezone).save(
        [Block("b1", "2026-11-23", "08:00", "09:00", "sport", "Sport", "Laufen")]
    )
    r = client.post("/api/planning/blocks/b1/status", json={"status": "partial", "minutes": 20})
    assert r.json()["status"] == "partial" and r.json()["minutes_done"] == 20
    assert (
        client.post("/api/planning/blocks/nope/status", json={"status": "done"}).status_code == 404
    )
    logs = list((settings.vault_root / "ready/knowledge/Planning/Log").glob("*.jsonl"))
    line = json.loads(logs[0].read_text(encoding="utf-8").splitlines()[0])
    assert line["block"] == "b1" and line["minutes"] == 20
    stored = json.loads((settings.vault_root / PLAN_FILE).read_text(encoding="utf-8"))
    assert stored["blocks"][0]["status"] == "partial"
    assert not (settings.vault_root / QUEUE_FILE).exists()


def test_planner_sees_groups_and_never_plans_the_group_itself(planner, vault):
    path = vault.resolve("ready/knowledge/Planning/Goals.md")
    path.write_text(g.render("", work_goals(), "- r"), encoding="utf-8")
    llm = FakeLlm([
        PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", goal="Arbeit"),
                           block("2026-11-24", "11:00", "12:00", goal="LifeOS")],
                   summary="s"),
    ])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    assert "- GROUP Arbeit (priority mittel): 30 h/week" in llm.prompts[0]
    assert "  - LifeOS (priority mittel): " in llm.prompts[0]
    by_start = {b.start: b for b in planner.plans.blocks()}
    assert by_start["10:00"].goal == "" and by_start["11:00"].title == "LifeOS"
    t = {x["name"]: x for x in planner.targets()}
    assert t["Arbeit"]["planned"] == 1  # members count for their group


def test_saving_twice_does_not_add_blank_lines():
    goals, rules = g.parse(GOALS)
    once = g.render(GOALS, goals, rules)
    assert g.render(once, goals, rules) == once
    assert "## Regeln\n\n- Arbeit" in once


def test_status_reports_the_daily_limit(planner):
    assert planner.limits() == {
        "configured": True,
        "runsToday": 0,
        "dailyLimit": 3,
        "limitReached": False,
    }
    for _ in range(3):
        planner.run(lambda agent: FakeLlm([PlanResult(blocks=[], summary="")]), LlmSettings())
    planner.enqueue("wish")
    assert planner.limits()["limitReached"] is True
    assert planner.run(lambda agent: FakeLlm([]), LlmSettings()).status == "skipped"
    assert [q["reason"] for q in planner.queue()] == ["wish"]  # waits for tomorrow


def test_status_tells_a_missing_agent_file_from_a_paused_planner(planner, vault):
    path = vault.root / "agents" / f"{AGENT}.md"
    text = path.read_text(encoding="utf-8").replace("daily_limit: 3", "daily_limit: 0")
    path.write_text(text, encoding="utf-8")
    paused = planner.limits()  # the owner paused the planner: the file is there
    assert paused["configured"] is True and paused["dailyLimit"] == 0
    assert paused["limitReached"] is True
    path.unlink()
    missing = planner.limits()
    assert missing["configured"] is False and missing["dailyLimit"] == 0


def test_running_marker_exists_only_during_a_run(planner):
    seen = []

    class Watching(FakeLlm):
        def parse(self, system, prompt, schema, effort, images=None):
            seen.append(planner.running())
            return super().parse(system, prompt, schema, effort, images)

    planner.run(lambda agent: Watching([PlanResult(blocks=[], summary="")]), LlmSettings(), "wish")
    assert seen[0]["reason"] == "wish" and planner.running() is None
    planner.run(lambda agent: FakeLlm([RuntimeError("boom")]), LlmSettings(), "wish")
    assert planner.running() is None


def _two_blocks(planner):
    llm = FakeLlm([
        PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", A),
                           block("2026-11-25", "10:00", "11:00", B)], summary="1"),
    ])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    return planner.plans.blocks()


def test_google_description_is_exactly_the_block_text(planner, fake):
    a, _ = _two_blocks(planner)
    target = planner.calendar.config()["target"]
    assert fake.items[target][a.gid]["description"] == ""
    planner.plans.edit(a.id, None, "Kapitel 3")
    fake.patch_event(target, a.gid, {"description": "Kapitel 3"})  # as the API does
    llm = FakeLlm([PlanResult(blocks=[block("2026-11-24", "13:00", "14:00", A, id=a.id)],
                              summary="2")])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    assert fake.items[target][a.gid]["description"] == "Kapitel 3"


def test_titles_always_lead_with_the_goal():
    assert titled("Sport", "") == "Sport" and titled("Sport", "sport") == "Sport"
    assert titled("Sport", "Laufen") == "Sport: Laufen"
    assert titled("Sport", "Sport: Laufen") == "Sport: Laufen"  # never twice
    assert titled("Sport", "sport:Laufen ") == "Sport: Laufen"
    assert titled("", "Mittag") == "Mittag" and titled("", "") == "Pause"


def test_a_block_without_the_owners_text_falls_back_to_its_goal(planner, fake):
    """Blocks older versions filled with the model's own title and text are reset."""
    a, _ = _two_blocks(planner)
    blocks = planner.plans.blocks()
    for b in blocks:
        if b.id == a.id:
            b.title, b.reason = "Krafttraining Oberkörper 40 min", "weil Montag frei ist"
    planner.plans.save(blocks)
    llm = FakeLlm([PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", A, id=a.id)],
                              summary="2")])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    target = planner.calendar.config()["target"]
    event = fake.items[target][a.gid]
    assert (event["summary"], event["description"]) == (A, "")


def test_owner_edit_is_written_to_google_and_kept_by_the_planner(planner, fake, client):
    a, _ = _two_blocks(planner)
    own, _ = planner.plans.edit(a.id, "Kalender-Tab bauen", "Wochenansicht einspaltig")
    assert own.title == f"{A}: Kalender-Tab bauen"  # the goal stays in front
    target = planner.calendar.config()["target"]  # like the API: Google gets it right away
    fake.patch_event(target, a.gid, {"summary": own.title,
                                     "description": "Wochenansicht einspaltig"})  # fmt: skip
    edited = {b.id: b for b in planner.plans.blocks()}[a.id]
    assert edited.edited and edited.reason == "Wochenansicht einspaltig"
    llm = FakeLlm([
        PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", id=a.id)],
                   summary="2"),
    ])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    assert "SET BY THE OWNER" in llm.prompts[0] and "Wochenansicht einspaltig" in llm.prompts[0]
    kept = {b.id: b for b in planner.plans.blocks()}[a.id]
    assert (kept.title, kept.reason) == (own.title, "Wochenansicht einspaltig")
    target = planner.calendar.config()["target"]
    assert fake.items[target][a.gid]["summary"] == f"{A}: Kalender-Tab bauen"


def test_owner_block_survives_when_the_model_drops_it(planner):
    a, b = _two_blocks(planner)
    planner.plans.edit(b.id, None, "mein Plan")
    llm = FakeLlm([PlanResult(blocks=[block("2026-11-24", "10:00", "11:00", A, id=a.id)],
                              summary="2")])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings())
    assert b.id in {x.id for x in planner.plans.blocks()}


def test_edits_in_google_are_adopted_but_old_footers_are_not_edits(planner, fake):
    a, b = _two_blocks(planner)
    target = planner.calendar.config()["target"]
    fake.items[target][a.gid]["description"] = "Goal: Programmieren\nPlanned by LifeOS – x"
    fake.items[target][b.gid]["description"] = "Kapitel 3 lesen"
    fake.items[target][b.gid]["summary"] = "Laufen"  # typed over the goal in Google
    planner.calendar.sync()
    store = planner.calendar.store()
    changes = planner.plans.reconcile(store["plans"], store["window"], store["synced_at"])
    by_id = {x.id: x for x in planner.plans.blocks()}
    assert not by_id[a.id].edited
    assert by_id[b.id].edited and by_id[b.id].reason == "Kapitel 3 lesen"
    assert by_id[b.id].title == f"{B}: Laufen"  # the goal is put back in front
    assert changes == [f"edited by you: {B}: Laufen"]


def test_a_sync_older_than_the_last_change_is_ignored(planner, fake):
    a, _ = _two_blocks(planner)
    target = planner.calendar.config()["target"]
    del fake.items[target][a.gid]
    store = planner.calendar.store() | {"plans": [], "synced_at": "2000-01-01T00:00:00+01:00"}
    assert planner.plans.reconcile(store["plans"], store["window"], store["synced_at"]) == []


def test_edit_block_api(client, settings):
    from lifeos.modules.planning.plan import PlanStore

    PlanStore(Vault.open(settings.vault_root), settings.timezone).save(
        [Block("b1", "2026-11-24", "08:00", "09:00", "lifeos", "LifeOS", "Alt", "alt")]
    )
    r = client.patch("/api/planning/blocks/b1", json={"title": "Neu", "description": "Plan"})
    assert r.status_code == 200 and r.json()["edited"] is True
    assert (r.json()["title"], r.json()["reason"]) == ("LifeOS: Neu", "Plan")
    r = client.patch("/api/planning/blocks/b1", json={"title": ""})  # only the goal again
    assert (r.json()["title"], r.json()["reason"]) == ("LifeOS", "Plan")
    assert client.patch("/api/planning/blocks/x", json={"title": "y"}).status_code == 404
    # saving the same title and text again is no edit, and a wrong time or goal is refused
    bad = [{"start": "10:00"}, {"end": "25:00"}, {"goal": "Nope"}]
    assert [client.patch("/api/planning/blocks/b1", json=j).status_code for j in bad] == [
        400,
        422,
        400,
    ]


def test_the_owner_changes_time_and_goal_of_a_block(planner, fake):
    from lifeos.modules.planning import planner as planner_mod

    a, b = _two_blocks(planner)  # a: Programmieren Tue 10–11, b: Sport Wed 10–11
    target = planner.calendar.config()["target"]
    goals = planner.plannable_goals()
    assert set(goals) == {"Programmieren", "Uni", "Sport"}

    # a new time, even one that overlaps another block: kept as it is, and pinned
    moved, changes = planner.plans.edit(a.id, start="10:30", end="12:00")
    assert (moved.start, moved.end, moved.pinned, moved.edited) == ("10:30", "12:00", True, False)
    assert changes == [f"time changed by you: {A} 2026-11-24 10:00–11:00 → 10:30–12:00"]

    # another goal: title and colour follow, the owner's part of the title stays
    planner.plans.edit(b.id, "Intervalle", None)
    changed, changes = planner.plans.edit(b.id, goal=("Uni", goals["Uni"]))
    assert (changed.goal, changed.title, changed.category) == ("Uni", "Uni: Intervalle", "uni")
    assert changed.pinned and changes == [f"goal changed by you: 2026-11-25 10:00 {B} → Uni"]
    assert planner.plans.edit(b.id, "Intervalle", None)[1] == []  # nothing new

    # the week counts the block for its new goal
    targets = {t["name"]: t for t in planner.targets()}
    assert targets["Uni"]["planned"] == 1 and targets["Sport"]["planned"] == 0

    # the next run sees the changes, plans around both blocks and then forgets the list
    planner.enqueue(planner_mod.OWNER_EDITED)
    assert planner.due_from_queue() is None  # waits until the owner has finished
    planner._clock = lambda: NOW + planner_mod.OWNER_QUIET
    assert planner.due_from_queue() == planner_mod.OWNER_EDITED
    planner._clock = lambda: NOW
    for block_, gid in ((moved, a.gid), (changed, b.gid)):  # as the API does
        fake.patch_event(target, gid, event_body(block_, TZ))
    llm = FakeLlm([PlanResult(blocks=[], summary="2")])
    planner.run(lambda agent: llm, LlmSettings(), planner_mod.OWNER_EDITED)
    assert "goal changed by you: 2026-11-25 10:00 Sport → Uni" in llm.prompts[0]
    assert "fixed block (time set by the owner) 10:30–12:00 Programmieren" in llm.prompts[0]
    after = {x.id: x for x in planner.plans.blocks()}
    assert (after[a.id].start, after[b.id].goal) == ("10:30", "Uni")
    assert planner.plans.owner_changes() == []
    assert fake.items[target][b.gid]["summary"] == "Uni: Intervalle"


def test_edit_time_and_goal_api(client, settings):
    from lifeos.modules.planning.plan import PlanStore

    root = settings.vault_root
    (root / "ready" / "knowledge" / "Planning").mkdir(parents=True, exist_ok=True)
    (root / "ready" / "knowledge" / "Planning" / "Goals.md").write_text(GOALS, encoding="utf-8")
    PlanStore(Vault.open(root), settings.timezone).save(
        [Block("b1", "2026-11-24", "08:00", "09:00", "sport", "Sport", "Sport")]
    )
    r = client.patch(
        "/api/planning/blocks/b1", json={"start": "09:15", "end": "10:00", "goal": "Uni"}
    ).json()
    assert (r["start"], r["end"], r["goal"], r["title"]) == ("09:15", "10:00", "Uni", "Uni")
    assert r["pinned"] is True and r["edited"] is False and r["minutes"] == 45
    queue = client.get("/api/planning/status").json()["queue"]
    assert [q["reason"] for q in queue] == ["changed by you on the plan page"]
    pause = client.patch("/api/planning/blocks/b1", json={"goal": ""}).json()
    assert (pause["goal"], pause["title"], pause["category"]) == ("", "Pause", "pause")


def test_week_goals_for_a_past_week(client):
    past = client.get("/api/planning/week?start=2026-11-02").json()
    assert past["start"] == "2026-11-02" and isinstance(past["goals"], list)


def test_a_run_cut_off_by_a_restart_is_queued_again(planner, vault):
    from lifeos.modules.planning.planner import RUNNING_FILE

    marker = vault.resolve(RUNNING_FILE)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{"since": "2026-11-23T18:00:00+01:00", "reason": "calendar changed"}')
    assert planner.recover() == "calendar changed"
    assert planner.running() is None
    assert [q["reason"] for q in planner.queue()] == ["calendar changed"]
    assert planner.recover() is None


# -- day notes, moved blocks, appointment notes ------------------------------------------------


def _thread_descriptions(planner, fake) -> dict[str, str]:
    target = planner.calendar.config()["target"]
    out = {}
    for e in fake.items[target].values():
        private = e.get("extendedProperties", {}).get("private", {})
        if private.get("lifeos_kind") == "thread":
            out[private["lifeos_id"]] = e["description"]
    return out


def _write_note(planner, fake, day: str, text: str) -> None:
    target = planner.calendar.config()["target"]
    for e in fake.items[target].values():
        if e.get("extendedProperties", {}).get("private", {}).get("lifeos_id") == f"thread-{day}":
            e["description"] = f"{text}\n\n——— Planner ———\n"


def test_a_day_note_is_planned_right_away_and_answered_in_the_calendar(planner, fake):
    from lifeos.modules.planning.planner import DAY_NOTE, DayNote

    planner.calendar.sync()
    planner.notice_calendar()
    planner.run(lambda agent: FakeLlm([PlanResult(blocks=[], summary="")]), LlmSettings())
    _write_note(planner, fake, "2026-11-24", "Morgen unterwegs, nur Sport.")
    planner.calendar.sync()
    assert planner.notice_calendar() is True
    assert planner.due_from_queue() == DAY_NOTE  # no 30-minute pause for notes
    result = PlanResult(
        blocks=[block("2026-11-24", "17:00", "17:45", goal="Sport")],
        day_notes=[
            DayNote(date="2026-11-24", text="Nur Laufen geplant."),
            DayNote(date="2026-11-25", text="Arbeit von Di hierher."),
        ],
        summary="s",
    )
    llm = FakeLlm([result])
    planner.run(lambda agent: llm, LlmSettings(), DAY_NOTE)
    assert "- Tue 2026-11-24 NEW: the owner wrote: Morgen unterwegs, nur Sport." in llm.prompts[0]
    by_day = _thread_descriptions(planner, fake)
    assert by_day["thread-2026-11-24"].startswith("Morgen unterwegs, nur Sport.")
    assert "Nur Laufen geplant." in by_day["thread-2026-11-24"]
    assert "Arbeit von Di hierher." in by_day["thread-2026-11-25"]
    # answered: the next run does not see it as new, and nothing is queued again
    planner.calendar.sync()
    assert planner.notice_calendar() is False
    llm2 = FakeLlm([PlanResult(blocks=[], summary="")])
    planner.run(lambda agent: llm2, LlmSettings())
    assert "2026-11-24: the owner wrote" in llm2.prompts[0] and "NEW" not in llm2.prompts[0]


def test_a_block_moved_in_google_keeps_its_time_and_replans_after_a_quiet_time(planner, fake):
    from lifeos.modules.planning import planner as planner_mod

    a, b = _two_blocks(planner)
    target = planner.calendar.config()["target"]
    fake.items[target][a.gid]["start"] = {"dateTime": "2026-11-25T10:00:00+01:00"}
    fake.items[target][a.gid]["end"] = {"dateTime": "2026-11-25T11:00:00+01:00"}
    planner.calendar.sync()
    store = planner.calendar.store()
    changes = planner.plans.reconcile(store["plans"], store["window"], store["synced_at"])
    assert changes[0].startswith("moved by you")
    moved = {x.id: x for x in planner.plans.blocks()}[a.id]
    assert moved.pinned and moved.date == "2026-11-25"

    planner.enqueue(planner_mod.OWNER_CHANGED)
    assert planner.due_from_queue() is None  # waits until the owner stopped moving
    planner._clock = lambda: NOW + planner_mod.OWNER_QUIET
    assert planner.due_from_queue() == planner_mod.OWNER_CHANGED
    planner._clock = lambda: NOW

    # the model may not move it; B (now clashing) has to go elsewhere
    llm = FakeLlm(
        [
            PlanResult(
                blocks=[
                    block("2026-11-24", "10:00", "11:00", A, id=a.id),
                    block("2026-11-25", "10:00", "11:00", B, id=b.id),
                ],
                summary="1",
            ),
            PlanResult(blocks=[block("2026-11-25", "13:00", "14:00", B, id=b.id)], summary="2"),
        ]
    )
    planner.run(lambda agent: llm, LlmSettings())
    assert f"fixed block (time set by the owner) 10:00–11:00 {A}" in llm.prompts[0]
    after = {x.id: x for x in planner.plans.blocks()}
    assert (after[a.id].date, after[a.id].start) == ("2026-11-25", "10:00")
    assert after[b.id].start == "13:00"


def test_appointment_and_all_day_notes_reach_the_planner(planner, fake):
    fake.add(
        "primary",
        "Reise",
        "2026-11-26T08:00:00+01:00",
        "2026-11-26T09:00:00+01:00",
        description="Zug, <b>Laptop</b> dabei",
    )
    fake.items["primary"]["allday"] = {
        "id": "allday",
        "summary": "Unterwegs",
        "description": "nur Sport",
        "start": {"date": "2026-11-27"},
        "end": {"date": "2026-11-28"},
    }
    llm = FakeLlm([PlanResult(blocks=[], summary="")])
    planner.run(lambda agent: llm, LlmSettings())
    assert "Reise [Privat] — note: Zug, Laptop dabei" in llm.prompts[0]
    assert "- all day: Unterwegs — note: nur Sport" in llm.prompts[0]


# -- notes written in the app ---------------------------------------------------------------


def test_a_note_saved_in_the_app_waits_for_plan_again(planner, fake):
    planner.calendar.sync()
    planner.notice_calendar()
    planner.run(lambda agent: FakeLlm([PlanResult(blocks=[], summary="")]), LlmSettings())
    written, current = planner.write_note("2026-11-25", "Mittwoch erst ab 10.", base="")
    assert written and current == "Mittwoch erst ab 10."
    assert _thread_descriptions(planner, fake)["thread-2026-11-25"].startswith(
        "Mittwoch erst ab 10."
    )
    # the sync sees the new note but must not start a run for it
    planner.calendar.sync()
    assert planner.notice_calendar() is False and planner.queue() == []
    assert planner.pending_notes() == ["2026-11-25"]
    # "plan again" answers it
    from lifeos.modules.planning.planner import DayNote

    llm = FakeLlm([PlanResult(blocks=[], day_notes=[DayNote(date="2026-11-25", text="Ok.")],
                              summary="")])  # fmt: skip
    planner.run(lambda agent: llm, LlmSettings(), "plan again")
    assert "- Wed 2026-11-25 NEW: the owner wrote: Mittwoch erst ab 10." in llm.prompts[0]
    assert planner.pending_notes() == []
    thread = next(t for t in planner.calendar.store()["threads"] if t["date"] == "2026-11-25")
    assert thread["planner"].endswith("Ok.")  # shown in the app before the next sync


def test_a_note_changed_on_the_phone_meanwhile_is_not_overwritten(planner, fake):
    planner.calendar.sync()
    _write_note(planner, fake, "2026-11-25", "Vom Handy")
    written, current = planner.write_note("2026-11-25", "Aus der App", base="")
    assert not written and current == "Vom Handy"
    assert _thread_descriptions(planner, fake)["thread-2026-11-25"].startswith("Vom Handy")


def test_note_api(client, settings):
    # without Google there is no planner entry for the day
    r = client.put("/api/planning/notes/2026-11-25", json={"text": "x", "base": ""})
    assert r.status_code in (400, 404)
    view = client.get("/api/planning/day/2026-11-25").json()
    assert view["thread"] is None
    assert client.get("/api/planning/status").json()["pendingNotes"] == []


# -- university tasks in the blocks of the university goal --------------------------------------

TASKS = [
    {"title": "Essay", "course": "BWL", "start": "2026-11-20", "due": "2026-11-30",
     "started": False},
    {"title": "Exam", "course": "Recht", "start": "", "due": "2026-11-26", "started": True},
    {"title": "Later", "course": "IT", "start": "2026-11-27", "due": "2026-12-10",
     "started": False},
    {"title": "No dates", "course": "", "start": "", "due": "", "started": False},
]  # fmt: skip


def test_task_list_holds_what_runs_on_that_day():
    assert task_list(TASKS, "2026-11-24") == "- Exam (Recht, 26.11.)\n- Essay (BWL, 30.11.)"
    # the exam is over, the later task has started
    assert task_list(TASKS, "2026-11-28") == "- Essay (BWL, 30.11.)\n- Later (IT, 10.12.)"
    assert task_list([], "2026-11-24") == ""


def _university(vault, planner, tasks):
    path = vault.root / "agents" / f"{AGENT}.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("daily_limit: 3", "daily_limit: 3\nuniversity_goal: Uni"),
                    encoding="utf-8")  # fmt: skip
    planner.university_tasks = tasks


def test_university_blocks_list_the_running_tasks_until_the_owner_trims_them(planner, fake, vault):
    _university(vault, planner, lambda: TASKS)
    plan = [block("2026-11-24", "10:00", "11:00", "Uni"), block("2026-11-24", "13:00", "14:00", A)]
    planner.run(lambda agent: FakeLlm([PlanResult(blocks=plan, summary="1")]), LlmSettings())
    uni, other = planner.plans.blocks()
    assert uni.title == "Uni" and uni.reason == "- Exam (Recht, 26.11.)\n- Essay (BWL, 30.11.)"
    assert not uni.edited and other.reason == ""
    target = planner.calendar.config()["target"]
    assert fake.items[target][uni.gid]["description"] == uni.reason
    # written to Google and read back, the list is not taken for an edit of the owner
    planner.calendar.sync()
    store = planner.calendar.store()
    assert planner.plans.reconcile(store["plans"], store["window"], store["synced_at"]) == []

    # the owner deletes a line in Google: the block is theirs and stays as it is
    fake.items[target][uni.gid]["description"] = "- Essay (BWL, 30.11.)"
    again = [block("2026-11-24", "10:00", "11:00", "Uni", id=uni.id)]
    planner.run(lambda agent: FakeLlm([PlanResult(blocks=again, summary="2")]), LlmSettings())
    kept = {b.id: b for b in planner.plans.blocks()}[uni.id]
    assert kept.edited and kept.reason == "- Essay (BWL, 30.11.)"


def test_a_board_that_cannot_be_read_does_not_stop_the_plan(planner, vault):
    def broken():
        raise RuntimeError("no network")

    _university(vault, planner, broken)
    plan = [block("2026-11-24", "10:00", "11:00", "Uni")]
    out = planner.run(lambda agent: FakeLlm([PlanResult(blocks=plan, summary="1")]), LlmSettings())
    assert out.status == "ok" and planner.plans.blocks()[0].reason == ""


def test_a_rule_is_proposed_once_and_shown_to_the_planner_afterwards(planner):
    rule = RuleProposal(rule="Keine eigenen Pause-Blöcke einplanen.", why="sechsmal gelöscht")
    same = RuleProposal(rule="keine eigenen Pause-Blöcke einplanen", why="wieder gelöscht")
    new = RuleProposal(rule="Höchstens ein Uni-Block pro Tag.", why="dreimal gelöscht")
    first = planner.run(
        lambda agent: FakeLlm([PlanResult(blocks=[], summary="", rule_proposals=[rule])]),
        LlmSettings(),
    )
    assert [p["rule"] for p in first.proposals] == [rule.rule]
    llm = FakeLlm([PlanResult(blocks=[], summary="", rule_proposals=[same, new])])
    second = planner.run(lambda agent: llm, LlmSettings(), "wish")
    assert "Keine eigenen Pause-Blöcke einplanen." in llm.prompts[0].split("<proposed_rules>")[1]
    assert [p["rule"] for p in second.proposals] == [new.rule]
