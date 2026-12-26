from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_career_prefilter import DATA, OVERVIEW, PERSONAL, QA, VIENNA, posting

from lifeos.agents.llm import LlmSettings, Usage
from lifeos.agents.team import AgentBlocked
from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import MASTER_FILE, PERSONAL_FILE
from lifeos.modules.career.matcher import (
    AGENT,
    QUEUE_FILE,
    Assessment,
    Matcher,
    ProfileRating,
    Screening,
    ScreenItem,
    home_office_question,
    side_by_side,
    where_text,
)
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.jobsearch.router import build_router
from lifeos.modules.jobsearch.store import JobStore

AGENT_FILE = f"""---
name: {AGENT}
title: Job-Matcher
runner: job
manual_limit: 5
max_searches: 2
parallel: 1
---

## Rules

1. Be honest.
"""


def verdict(rec: str = "apply", fit: int = 80, missing: list[str] | None = None) -> Assessment:
    return Assessment(
        recommendation=rec, fit=fit, best_profile="data", summary="Solid data role.",
        profiles=[ProfileRating(slug="data", fit=fit, reason="SQL and Python")],
        strengths=["SQL"], gaps=["Spark"], red_flags=[], questions=["Team size?"],
        company="ACME builds things.", missing_skills=missing or [],
    )  # fmt: skip


def reading(*scores: int) -> Screening:
    """The reading of a batch: a score per posting, in the order of the list."""
    return Screening(items=[ScreenItem(n=n, score=s, note="x") for n, s in enumerate(scores, 1)])


class FakeLlm:
    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.prompts: list[str] = []
        self.systems: list[str] = []

    def research(self, system, prompt, max_searches, effort):
        self.prompts.append(prompt)
        return "ACME, 200 people.\n\nSources: https://example.org", Usage(0.01, 1)

    def parse(self, system, prompt, schema, effort, images=None):
        self.prompts.append(prompt)
        self.systems.append(system)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, Usage(0.02, 0)


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    root = tmp_path / "vault"
    for rel, text in {
        f"{PROFILES_DIR}/data/Profile.md": DATA,
        f"{PROFILES_DIR}/qa/Profile.md": QA,
        OVERVIEW_FILE: OVERVIEW,
        PERSONAL_FILE: PERSONAL,
        MASTER_FILE: "positions: []\n",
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
        posting("b2", "QA Engineer", ["Playwright"], locs=[VIENNA]),  # far: does not pass
    ])  # fmt: skip
    return s


def matcher(vault: Vault, store: JobStore) -> Matcher:
    clock = lambda: datetime(2026, 11, 23, 9, tzinfo=UTC)  # noqa: E731
    return Matcher(vault, store, FitIndex(vault, store), "Europe/Vienna", clock=clock)


def test_every_posting_in_reach_is_read_and_ranked_by_its_score(
    vault: Vault, store: JobStore
) -> None:
    m = matcher(vault, store)
    m.fit.refresh(5)
    plan = m.plan()
    assert plan is not None
    unread = m.groups(plan)["near-a"].unread
    assert [c.key for c in unread] == ["devjobs:a1", "devjobs:a2", "devjobs:a3"]
    for key, score in (("devjobs:a1", 40), ("devjobs:a2", 80), ("devjobs:a3", 29)):
        store.save_screen(key, score, "note", m.basis())
    assert m.ranked("near-a", plan) == ["devjobs:a2", "devjobs:a1"]
    assert [c.key for c in m.groups(plan)["near-a"].rejected] == ["devjobs:a3"]


