from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_devjobs import ID1, ID2, Site

from lifeos.connectors.devjobs.client import DevjobsClient
from lifeos.core.auth import hash_password
from lifeos.core.config import Settings
from lifeos.main import create_app
from lifeos.modules.jobsearch.importer import ImportServer, run_import
from lifeos.modules.jobsearch.model import Posting

PASSWORD = "correct horse battery staple"
TOKEN = "t" * 40


def posting(posting_id: str, title: str = "Developer") -> dict:
    return Posting(
        source="devjobs",
        id=posting_id,
        url=f"https://devjobs.at/job/{posting_id}",
        title=title,
        company="Example GmbH",
    ).model_dump(mode="json")


@pytest.fixture
def app_settings(vault_root: Path) -> Settings:
    return Settings(
        vault_root=vault_root,
        session_secret="x" * 40,
        password_hash=hash_password(PASSWORD),
        jobsearch_import_token=TOKEN,
        timezone="Europe/Vienna",
    )


@pytest.fixture
def machine(app_settings: Settings) -> TestClient:
    return TestClient(create_app(app_settings), headers={"Authorization": f"Bearer {TOKEN}"})


@pytest.fixture
def browser(app_settings: Settings) -> TestClient:
    c = TestClient(create_app(app_settings))
    assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
    return c


def test_token_only_opens_the_import_routes(app_settings: Settings) -> None:
    anon = TestClient(create_app(app_settings))
    assert anon.get("/api/jobsearch/import/status").status_code == 401
    wrong = {"Authorization": "Bearer " + "w" * 40}
    assert anon.get("/api/jobsearch/import/status", headers=wrong).status_code == 401
    good = {"Authorization": f"Bearer {TOKEN}"}
    assert anon.get("/api/jobsearch/import/status", headers=good).status_code == 200
    assert anon.get("/api/jobsearch/status", headers=good).status_code == 401
    assert anon.get("/api/notes", headers=good).status_code == 401


def test_import_disabled_without_token(vault_root: Path) -> None:
    settings = Settings(vault_root=vault_root, session_secret="x" * 40)
    anon = TestClient(create_app(settings))
    r = anon.get("/api/jobsearch/import/status", headers={"Authorization": "Bearer "})
    assert r.status_code == 401


def test_diff_postings_finish_cycle(machine: TestClient, browser: TestClient) -> None:
    r = machine.post("/api/jobsearch/import/diff", json={"source": "devjobs", "ids": [ID1, ID2]})
    assert r.json()["unknown"] == [ID1, ID2]

    r = machine.post("/api/jobsearch/import/postings", json={"postings": [posting(ID1)]})
    assert r.json()["stored"] == 1 and r.json()["added"] == 1
    r = machine.post("/api/jobsearch/import/diff", json={"source": "devjobs", "ids": [ID1, ID2]})
    assert r.json()["unknown"] == [ID2] and r.json()["known"] == 1

    # ID1 disappears from the board: marked as gone, hidden from the list
    machine.post("/api/jobsearch/import/postings", json={"postings": [posting(ID2)]})
    r = machine.post("/api/jobsearch/import/diff", json={"source": "devjobs", "ids": [ID2]})
    assert r.json()["gone"] == 1

    assert machine.get("/api/jobsearch/import/status").json()["doneToday"] is False
    r = machine.post("/api/jobsearch/import/finish", json={"source": "devjobs", "new": 2})
    assert r.json()["doneToday"] is True

    status = browser.get("/api/jobsearch/status").json()
    assert status["counts"]["active"] == 1 and status["counts"]["gone"] == 1
    page = browser.get("/api/jobsearch/postings").json()
    assert page["total"] == 1 and [row["id"] for row in page["items"]] == [ID2]
    assert "description" not in page["items"][0]
    detail = browser.get(f"/api/jobsearch/postings/devjobs/{ID2}").json()
    assert detail["title"] == "Developer" and "description" in detail
    assert browser.get(f"/api/jobsearch/postings/devjobs/{'0' * 32}").status_code == 404


def test_incomplete_import_is_not_done_today(machine: TestClient) -> None:
    machine.post("/api/jobsearch/import/finish", json={"source": "devjobs", "complete": False})
    assert machine.get("/api/jobsearch/import/status").json()["doneToday"] is False


def test_invalid_input_is_rejected(machine: TestClient) -> None:
    bad_id = machine.post("/api/jobsearch/import/diff", json={"source": "devjobs", "ids": ["../x"]})
    assert bad_id.status_code == 400
    bad_source = machine.post("/api/jobsearch/import/diff", json={"source": "../x", "ids": []})
    assert bad_source.status_code == 400
    bad_posting = posting(ID1) | {"id": "../../etc"}
    r = machine.post("/api/jobsearch/import/postings", json={"postings": [bad_posting]})
    assert r.status_code == 422


def test_run_import_end_to_end(machine: TestClient, browser: TestClient) -> None:
    """PC importer against the real API (via the test client) and a fake devjobs.at."""

    def to_app(request: httpx.Request) -> httpx.Response:
        r = machine.request(
            request.method,
            request.url.path,
            content=request.content,
            headers={"Content-Type": "application/json"},
        )
        return httpx.Response(r.status_code, content=r.content)

    server = ImportServer("http://test", TOKEN, transport=httpx.MockTransport(to_app))
    site = Site()
    devjobs = DevjobsClient(httpx.MockTransport(site), sleep=lambda s: None)

    first = run_import(server, devjobs, limit=1)
    assert (first.listed, first.new, first.complete) == (2, 1, False)
    second = run_import(server, devjobs)
    assert (second.new, second.pending, second.complete) == (1, 1, True)
    third = run_import(server, devjobs)
    assert third.new == 0 and third.pending == 0
    assert sum(1 for call in site.calls if call.startswith("/job/")) == 2  # nothing fetched twice
    items = browser.get("/api/jobsearch/postings").json()["items"]
    assert {row["id"] for row in items} == {ID1, ID2}
    assert browser.get("/api/jobsearch/status").json()["doneToday"] is True


