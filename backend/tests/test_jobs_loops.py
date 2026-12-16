"""The two learning loops: recommendations with the owner's decisions, and the profiles
against what the postings ask for."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_career_matcher import FakeLlm, verdict
from test_career_prefilter import DATA, OVERVIEW, PERSONAL, QA, VIENNA, posting

from lifeos.agents.llm import LlmSettings, Usage
from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import MASTER_FILE, PERSONAL_FILE
from lifeos.modules.career import reality
from lifeos.modules.career.dashboard import build_dashboard
from lifeos.modules.career.matcher import (
    AGENT,
    Matcher,
    Plan,
    Requirement,
    Requirements,
    Screening,
    ScreenItem,
)
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.career.router import CareerService
from lifeos.modules.career.router import build_router as career_router
from lifeos.modules.jobsearch.decisions import (
    WISHES_FILE,
    Decisions,
)
from lifeos.modules.jobsearch.model import Location
from lifeos.modules.jobsearch.router import build_router
from lifeos.modules.jobsearch.store import JobStore

NOW = datetime(2026, 11, 30, 9, tzinfo=UTC)

AGENT_FILE = f"""---
name: {AGENT}
title: Job matcher
runner: job
assessments_per_day: 5
screen_per_day: 10
suggestions_per_day: 3
sample_slots: 1
manual_limit: 5
models:
  screen: cheap-model
---

