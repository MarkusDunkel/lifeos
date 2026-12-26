"""The two learning loops: recommendations with the owner's decisions, and the profiles
against what the postings ask for."""

from __future__ import annotations

import re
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
sample_slots: 1
manual_limit: 5
parallel: 1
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
        posting("a5", "Office Clerk", ["SQL", "Python"]),  # a poor keyword fit
        posting("b2", "QA Engineer", ["Playwright"], locs=[VIENNA]),  # out of reach
        other("z1", "Analytics Engineer", ["SQL", "Python"]),
        other("z2", "Data Engineer", ["SQL"]),
    ])  # fmt: skip
    return s


def matcher(vault: Vault, store: JobStore) -> Matcher:
    return Matcher(vault, store, FitIndex(vault, store), "UTC", clock=lambda: NOW)


class Reader:
    """The cheap model: a score per posting, by the title and company in the list."""

    def __init__(self, scores: dict[str, int] | None = None, default: int = 60) -> None:
        self.scores, self.default = scores or {}, default
        self.prompts: list[str] = []
        self.systems: list[str] = []

    def parse(self, system: str, prompt: str, schema: type, effort: str) -> Any:
        assert schema is Screening
        self.systems.append(system)
        self.prompts.append(prompt)
        items = []
        for n, line in re.findall(r"^\[(\d+)\] (.*)$", prompt, re.M):
            score = next((v for k, v in self.scores.items() if k in line), self.default)
            items.append(ScreenItem(n=int(n), score=score, note="as read"))
        return Screening(items=items), Usage()


class Models:
    """Hands out one fake model per model name and records what each was asked."""

    def __init__(self, main: list[Any], cheap: Reader | None = None) -> None:
        self.main = FakeLlm(main)
        self.cheap = cheap or Reader()

    def __call__(self, agent: Any) -> Any:
        return self.cheap if agent.model == "cheap-model" else self.main


# -- the agent file -----------------------------------------------------------------------------


def test_plan_reads_the_settings_and_has_no_limit_per_day() -> None:
    plan = Plan.of({"read_mark": 20, "maybe_fit": 55, "sample_slots": 2, "parallel": 20,
                    "manual_limit": 7})  # fmt: skip
    assert (plan.read_mark, plan.maybe_fit, plan.samples, plan.manual) == (20, 55, 2, 7)
    assert plan.parallel == 8  # not more: the calls share one machine
    assert (Plan.of({}).read_mark, Plan.of({}).maybe_fit) == (40, 50)


# -- reading, assessing and suggesting -----------------------------------------------------------

CITY = Location(city="Wien", region="Wien", lat=48.21, lon=16.37)


def city(pid: str, title: str, skills: list[str]) -> Any:
    return other(pid, title, skills).model_copy(update={"locations": [CITY]})


def test_everything_is_read_and_all_that_passed_is_assessed(vault, store) -> None:
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"]),
               city("c2", "Baker", ["Bread"])])  # fmt: skip
    m = matcher(vault, store)
    reader = Reader({"Office Clerk": 5, "board Co c2": 10, "board Co c1": 95, "board Co z1": 80})
    models = Models([verdict("apply", 90) for _ in range(8)], reader)
    events = m.run(models, LlmSettings())
    # every posting in reach, whatever its words; only the one out of reach is not read
    assert events[0] == "read 9 of 9"
    text = "\n".join(reader.prompts)
    assert "Baker" in text and "Office Clerk" in text and "QA Engineer" not in text
    assert "when you are in doubt, score it higher" in reader.systems[0]
    assessed = [e for e in events if e.startswith("assessed")]
    # the order: score plus points; the city's 95 - 10 comes after 80 + 10
    assert assessed[:2] == ["assessed board:z1 (auto)", "assessed board:c1 (auto)"]
    # all seven that passed, and one sample of the two that were sorted out
    assert [e.endswith("(auto)") for e in assessed] == [True] * 7 + [False]
    status = m.status()
    assert sum(status["samplesByScenario"].values()) == 1
    assert status["autoBySource"]["devjobs"] + status["autoBySource"]["board"] == 8
    assert len([e for e in events if e.startswith("suggested")]) == 8  # nothing is rationed
    assert m.run(models, LlmSettings()) == []  # nothing new, nothing to do


