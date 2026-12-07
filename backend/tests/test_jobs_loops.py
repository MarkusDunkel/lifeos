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
    WishProposal,
    WishProposals,
    save_record,
)
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.career.router import CareerService
from lifeos.modules.career.router import build_router as career_router
from lifeos.modules.jobsearch.decisions import (
    DECISIONS_FILE,
    WISHES_FILE,
    Decisions,
    examples_text,
    similar,
)
from lifeos.modules.jobsearch.router import build_router
from lifeos.modules.jobsearch.store import JobStore

NOW = datetime(2026, 11, 30, 9, tzinfo=UTC)

AGENT_FILE = f"""---
name: {AGENT}
title: Job matcher
runner: job
daily_quota:
  devjobs: 3
  board: 2
  "*": 1
screen_quota: 10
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


def test_plan_reads_quotas_per_source() -> None:
    plan = Plan.of(
        {
            "daily_quota": {"devjobs": 10, "board": 15, "*": 4},
            "screen_quota": 50,
            "sample_slots": 2,
            "pass_fit": {"board": 25},
            "models": {"screen": "m"},
        }
    )
    assert (plan.quota("devjobs"), plan.quota("board"), plan.quota("new")) == (10, 15, 4)
    assert plan.screen_quota("board") == 50 and plan.sample_slots("new") == 2
    assert plan.pass_mark("board") == 25 and plan.pass_mark("devjobs") == 35
    shared = Plan.of({"daily_limit": 5})
    assert shared.shared and shared.quota("anything") == 5 and shared.sample_slots("x") == 0
    assert shared.screen_quota("x") == 0


# -- prescreen, quota and samples -----------------------------------------------------------------


def test_prescreen_ranks_within_each_source(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    # devjobs candidates by fit: a1, a4, a2, a3 – the cheap model turns the order round
    models = Models(
        [verdict("apply", 80), verdict("maybe", 60), verdict("no", 20), verdict("apply", 75)],
        [screening({1: 20, 2: 30, 3: 90, 4: 80}), screening({1: 40, 2: 70})],
    )
    events = m.run(models, LlmSettings(), per_tick=4)
    assert events[:2] == ["prescreened 4 of devjobs", "prescreened 2 of board"]
    # the best screened of each source in turn, never one list across sources
    assert events[2:] == [
        "assessed devjobs:a2 (auto)", "assessed board:z2 (auto)",
        "assessed devjobs:a3 (auto)", "assessed board:z1 (sample)",
    ]  # fmt: skip
    assert "All postings are from the same job board" in models.cheap.systems[0]
    assert "Near Home A" in models.cheap.systems[0]
    status = m.status()
    assert status["autoBySource"] == {"devjobs": 2, "board": 2}
    assert status["samplesBySource"] == {"board": 1}  # below the cut of its source
    assert status["screenedBySource"] == {"devjobs": 4, "board": 2}
    record = m.load(["board:z1"])["board:z1"]
    assert record["kind"] == "sample" and record["version"] == m.version()
    stages = [(t["stage"], t["outcome"]) for t in store.traces("devjobs:a2")]
    assert stages == [("prescreen", "scored"), ("assess", "apply")]
    assert store.row("devjobs:a2")["screen"] == 90


def test_quota_of_a_source_is_not_handed_to_another(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    models = Models(
        [verdict() for _ in range(8)],
        [screening({1: 50, 2: 50, 3: 50, 4: 50}), screening({1: 50, 2: 50})],
    )
    events = m.run(models, LlmSettings(), per_tick=8)
    assessed = [e for e in events if e.startswith("assessed")]
    # devjobs 3 (one of them a sample), board 2 (one a sample): 5, although devjobs has more
    assert len(assessed) == 5
    assert sum("devjobs" in e for e in assessed) == 3 and sum("board" in e for e in assessed) == 2
    assert m.run(models, LlmSettings()) == []


def test_new_inputs_ask_for_a_new_prescreen(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    plan = m.plan()
    m.fit.refresh(5)
    version = m.version()
    assert len(m.unscreened("devjobs", plan, version)) == 4
    store.save_screen("devjobs:a1", 80, "good", version)
    assert m.ranked("devjobs", plan, version) == ["devjobs:a1"]
    vault.resolve(WISHES_FILE).write_text("# Wishes\n\n- Only remote.\n", encoding="utf-8")
    assert m.version() != version and m.ranked("devjobs", plan) == []


# -- decisions --------------------------------------------------------------------------------


def api(vault: Vault, store: JobStore, m: Matcher, commits: list | None = None) -> TestClient:
    app = FastAPI()
    committer = (lambda paths, msg: commits.append((paths, msg))) if commits is not None else None
    decisions = Decisions(vault, committer=committer)
    m.decisions = decisions
    app.include_router(build_router(store, "UTC", m.fit, m, None, decisions))
    app.include_router(career_router(CareerService(vault, jobs=store, matcher=m,
                                                   decisions=decisions)))  # fmt: skip
    return TestClient(app)


def test_review_of_a_recommendation(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    for key, rec in (("devjobs:a1", "apply"), ("devjobs:a2", "apply"), ("devjobs:a3", "maybe")):
        m.assess(key, m_agent(vault), FakeLlm([verdict(rec, 70)]), LlmSettings(), kind="auto")
    commits: list = []
    client = api(vault, store, m, commits)
    recs = client.get("/api/jobsearch/recommendations").json()
    assert [c["key"] for c in recs["open"]] == ["devjobs:a1", "devjobs:a2"]  # maybe is no review
    assert recs["open"][0]["sourceLabel"] == "devjobs.at" and recs["yes"] == []

    r = client.post("/api/jobsearch/postings/devjobs/a1/decision",
                    json={"decision": "yes", "reason": "Product company, close by"})  # fmt: skip
    assert r.json()["decision"]["origin"] == "recommended" and r.json()["queued"] is False
    client.post("/api/jobsearch/postings/devjobs/a2/decision",
                json={"decision": "no", "reason": "Shift work"})  # fmt: skip
    recs = client.get("/api/jobsearch/recommendations").json()
    assert recs["open"] == []
    assert [c["key"] for c in recs["yes"]] == ["devjobs:a1"]  # stays as the watch list
    assert recs["no"][0]["decision"]["reason"] == "Shift work"
    lines = vault.resolve(DECISIONS_FILE).read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    assert (first["source"], first["title"], first["verdict"]) == ("devjobs", "Data Engineer",
                                                                    "apply")  # fmt: skip
    assert commits[0][0] == [DECISIONS_FILE]
    assert store.traces("devjobs:a1")[-1]["stage"] == "review"
    row = client.get("/api/jobsearch/postings", params={"q": "senior"}).json()["items"][0]
    assert row["decision"]["decision"] == "no" and row["sourceLabel"] == "devjobs.at"
    # a decision can be withdrawn
    client.post("/api/jobsearch/postings/devjobs/a2/decision", json={"decision": None})
    assert [c["key"] for c in client.get("/api/jobsearch/recommendations").json()["open"]] == [
        "devjobs:a2"]  # fmt: skip


def m_agent(vault: Vault) -> Any:
    from lifeos.agents.config import load_config

    return load_config(vault).agents[AGENT]


def test_picked_from_the_catalogue_is_assessed_and_diagnosed(vault, store) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    client = api(vault, store, m)
    r = client.post("/api/jobsearch/postings/devjobs/b2/decision",
                    json={"decision": "yes", "reason": "They allow full remote"})  # fmt: skip
    body = r.json()
    assert body["queued"] is True and body["decision"]["origin"] == "missed"
    assert body["decision"]["diagnosis"]["stage"] == "reach"
    assert "no living scenario holds" in body["decision"]["diagnosis"]["detail"]
    # only a recommendation can be declined
    assert client.post("/api/jobsearch/postings/devjobs/a3/decision",
                       json={"decision": "no"}).status_code == 400  # fmt: skip
    models = Models([verdict("apply", 66)], [screening({1: 50}), screening({1: 50})])
    events = m.run(models, LlmSettings(), per_tick=1)
    assert events[-1] == "assessed devjobs:b2 (manual)"
    # the owner's note reaches the model
    assert "They allow full remote" in models.main.prompts[1]
    recs = client.get("/api/jobsearch/recommendations").json()
    assert [c["key"] for c in recs["picked"]] == ["devjobs:b2"] and recs["open"] == []
    assert recs["picked"][0]["assessment"]["recommendation"] == "apply"
    detail = client.get("/api/jobsearch/postings/devjobs/b2").json()
    assert detail["decision"]["diagnosis"]["stage"] == "reach" and detail["trace"]


def test_a_decision_outlives_its_posting(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    client = api(vault, store, m)
    Decisions(vault).add({
        "key": "devjobs:gone1", "source": "devjobs", "title": "Data Engineer",
        "company": "Example GmbH", "url": "https://devjobs.at/job/gone1", "decision": "no",
        "reason": "too far", "origin": "recommended", "verdict": "apply",
    })  # fmt: skip
    card = client.get("/api/jobsearch/recommendations").json()["no"][0]
    assert card["missing"] is True and card["key"] == "devjobs:gone1"
    assert card["source"] == "devjobs" and card["id"] == "gone1"
    assert card["title"] == "Data Engineer" and card["goneAt"] == card["decision"]["at"]
    # nothing else is known any more: the fields are there, empty
    assert card["place"] == "" and card["skills"] == [] and card["salary"] is None
    assert card["fit"] is None and card["assessment"] is None and card["queued"] is False


def test_diagnosis_names_the_stage(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    assert m.diagnose("devjobs:a5")["stage"] == "prefilter"
    assert m.diagnose("devjobs:a1")["stage"] == "quota"  # passed, not screened yet
    store.save_screen("devjobs:a1", 12, "wrong field", m.version())
    assert m.diagnose("devjobs:a1") == {"stage": "prescreen", "detail": "prescreen 12: wrong field"}
    m.assess("devjobs:a2", m_agent(vault), FakeLlm([verdict("maybe", 55)]), LlmSettings())
    assert m.diagnose("devjobs:a2")["stage"] == "assessment"
    assert m.diagnose("devjobs:nope")["stage"] == "collect"


def test_decisions_reach_the_prompts_as_examples(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    m.decisions.add({"key": "devjobs:a2", "source": "devjobs", "title": "Senior Data Engineer",
                     "company": "ACME", "decision": "no", "reason": "Too much travel",
                     "origin": "recommended", "verdict": "apply", "profile": "data"})  # fmt: skip
    llm = FakeLlm([verdict()])
    m.assess("devjobs:a1", m_agent(vault), llm, LlmSettings())
    assert "NO: Senior Data Engineer at ACME [devjobs; AI: apply] – owner: Too much travel" in \
        llm.prompts[1]  # fmt: skip
    assert "Near Home A" in llm.systems[0]  # the wishes document
    records = [{"title": "QA Engineer", "profile": "qa", "reason": "x", "at": "1"},
               {"title": "Data Engineer", "profile": "data", "reason": "", "at": "2"}]  # fmt: skip
    assert similar(records, "Senior Data Engineer", "data")[0]["title"] == "Data Engineer"
    assert examples_text([]) == "(none yet)"


def test_repeated_reasons_become_a_wish_to_accept(vault: Vault, store: JobStore) -> None:
    agent_file = vault.resolve(f"agents/{AGENT}.md")
    agent_file.write_text(AGENT_FILE.replace("  screen: cheap-model",
                                             "  screen: cheap-model\n  skills: cheap-model"),
                          encoding="utf-8")  # fmt: skip
    m = matcher(vault, store)
    client = api(vault, store, m)
    for n in range(3):
        m.decisions.add({"key": f"devjobs:a{n + 1}", "source": "devjobs", "title": "Job",
                         "company": "ACME", "decision": "no", "reason": "Shift work",
                         "origin": "recommended"})  # fmt: skip
    proposals = WishProposals(proposals=[WishProposal(
        text="No shift work", because="three declined for it", keys=["devjobs:a1"])])  # fmt: skip
    models = Models([], [proposals])
    agent_file.write_text(
        agent_file.read_text(encoding="utf-8").replace(
            'daily_quota:\n  devjobs: 3\n  board: 2\n  "*": 1', "daily_limit: 0"
        ),
        encoding="utf-8",
    )
    events = m.run(models, LlmSettings())
    assert "1 wish proposal(s)" in events
    found = client.get("/api/jobsearch/recommendations").json()["findings"]
    assert found[0]["text"] == "No shift work"
    assert client.post(f"/api/jobsearch/findings/{found[0]['id']}",
                       json={"status": "accepted"}).status_code == 200  # fmt: skip
    wishes = vault.resolve(WISHES_FILE).read_text(encoding="utf-8")
    assert "## Learned from decisions" in wishes and "- No shift work (" in wishes
    assert client.get("/api/jobsearch/recommendations").json()["findings"] == []
    assert m.run(models, LlmSettings()) == []  # nothing new to learn from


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


class FakeReviews:
    """Stands in for the review rounds: records the comments, sends nowhere."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def start(self, path: str, version: int) -> dict[str, Any]:
        return {"round": "r1"}

    def add_item(self, path: str, version: int, round_id: str, **item: Any) -> None:
        self.items.append(item)

    def send(self, path: str) -> dict[str, Any]:
        return {"ticket": "T-1"}

    def discard(self, path: str, version: int, round_id: str) -> None:
        self.items.clear()