Be honest.
"""


def other(pid: str, title: str, skills: list[str], source: str = "board") -> Any:
    return posting(pid, title, skills).model_copy(
        update={"source": source, "company": f"{source} Co {pid}"}
    )


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    root = tmp_path / "vault"
    for rel, text in {
        f"{PROFILES_DIR}/data/Profile.md": DATA,
        f"{PROFILES_DIR}/qa/Profile.md": QA,
        OVERVIEW_FILE: OVERVIEW,
        PERSONAL_FILE: PERSONAL,
        MASTER_FILE: "positions: []\n",
        WISHES_FILE: "# Wishes\n\n- Near Home A.\n",
        f"agents/{AGENT}.md": AGENT_FILE,
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return Vault.open(root)


@pytest.fixture
def store(vault: Vault) -> JobStore:
    s = JobStore(vault)
    s.add([
        posting("a1", "Data Engineer", ["SQL", "Python", "Spark"]),
        posting("a2", "Senior Data Engineer", ["SQL", "Python"]),
        posting("a3", "Analytics Engineer", ["SQL"]),
        posting("a4", "Data Engineer Platform", ["SQL", "Python", "Airflow"]),
        posting("a5", "Office Clerk", ["SQL", "Python"]),  # fit under the pass mark
        posting("b2", "QA Engineer", ["Playwright"], locs=[VIENNA]),  # out of reach
        other("z1", "Analytics Engineer", ["SQL", "Python"]),
        other("z2", "Data Engineer", ["SQL"]),
    ])  # fmt: skip
    return s


def matcher(vault: Vault, store: JobStore) -> Matcher:
    return Matcher(vault, store, FitIndex(vault, store), "UTC", clock=lambda: NOW)


class Models:
    """Hands out one fake model per model name and records what each was asked."""

    def __init__(self, main: list[Any], cheap: list[Any] | None = None) -> None:
        self.main = FakeLlm(main)
        self.cheap = FakeLlm(cheap or [])

    def __call__(self, agent: Any) -> FakeLlm:
        return self.cheap if agent.model == "cheap-model" else self.main


def screening(scores: dict[int, int]) -> Screening:
    return Screening(items=[ScreenItem(n=n, score=s, note=f"note {n}") for n, s in scores.items()])


# -- the agent file -----------------------------------------------------------------------------


def test_plan_reads_the_numbers_of_the_day() -> None:
    plan = Plan.of({"assessments_per_day": 20, "screen_per_day": 60, "suggestions_per_day": 7,
                    "sample_slots": 2, "pass_fit": {"flat": 25}})  # fmt: skip
    assert (plan.assessments, plan.screen, plan.suggestions, plan.sample_slots()) == (20, 60, 7, 2)
    assert plan.pass_mark("flat") == 25 and plan.pass_mark("near-a") == 35
    old = Plan.of({"daily_quota": {"devjobs": 10, "board": 15}, "sample_slots": 30})
    assert old.assessments == 25 and old.sample_slots() == 12  # at most half
    assert Plan.of({}).suggestions == 7


# -- places per scenario --------------------------------------------------------------------------

CITY = Location(city="Wien", region="Wien", lat=48.21, lon=16.37)


def city(pid: str, title: str, skills: list[str]) -> Any:
    return other(pid, title, skills).model_copy(update={"locations": [CITY]})


def test_every_stage_splits_its_places_by_the_scenarios_shares(vault, store) -> None:
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"]),
               city("c2", "Senior Data Engineer", ["SQL", "Python", "Airflow"]),
               city("c3", "Data Engineer Platform", ["SQL", "Python"])])  # fmt: skip
    m = matcher(vault, store)
    models = Models(
        [verdict("apply", 90 - n) for n in range(5)],
        [screening({1: 20, 2: 30, 3: 90, 4: 80, 5: 50, 6: 10}), screening({1: 60, 2: 70, 3: 10})],
    )
    events = m.run(models, LlmSettings(), per_tick=5)
    # the prescreen: near-a (share 50) first, both sources in one batch; then the city
    assert events[:2] == ["prescreened 6 of near-a", "prescreened 3 of flat"]
    assert "All postings lie in the same living scenario" in models.cheap.systems[0]
    assessed = [e for e in events if e.startswith("assessed")]
    # 4 regular places, 50 : 30 between the two scenarios with candidates → 3 : 1 (the tie of
    # the remainders goes to the first); the city's best is c2 (screen 70), although the near
    # postings score higher: it never competes with them
    status = m.status()
    samples = status["samplesByScenario"]
    assert sum(samples.values()) == 1
    regular = {k: n - samples.get(k, 0) for k, n in status["autoByScenario"].items()}
    assert regular == {"near-a": 3, "flat": 1}
    assert "assessed board:c2 (auto)" in assessed and "assessed devjobs:a2 (auto)" in assessed
    assert status["autoBySource"]["devjobs"] + status["autoBySource"]["board"] == 5
    # suggestions: 3 places, 50 : 30 → 2 near, 1 city
    suggested = [e for e in events if e.startswith("suggested")]
    assert len(suggested) == 3 and sum("(flat)" in e for e in suggested) == 1
    assert m.run(models, LlmSettings()) == []  # the day is full


def test_a_scenario_without_candidates_hands_its_places_on(vault, store) -> None:
    m = matcher(vault, store)  # only near-a has postings
    models = Models([verdict() for _ in range(8)], [screening(dict.fromkeys(range(1, 7), 50))])
    events = m.run(models, LlmSettings(), per_tick=8)
    assessed = [e for e in events if e.startswith("assessed")]
    assert len(assessed) == 5 and m.status()["autoByScenario"] == {"near-a": 5}


def test_new_inputs_ask_for_a_new_prescreen(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    plan = m.plan()
    assert plan is not None
    m.fit.refresh(5)
    version = m.version()
    assert len(m.groups(plan, version)["near-a"].unscreened) == 6
    store.save_screen("devjobs:a1", 80, "good", version)
    assert m.ranked("near-a", plan, version) == ["devjobs:a1"]
    vault.resolve(WISHES_FILE).write_text("# Wishes\n\n- Only remote.\n", encoding="utf-8")
    assert m.version() != version and m.ranked("near-a", plan) == []


# -- decisions --------------------------------------------------------------------------------


def api(vault: Vault, store: JobStore, m: Matcher) -> TestClient:
    app = FastAPI()
    decisions = Decisions(vault)
    app.include_router(build_router(store, "UTC", m.fit, m, None, decisions))
    app.include_router(career_router(CareerService(vault, jobs=store, matcher=m,
                                                   decisions=decisions)))  # fmt: skip
    return TestClient(app)


def m_agent(vault: Vault) -> Any:
    from lifeos.agents.config import load_config

    return load_config(vault).agents[AGENT]


def test_suggestions_are_listed_per_scenario_and_leave_with_an_application(vault, store) -> None:
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"])])
    m = matcher(vault, store)
    m.fit.refresh(5)
    agent = m_agent(vault)
    for key, rec, fit in (("devjobs:a1", "apply", 80), ("devjobs:a2", "maybe", 70),
                          ("devjobs:a3", "no", 20), ("board:c1", "maybe", 40)):  # fmt: skip
        m.assess(key, agent, FakeLlm([verdict(rec, fit)]), LlmSettings(), kind="auto")
    plan = m.plan()
    assert plan is not None
    events = m.suggest(plan)
    # 3 places, 50 : 30 → 2 near-a, 1 flat; the "no" is never suggested
    assert sorted(events) == ["suggested board:c1 (flat)", "suggested devjobs:a1 (near-a)",
                              "suggested devjobs:a2 (near-a)"]  # fmt: skip
    assert m.suggest(plan) == []  # today's places are used
    client = api(vault, store, m)
    body = client.get("/api/jobsearch/suggestions").json()
    assert [c["key"] for c in body["open"]] == ["devjobs:a1", "devjobs:a2", "board:c1"]
    assert body["open"][2]["suggestion"]["scenarioLabel"] == "Flat"
    shares = {p["key"]: p for p in body["scenarios"]}
    assert shares["near-a"]["suggestedToday"] == 2 and shares["flat"]["weekShare"] == 33.3
    # an application takes it off the list; one from the catalogue says where it got stuck
    store.mark("devjobs:a1", application="https://example.org/ticket/1")
    store.mark("devjobs:a4", application="https://example.org/ticket/2")
    body = client.get("/api/jobsearch/suggestions").json()
    assert [c["key"] for c in body["open"]] == ["devjobs:a2", "board:c1"]
    applied = {c["key"]: c for c in body["applied"]}
    assert applied["devjobs:a1"]["suggestion"]["scenario"] == "near-a"
    assert applied["devjobs:a4"]["diagnosis"]["stage"] == "quota"
    assert client.get("/api/jobsearch/recommendations").status_code == 404


def test_the_former_review_becomes_suggestions_once(vault, store) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    agent = m_agent(vault)
    for key, rec in (("devjobs:a1", "apply"), ("devjobs:a2", "apply"), ("devjobs:a3", "maybe")):
        m.assess(key, agent, FakeLlm([verdict(rec, 70)]), LlmSettings(), kind="auto")
    decisions = Decisions(vault)
    decisions.add({"key": "devjobs:a2", "decision": "no", "title": "Senior Data Engineer"})
    decisions.add({"key": "devjobs:a4", "decision": "yes", "title": "Data Engineer Platform"})
    added = m.migrate_suggestions("2026-11-30")
    assert sorted(added) == ["suggested devjobs:a1 (near-a, migrated)",
                             "suggested devjobs:a4 (near-a, migrated)"]  # fmt: skip
    assert store.suggested_on("2026-11-30") == {}  # migrated ones take no place of the day
    plan = m.plan()
    assert plan is not None
    events = m.suggest(plan)  # there are suggestions now: no second migration
    assert all("migrated" not in e for e in events)


def test_diagnosis_names_the_stage(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    assert m.diagnose("devjobs:a5")["stage"] == "prefilter"
    assert m.diagnose("devjobs:a1")["stage"] == "quota"  # passed, not screened yet
    store.save_screen("devjobs:a1", 12, "wrong field", m.version())
    assert m.diagnose("devjobs:a1") == {"stage": "prescreen", "detail": "prescreen 12: wrong field"}
    m.assess("devjobs:a2", m_agent(vault), FakeLlm([verdict("maybe", 55)]), LlmSettings())
    assert m.diagnose("devjobs:a2")["stage"] == "suggestion"  # not among the best of near-a
    m.assess("devjobs:a3", m_agent(vault), FakeLlm([verdict("no", 15)]), LlmSettings())
    assert m.diagnose("devjobs:a3")["stage"] == "assessment"
    assert m.diagnose("devjobs:nope")["stage"] == "collect"


def test_applications_of_the_same_scenario_reach_the_prompts(vault, store) -> None:
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"])])
    m = matcher(vault, store)
    m.fit.refresh(5)
    store.mark("devjobs:a2", application="https://example.org/ticket/1")
    store.mark("board:c1", application="https://example.org/ticket/2")
    llm = FakeLlm([verdict()])
    m.assess("devjobs:a1", m_agent(vault), llm, LlmSettings())
    prompt = llm.prompts[1]
    assert "APPLIED: Senior Data Engineer at ACME [devjobs]" in prompt
    assert "board Co c1" not in prompt  # an application in another scenario teaches nothing
    assert "never conclude from them that the owner aims lower" in llm.systems[0]
    assert "Near Home A" in llm.systems[0]  # the wishes document
    assert m.applied_text(None, "x") == "(none: the posting lies in no living scenario)"
    assert m.applied_text("remote", "x") == "(none yet in this scenario)"


# -- the profile loop -------------------------------------------------------------------------


def req(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [Requirement(skill=s, importance=i, group="Data").model_dump() for s, i in pairs]


def record(rec: str, reqs: list[dict[str, str]] | None, profile: str = "data") -> dict[str, Any]:
    a = verdict(rec, 70).model_dump() | {"best_profile": profile}
    if reqs is None:
        a.pop("requirements")
    else:
        a["requirements"] = reqs
    return {"assessment": a}


def test_profile_against_reality(vault: Vault) -> None:
    # data profile: SQL, Python, Databricks / Spark core; Airflow / Dagster secondary;
    # ERP-Integration (SAP/Odoo) edge
    usual = [("SQL", "must"), ("python3", "must"), ("dbt", "must"), ("Airflow", "must")]
    assessments = {f"devjobs:{n}": record("apply", req(*usual)) for n in range(6)}
    assessments["devjobs:6"] = record("maybe", req(("SQL", "must"), ("Kafka", "nice")))
    assessments["devjobs:7"] = record("no", req(("Cobol", "must")))  # a "no" teaches nothing
    assessments["devjobs:8"] = record("apply", None)  # requirements not read yet
    decisions = {f"devjobs:{n}": {"decision": "yes", "title": "x"} for n in range(5)}
    out = reality.analyse(vault, assessments, decisions, [], {})
    data = next(p for p in out["profiles"] if p["slug"] == "data")
    assert data["evidence"] == {"yes": 5, "ai": 7, "market": 0}
    assert data["basis"] == "yes" and data["hint"] is False
    skills = {s["name"]: s for s in data["skills"]}
    assert skills["dbt"]["verdict"] == "missing" and skills["dbt"]["proposed"] == "core"
    assert skills["Python"]["verdict"] == "confirmed"  # "python3" is a synonym in the overview
    assert skills["Airflow / Dagster"]["verdict"] == "underrated"
    assert skills["Airflow / Dagster"]["proposed"] == "core"
    assert skills["Databricks / Spark"]["verdict"] == "overrated"
    assert skills["Databricks / Spark"]["proposed"] == "secondary"
    assert skills["dbt"]["finding"] == "profile:data:dbt:missing"
    assert "Kafka" not in skills and "Cobol" not in skills
    assert data["open"] == 3 and out["waiting"] == 1
    assert 0 < data["coverage"] < 1
    weights = {w["slug"]: w for w in out["weights"]}
    assert weights["data"]["weight"] == 0.7 and weights["data"]["yesShare"] == 1.0
    text = reality.comment(skills["dbt"], "yes", 5)
    assert "Add the skill „dbt“ as core" in text and "5 of 5" in text
    assert reality.skill_line(DATA, "Python") == DATA.split("\n").index("| Python | Kern | x |") + 1


def test_few_postings_are_only_a_hint_and_dismissed_stays(vault: Vault) -> None:
    assessments = {f"devjobs:{n}": record("apply", req(("SQL", "must"), ("dbt", "must")))
                   for n in range(3)}  # fmt: skip
    found = {"profile:data:dbt:missing": {"status": "dismissed"}}
    out = reality.analyse(vault, assessments, {}, [], found)
    data = next(p for p in out["profiles"] if p["slug"] == "data")
    assert data["hint"] is True and data["basis"] == "ai"
    dbt = next(s for s in data["skills"] if s["name"] == "dbt")
    assert dbt["status"] == "dismissed" and data["open"] == 0


def test_yes_outside_every_profile_is_reported(vault: Vault) -> None:
    a = record("maybe", req(("Go", "must")), profile="unknown")
    out = reality.analyse(
        vault, {"devjobs:1": a}, {"devjobs:1": {"decision": "yes", "title": "Go Developer"}}, [], {}
    )
    assert out["outside"][0]["title"] == "Go Developer"


def test_career_api_serves_reality_and_keeps_findings(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    llm = FakeLlm(
        [
            verdict("apply", 80).model_copy(
                update={"requirements": [Requirement(skill="dbt", importance="must", group="Data")]}
            )
        ]
    )
    m.assess("devjobs:a1", m_agent(vault), llm, LlmSettings(), kind="auto")
    client = api(vault, store, m)
    out = client.get("/api/career/reality").json()
    data = next(p for p in out["profiles"] if p["slug"] == "data")
    assert data["evidence"]["ai"] == 1 and data["evidence"]["market"] >= 2
    assert data["coverageHistory"][-1]["value"] == data["coverage"]
    assert out["titles"]["devjobs:a1"] == "Data Engineer"
    r = client.post("/api/career/findings", json={"id": "profile:data:dbt:missing",
                                                  "status": "accepted"})  # fmt: skip
    assert r.status_code == 200
    assert store.findings("profile")["profile:data:dbt:missing"]["status"] == "accepted"
    assert (
        client.post("/api/career/findings", json={"id": "wish:1", "status": "accepted"}).status_code
        == 400
    )


def test_skills_of_older_assessments_are_read_later(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    old = verdict("apply", 70).model_dump()
    old.pop("requirements")
    m._store("devjobs:a1", {"key": "devjobs:a1", "at": NOW.isoformat(), "assessment": old})
    assert m.without_requirements() == "devjobs:a1"

    class Cheap:
        def parse(self, system, prompt, schema, effort, images=None):
            assert schema is Requirements and "SQL" in system  # the profile's names are offered
            return Requirements(requirements=[
                Requirement(skill="SQL", importance="must", group="Data")]), Usage()  # fmt: skip

    m.requirements("devjobs:a1", m_agent(vault), Cheap())
    assert m.load(["devjobs:a1"])["devjobs:a1"]["assessment"]["requirements"][0]["skill"] == "SQL"
    assert m.without_requirements() is None


# -- the dashboard by source ----------------------------------------------------------------------


class _FrozenNow(datetime):
    """``datetime`` whose ``now()`` is the test's NOW (decisions stamp themselves with it)."""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]  # fixed clock for the test
        return NOW if tz is None else NOW.astimezone(tz)