def test_long_postings_are_read_to_the_end(vault, store) -> None:
    text = "About us. " * 300 + "You build agents with Python."
    store.add([other("long", "Developer", []).model_copy(update={"description": text})])
    reader = Reader()
    matcher(vault, store).run(Models([verdict() for _ in range(9)], reader), LlmSettings())
    assert "You build agents with Python." in "\n".join(reader.prompts)


def test_new_wishes_have_everything_read_again(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    plan = m.plan()
    assert plan is not None
    m.fit.refresh(5)
    assert len(m.groups(plan)["near-a"].unread) == 7
    store.save_screen("devjobs:a1", 80, "good", m.basis())
    assert m.ranked("near-a", plan) == ["devjobs:a1"]
    vault.resolve(WISHES_FILE).write_text("# Wishes\n\n- Only remote.\n", encoding="utf-8")
    assert m.ranked("near-a", plan) == [] and len(m.groups(plan)["near-a"].unread) == 7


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
    store.add([city("c1", "Data Engineer", ["SQL", "Python", "Spark"]),
               city("c2", "Data Engineer", ["SQL"])])  # fmt: skip
    m = matcher(vault, store)
    m.fit.refresh(5)
    agent = m_agent(vault)
    for key, rec, fit in (("devjobs:a1", "apply", 80), ("devjobs:a2", "maybe", 70),
                          ("devjobs:a3", "no", 20), ("board:c1", "maybe", 50),
                          ("board:c2", "maybe", 49)):  # fmt: skip
        m.assess(key, agent, FakeLlm([verdict(rec, fit)]), LlmSettings(), kind="auto")
    plan = m.plan()
    assert plan is not None
    events = m.suggest(plan)
    # every good one; neither the "no" nor the "maybe" below the least fit (board:c2)
    assert sorted(events) == ["suggested board:c1 (flat)", "suggested devjobs:a1 (near-a)",
                              "suggested devjobs:a2 (near-a)"]  # fmt: skip
    assert m.suggest(plan) == []  # each only once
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
    # one assessed again that is no longer good leaves the page
    m.assess("devjobs:a2", agent, FakeLlm([verdict("no", 10)]), LlmSettings(), kind="refresh")
    body = client.get("/api/jobsearch/suggestions").json()
    assert [c["key"] for c in body["open"]] == ["board:c1"]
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
    assert m.diagnose("devjobs:b2")["stage"] == "reach"
    assert m.diagnose("devjobs:a1")["stage"] == "quota"  # not read yet
    store.save_screen("devjobs:a1", 12, "wrong field", m.basis())
    assert m.diagnose("devjobs:a1") == {"stage": "prescreen", "detail": "reading 12: wrong field"}
    m.assess("devjobs:a2", m_agent(vault), FakeLlm([verdict("maybe", 45)]), LlmSettings())
    assert m.diagnose("devjobs:a2")["stage"] == "suggestion"  # a maybe below the least fit
    m.assess("devjobs:a3", m_agent(vault), FakeLlm([verdict("no", 15)]), LlmSettings())
    assert m.diagnose("devjobs:a3")["stage"] == "assessment"
    assert m.diagnose("devjobs:nope")["stage"] == "collect"


def test_what_the_owner_applied_to_never_reaches_the_prompts(vault, store) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    store.mark("devjobs:a2", application="https://example.org/ticket/1")
    llm = FakeLlm([verdict()])
    m.assess("devjobs:a1", m_agent(vault), llm, LlmSettings())
    said = llm.prompts[1] + llm.systems[0]
    assert "Senior Data Engineer at ACME" not in said and "owner_applications" not in said
    assert "Near Home A" in llm.systems[0]  # the wishes document


def test_a_role_below_the_level_is_never_an_apply(vault, store) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    low = verdict("apply", 90)
    low.below_level, low.level_note = True, "pure ticket work"
    record = m.assess("devjobs:a1", m_agent(vault), FakeLlm([low]), LlmSettings())
    assert record["assessment"]["recommendation"] == "maybe"
    assert record["assessment"]["red_flags"] == ["Below level: pure ticket work"]
    assert store.appliable() == []
    before = m.basis()
    assert record["basis"] == before
    vault.resolve(WISHES_FILE).write_text("# Wishes\n\n- Remote.\n", encoding="utf-8")
    assert m.basis() != before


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
    assert (f["devjobs"]["reach"], f["devjobs"]["passed"]) == (5, 2)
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
    assert places["near-a"]["points"] == 10 and places["flat"]["points"] == -10