# -- API contract ---------------------------------------------------------------------------


def test_status_names_every_field_also_for_an_empty_pool(browser: TestClient) -> None:
    status = browser.get("/api/jobsearch/status").json()
    assert status["lastImport"] is None and status["runs"] == []
    assert status["counts"] == {"active": 0, "duplicates": 0, "reposts": 0, "gone": 0}
    devjobs = next(s for s in status["sources"] if s["name"] == "devjobs")
    assert set(devjobs) == {"name", "label", "collect", "steps", "installed", "counts", "lastRun"}
    assert devjobs["counts"]["total"] == 0 and devjobs["lastRun"] is None


def test_import_answers_keep_their_fields(machine: TestClient) -> None:
    diff = machine.post("/api/jobsearch/import/diff", json={"source": "devjobs", "ids": [ID1]})
    assert diff.json() == {"unknown": [ID1], "known": 0, "gone": 0, "back": 0}
    stored = machine.post("/api/jobsearch/import/postings", json={"postings": [posting(ID1)]})
    assert stored.json() == {"stored": 1, "added": 1, "duplicates": 0, "reposts": 0}
    run = machine.post("/api/jobsearch/import/finish", json={"source": "devjobs", "new": 1}).json()
    assert run["run"]["source"] == "devjobs" and run["run"]["new"] == 1 and run["run"]["at"]
    assert run["run"]["complete"] is True and run["run"]["pruned"] == 0
    assert machine.get("/api/jobsearch/import/status").json()["lastImport"] == run["run"]


def test_status_reads_a_run_recorded_by_an_older_version(tmp_path: Path) -> None:
    from fastapi import FastAPI

    from lifeos.core.vault import Vault
    from lifeos.modules.jobsearch.router import build_router
    from lifeos.modules.jobsearch.store import JobStore

    store = JobStore(Vault(tmp_path))
    store.add_run("devjobs", "import", {"at": "2026-01-01T00:00:00+00:00", "listed": 3})
    app = FastAPI()
    app.include_router(build_router(store, "UTC"))
    client = TestClient(app)
    last = client.get("/api/jobsearch/status").json()["lastImport"]
    assert last["listed"] == 3 and last["errors"] == [] and last["complete"] is False
    # without profiles and without the AI matcher the pages still get complete answers
    assert client.get("/api/jobsearch/matcher").json()["configured"] is False
    assert client.get("/api/jobsearch/matcher").json()["dailyLimits"] == {}
    options = client.get("/api/jobsearch/fit/options").json()
    assert options["profiles"] == [] and options["scenarios"] == []
    assert {"name": "devjobs", "label": "devjobs.at"} in options["sources"]
    assert client.get("/api/jobsearch/map").json() == {"items": []}


def test_the_contract_names_the_answers_of_the_job_pages(browser: TestClient) -> None:
    paths = browser.get("/openapi.json").json()["paths"]

    def answer(path: str, method: str = "get") -> str:
        schema = paths[path][method]["responses"]["200"]["content"]["application/json"]["schema"]
        return schema["$ref"].rsplit("/", 1)[-1]

    assert answer("/api/jobsearch/status") == "JobsearchStatusOut"
    assert answer("/api/jobsearch/matcher") == "MatcherStatusOut"
    assert answer("/api/jobsearch/map") == "MapOut"
    assert answer("/api/jobsearch/fit/options") == "FitOptionsOut"
    assert answer("/api/jobsearch/postings/{source}/{posting_id}/decision", "post") == (
        "DecisionSavedOut"
    )
    assert answer("/api/jobsearch/postings") == "PostingsPageOut"
    assert answer("/api/jobsearch/recommendations") == "RecommendationsOut"
    assert answer("/api/jobsearch/postings/{source}/{posting_id}") == "PostingDetailOut"
    assert answer("/api/applications", "post") == "ApplicationStartedOut"


def test_catalogue_and_detail_name_every_field_without_profiles_or_matcher(
    machine: TestClient, browser: TestClient
) -> None:
    machine.post("/api/jobsearch/import/postings", json={"postings": [posting(ID1)]})
    page = browser.get("/api/jobsearch/postings").json()
    assert page["total"] == 1 and page["offset"] == 0
    row = page["items"][0]
    assert row["key"] == f"devjobs:{ID1}" and row["sourceLabel"] == "devjobs.at"
    assert row["place"] == "" and row["locations"] == [] and row["salary"] is None
    assert row["goneAt"] is None and row["application"] is None and row["duplicateCount"] == 0
    # what a stage has not produced yet is null, not left out
    assert row["assessment"] is None and row["decision"] is None
    assert row["fit"]["fit"] == 0 and row["fit"]["profile"] is None  # no profiles in the vault
    assert row["fit"]["homes"] == [] and row["fit"]["nearest"] is None

    detail = browser.get(f"/api/jobsearch/postings/devjobs/{ID1}").json()
    assert detail["title"] == "Developer" and detail["description"] == ""
    assert detail["related"] == [] and detail["trace"] == [] and detail["facts"] == {}
    assert detail["assessment"] is None and detail["screen"] is None
    assert detail["queued"] is False and detail["decision"] is None
    assert detail["diagnosis"]["stage"] == "prefilter"
    assert detail["commute"] == {"homes": {}, "minutes": None, "factor": 1.0}
    assert browser.get("/api/jobsearch/postings/devjobs/unknown").status_code == 404