def test_dashboard_counts_per_source_and_the_learning_curve(vault, store, monkeypatch) -> None:
    # Decisions are stamped with the real clock; without this the test fails in every week
    # after the one of NOW (the dashboard sorts picks into weeks relative to NOW).
    monkeypatch.setattr("lifeos.modules.jobsearch.decisions.datetime", _FrozenNow)
    m = matcher(vault, store)
    m.fit.refresh(5)
    agent = m_agent(vault)
    m.assess("devjobs:a1", agent, FakeLlm([verdict("apply", 80)]), LlmSettings(), kind="auto")
    m.assess("devjobs:a5", agent, FakeLlm([verdict("apply", 70)]), LlmSettings(), kind="sample")
    m.assess("board:z1", agent, FakeLlm([verdict("apply", 75)]), LlmSettings(), kind="auto")
    decisions = Decisions(vault)  # the history of the former review
    for key, answer, origin in (("devjobs:a1", "yes", "recommended"),
                                ("board:z1", "no", "recommended"),
                                ("devjobs:b2", "yes", "missed")):  # fmt: skip
        source = key.partition(":")[0]
        record = {"key": key, "source": source, "decision": answer, "origin": origin}
        if origin == "missed":
            record["diagnosis"] = m.diagnose(key)
        decisions.add(record)
    d = build_dashboard(store, m.fit, m, None, decisions=decisions, now=NOW)
    assert [s["name"] for s in d["sources"]] == ["devjobs", "board"]
    f = d["funnel"]["bySource"]
    assert (f["devjobs"]["active"], f["board"]["active"]) == (6, 2)
    assert (f["devjobs"]["reach"], f["devjobs"]["passed"]) == (5, 4)
    assert (f["devjobs"]["apply"], f["board"]["apply"]) == (2, 1)
    assert f["devjobs"]["yes"] == 2 and d["funnel"]["total"]["active"] == 8
    learn = d["learning"]["bySource"]
    assert learn["devjobs"]["yesRate"] == 1.0 and learn["board"]["yesRate"] == 0.0
    assert learn["devjobs"]["undecided"] == 1 and learn["devjobs"]["picked"] == 1
    assert (learn["devjobs"]["samples"], learn["devjobs"]["sampleApply"]) == (1, 1)
    assert d["learning"]["picked"] == [{"stage": "reach", "count": 1}]
    assert d["learning"]["watch"] == 2
    week = d["learning"]["weeks"][-1]
    assert week["bySource"]["devjobs"]["recommended"] == 2 and week["picked"] == {"reach": 1}
    assert set(d["quality"]["bySource"]) == {"devjobs", "board"}
    assert len(d["quality"]["bySource"]["devjobs"]["points"]) == 2
    data = next(x for x in d["demand"] if x["slug"] == "data")
    assert data["bySource"]["devjobs"]["good"] >= 3 and data["bySource"]["board"]["good"] >= 1
    row = next(r for r in d["places"]["rows"] if r["slug"] == "data")
    assert row["bySource"]["near-a"]["board"] >= 1
    ops = {o["source"]: o for o in d["funnel"]["ops"]}
    assert set(ops) == {"devjobs", "board"} and "quota" not in ops["devjobs"]
    places = {p["key"]: p for p in d["funnel"]["scenarios"]}
    assert places["near-a"]["share"] == 50 and places["flat"]["share"] == 30