def test_career_api_sends_accepted_findings(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    for n in range(3):
        save_record(store, f"devjobs:a{n + 1}", record("apply", req(("dbt", "must"))))
    reviews = FakeReviews()
    app = FastAPI()
    app.include_router(career_router(CareerService(vault, jobs=store, matcher=m,
                                                   decisions=Decisions(vault),
                                                   reviews=reviews)))  # fmt: skip
    client = TestClient(app)
    assert client.post("/api/career/profiles/data/send").status_code == 400  # nothing accepted
    assert client.post("/api/career/profiles/nope/send").status_code == 404
    found = {"id": "profile:data:dbt:missing", "status": "accepted"}
    assert client.post("/api/career/findings", json=found).json() == found
    sent = client.post("/api/career/profiles/data/send")
    assert sent.json() == {"sent": 1, "ticket": "T-1", "url": None}
    assert "dbt" in reviews.items[0]["feedback"]
    skills = client.get("/api/career/reality").json()["profiles"][0]["skills"]
    assert next(s for s in skills if s["name"] == "dbt")["status"] == "sent"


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
    client = api(vault, store, m)
    client.post("/api/jobsearch/postings/devjobs/a1/decision", json={"decision": "yes"})
    client.post("/api/jobsearch/postings/board/z1/decision", json={"decision": "no"})
    client.post("/api/jobsearch/postings/devjobs/b2/decision", json={"decision": "yes"})
    d = build_dashboard(store, m.fit, m, None, decisions=m.decisions, now=NOW)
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
    assert ops["devjobs"]["quota"] == 3 and ops["board"]["screenQuota"] == 10