def test_a_round_reads_then_assesses_all_that_passed(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    m.enqueue("devjobs:b2")  # asked for by hand although it is out of reach
    llm = FakeLlm([reading(90, 70, 10), verdict("no", 20), verdict(), verdict("maybe", 60)])
    events = m.run(lambda agent: llm, LlmSettings())
    assert events == [
        "read 3 of 3", "assessed devjobs:b2 (manual)", "assessed devjobs:a1 (auto)",
        "assessed devjobs:a2 (auto)", "suggested devjobs:a1 (near-a)",
        "suggested devjobs:a2 (near-a)",
    ]  # fmt: skip
    assert m.queue() == []
    assert m.status()["autoToday"] == 2 and m.status()["manualToday"] == 1
    # nothing is left to do, and nothing is read or assessed twice
    assert m.run(lambda agent: FakeLlm([]), LlmSettings()) == []
    record = m.load(["devjobs:a1"])["devjobs:a1"]
    assert record["assessment"]["recommendation"] == "apply" and record["research"]
    assert "QA Engineer" in llm.prompts[1]  # research sees the (queued) posting
    assert 'Location: living scenario "Near A"' in llm.prompts[4]  # the scenario is named
    assert "Test Automation Engineer" in llm.systems[1]  # active profiles go to the model


def test_a_failed_assessment_is_recorded_and_not_retried(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    llm = FakeLlm([reading(90, 70, 10), RuntimeError("boom"), verdict()])
    events = m.run(lambda agent: llm, LlmSettings())
    assert events[1:3] == ["devjobs:a1 failed: boom", "assessed devjobs:a2 (auto)"]
    assert m.load(["devjobs:a1"])["devjobs:a1"]["error"] == "boom"
    assert m.run(lambda agent: FakeLlm([]), LlmSettings()) == []


def test_a_usage_limit_stops_the_round_and_loses_nothing(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    stopped = m.run(lambda agent: FakeLlm([AgentBlocked("limit")]), LlmSettings())
    assert stopped[0] == "reading failed: limit"
    llm = FakeLlm([reading(90, 70, 10), AgentBlocked("limit")])
    events = m.run(lambda agent: llm, LlmSettings())
    assert events == ["read 3 of 3", "devjobs:a1 failed: limit"]
    assert m.load(["devjobs:a1"]) == {} and m.status()["failedToday"] == 0
    events = m.run(lambda agent: FakeLlm([verdict(), verdict()]), LlmSettings())
    assert events[:2] == ["assessed devjobs:a1 (auto)", "assessed devjobs:a2 (auto)"]


def test_a_posting_the_model_left_out_is_read_again(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    events = m.run(lambda agent: FakeLlm([reading(10, 10)]), LlmSettings())
    assert events == ["read 2 of 3"]
    assert m.run(lambda agent: FakeLlm([reading(10)]), LlmSettings()) == ["read 1 of 1"]


def test_a_round_stops_at_its_time_budget(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    llm = FakeLlm([reading(90, 70, 50), verdict()])
    events = m.run(lambda agent: llm, LlmSettings(), minutes=0)
    assert [e for e in events if e.startswith("assessed")] == ["assessed devjobs:a1 (auto)"]


def test_calls_run_side_by_side_and_keep_their_order() -> None:
    both = threading.Barrier(2, timeout=5)

    def work(n: int) -> int:
        both.wait()  # only passes when two calls run at the same time
        if n == 1:
            raise ValueError("one of them")
        return n

    out = side_by_side([lambda n=n: work(n) for n in range(4)], 2)
    assert [r for r, _ in out] == [0, None, 2, 3]
    assert isinstance(out[1][1], ValueError) and out[0][1] is None


def test_assessments_get_stale_when_profiles_change(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    llm = FakeLlm([reading(90, 0, 0), verdict()])
    m.run(lambda agent: llm, LlmSettings())
    assert m.summaries(["devjobs:a1"])["devjobs:a1"]["stale"] is False
    basis = m.basis()
    overview = vault.resolve(OVERVIEW_FILE)
    overview.write_text(OVERVIEW + "| Kafka | 1 |  |\n", encoding="utf-8")
    assert m.basis() == basis  # a note on a skill has nothing read or assessed again
    profile = vault.resolve(f"{PROFILES_DIR}/data/Profile.md")
    profile.write_text(DATA + "\n| dbt | Neben | x |\n", encoding="utf-8")
    assert m.summaries(["devjobs:a1"])["devjobs:a1"]["stale"] is True
    assert m.basis() != basis
    # everything is read again, and the good verdict is made again
    llm = FakeLlm([reading(0, 0), verdict("no", 10)])
    events = m.run(lambda agent: llm, LlmSettings())
    assert events == ["read 2 of 2", "assessed devjobs:a1 (refresh)"]


def test_where_text_names_the_scenario(vault: Vault, store: JobStore) -> None:
    index = FitIndex(vault, store)
    fits = index.all(["devjobs:a1", "devjobs:b2"])
    near = where_text(fits["devjobs:a1"], index.scenarios()[0])
    assert near.startswith('living scenario "Near A"; ≤ 20 min by car from Home A')
    assert "no home office needed" in near and "by car: Home A about" in near
    assert where_text(fits["devjobs:b2"]).startswith("no living scenario of the owner holds")
    assert where_text(None) == "unknown"
    wider = index.scenarios()[1]
    fits["devjobs:a1"].scenario_label = wider.label
    text = where_text(fits["devjobs:a1"], wider)
    assert "to negotiate in the interview: ≥ 2 home office days a week" in text


def test_the_home_office_a_scenario_needs_becomes_a_question(vault: Vault) -> None:
    near, wider = FitIndex(vault, JobStore(vault)).scenarios()[:2]
    plain = verdict()
    home_office_question(plain, near)  # the scenario needs none
    assert plain.questions == ["Team size?"]
    home_office_question(plain, wider)
    assert plain.questions[-1].endswith("(Wider A needs ≥ 2 home office days a week)")
    home_office_question(plain, wider)
    assert len(plain.questions) == 2  # asked once
    ruled_out = verdict("no")
    ruled_out.home_office_ruled_out = True
    home_office_question(ruled_out, wider)
    assert ruled_out.questions == ["Team size?"]  # nothing left to negotiate


def test_api_sorts_by_recommendation_and_queues(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    llm = FakeLlm([reading(90, 80, 10), verdict("no", 10), verdict("maybe", 70)])
    m.run(lambda agent: llm, LlmSettings())
    app = FastAPI()
    app.include_router(build_router(store, "UTC", m.fit, m))
    client = TestClient(app)
    rows = client.get("/api/jobsearch/postings", params={"sort": "match"}).json()["items"]
    keys = [r["key"] for r in rows]
    # maybe (a2) first, then not assessed by fit, the "no" (a1) last
    assert keys[0] == "devjobs:a2" and keys[-1] == "devjobs:a1"
    assert rows[0]["assessment"]["recommendation"] == "maybe"
    assessed = client.get("/api/jobsearch/postings", params={"assessed": True}).json()
    assert assessed["total"] == 2
    assert client.get("/api/jobsearch/postings", params={"recommended": True}).json()["total"] == 0
    r = client.post("/api/jobsearch/postings/devjobs/a3/assess")
    assert r.json() == {"queued": True, "position": 1}
    assert vault.resolve(QUEUE_FILE).is_file()
    detail = client.get("/api/jobsearch/postings/devjobs/a2").json()
    assert detail["assessment"]["detail"]["questions"] == ["Team size?"]
    assert client.get("/api/jobsearch/postings/devjobs/a3").json()["queued"] is True
    assert client.post("/api/jobsearch/postings/devjobs/zz/assess").status_code == 404
    status = client.get("/api/jobsearch/matcher").json()
    assert "dailyLimit" not in status and status["queued"] == 1


def test_lists_over_many_postings_read_the_agent_file_once(vault: Vault, store: JobStore) -> None:
    m = matcher(vault, store)
    calls = 0
    plan = m.plan

    def counting():
        nonlocal calls
        calls += 1
        return plan()

    m.plan = counting  # type: ignore[method-assign]
    app = FastAPI()
    app.include_router(build_router(store, "UTC", m.fit, m))
    client = TestClient(app)
    for path in ("/api/jobsearch/map", "/api/jobsearch/fit/options"):
        calls = 0
        assert client.get(path, params={"below": True}).status_code == 200
        assert calls <= 1, path  # not once per posting