def test_a_scenario_without_applications_gets_a_challenger_once_a_week(vault, store) -> None:
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"])])
    m = matcher(vault, store)
    m.fit.refresh(5)
    agent = m_agent(vault)
    for key, fit in (("devjobs:a1", 80), ("devjobs:a2", 70), ("board:c1", 40)):
        m.assess(key, agent, FakeLlm([verdict("apply", fit)]), LlmSettings(), kind="auto")
    plan = m.plan()
    assert plan is not None
    # both scenarios had suggestions for three weeks; the owner applied only in near-a
    for scenario in ("near-a", "flat"):
        store.add_suggestion(f"old:{scenario}", "2026-11-09", scenario, "regular")
    index = {"5": {"posting": "devjobs:a5", "created": "2026-11-28T10:00:00+00:00"}}
    store.mark("devjobs:a5", application="https://example.org/ticket/5")
    path = vault.resolve(".lifeos/applications/index.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index), encoding="utf-8")
    assert m.last_applications() == {"near-a": "2026-11-28"}
    events = m.suggest(plan)
    assert "suggested board:c1 (flat, challenger)" in events
    assert len([e for e in events if e.startswith("suggested")]) == 3  # one of the day's places
    found = store.suggestion("board:c1")
    assert found is not None and found["note"] == "no application in this scenario yet"
    assert m._challenge("2026-12-03", m.shares(), {"flat": [(0, 0, "board:x")]}, {}) == []
