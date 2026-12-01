from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_career_prefilter import DATA, OVERVIEW, QA, VIENNA, posting

from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import PERSONAL_FILE
from lifeos.modules.career.commute import Commutes, OrsClient, waiting
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.career.scenarios import CACHE_FILE, coord
from lifeos.modules.jobsearch.model import Location
from lifeos.modules.jobsearch.router import build_router
from lifeos.modules.jobsearch.store import JobStore

PERSONAL = """name: Someone
homes:
  - {label: Home A, lat: 47.0, lon: 15.5}
scenarios:
  - {key: near-a, label: Near A, home: Home A, max_minutes: 20, rank: 1.0}
  - {key: wider-a, label: Wider A, home: Home A, max_minutes: 45, homeoffice_days: 2, rank: 0.85}
"""
NEAR = Location(city="Graz", lat=47.07, lon=15.44)
FARTHER = Location(city="Weiz", lat=47.2189, lon=15.6247)


class FakeOrs:
    """Answers the matrix API: one minute per km of latitude offset ×100."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        profile = request.url.path.rsplit("/", 1)[-1]
        self.calls.append((profile, body))
        assert request.headers["Authorization"] == "KEY"
        src = body["locations"][0]
        row = [abs(lat - src[1]) * 100 * 60 for _, lat in body["locations"][1:]]
        return httpx.Response(200, json={"durations": [row]})


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    root = tmp_path / "vault"
    for rel, text in {
        f"{PROFILES_DIR}/data/Profile.md": DATA,
        f"{PROFILES_DIR}/qa/Profile.md": QA,
        OVERVIEW_FILE: OVERVIEW,
        PERSONAL_FILE: PERSONAL,
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return Vault.open(root)


@pytest.fixture
def store(vault: Vault) -> JobStore:
    s = JobStore(vault)
    s.add([
        posting("a1", "Data Engineer", ["SQL", "Python"], locs=[NEAR]),
        posting("a2", "Data Engineer", ["SQL", "Python"], locs=[FARTHER]),
        posting("a3", "Analytics Engineer", ["SQL"], locs=[NEAR]),  # same place as a1
        posting("b1", "QA Engineer", ["Playwright"], locs=[VIENNA]),  # beyond the bound
    ])  # fmt: skip
    return s


@pytest.fixture
def fit(vault: Vault, store: JobStore) -> FitIndex:
    """A prefilter that waits for driving times, with every posting scored once."""
    index = FitIndex(vault, store, drive_times=True)
    index.refresh(10.0)
    return index


def client(fake: FakeOrs) -> OrsClient:
    return OrsClient("KEY", httpx.Client(transport=httpx.MockTransport(fake)), sleep=lambda s: None)


def test_fill_fetches_each_waiting_location_once(
    vault: Vault, store: JobStore, fit: FitIndex
) -> None:
    fake = FakeOrs()
    commutes = Commutes(vault)
    assert len(waiting(store)) == 3  # not the posting beyond the bound
    done = commutes.fill(client(fake), waiting(store))
    assert done == {"fetched": 2, "failed": 0, "left": 0, "requests": 1}
    assert [p for p, _ in fake.calls] == ["driving-car"]
    assert len(fake.calls[0][1]["destinations"]) == 2  # Graz and Weiz, not Vienna
    assert commutes.read()["Home A"][coord(47.07, 15.44)] == {"car": 7.0}
    again = commutes.fill(client(fake), waiting(store))
    assert again["fetched"] == 0 and len(fake.calls) == 1  # cached
    fit.refresh(10.0)  # the prefilter takes the minutes up: nothing is waiting any more
    assert waiting(store) == []
    assert store.row("devjobs:a1")["places"] == '["near-a"]'
    assert store.row("devjobs:a2")["places"] == '["wider-a"]'  # 21.9 minutes


def test_fill_stops_at_the_request_budget(vault: Vault, store: JobStore, fit: FitIndex) -> None:
    done = Commutes(vault).fill(client(FakeOrs()), waiting(store), max_requests=0)
    assert done["fetched"] == 0 and done["left"] == 2


def test_failed_requests_are_reported(vault: Vault, store: JobStore, fit: FitIndex) -> None:
    broken = OrsClient("KEY", httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(403, json={"error": "quota"}))), sleep=lambda s: None)  # fmt: skip
    done = Commutes(vault).fill(broken, waiting(store))
    assert done["failed"] == 2 and not vault.resolve(CACHE_FILE).exists()
    assert broken.last_error == "HTTP 403 from api.heigit.org"


def test_a_location_without_a_route_is_settled(
    vault: Vault, store: JobStore, fit: FitIndex
) -> None:
    def fake(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://api.heigit.org/openrouteservice/v2/matrix/")
        return httpx.Response(200, json={"durations": [[600.0, None]]})

    ors = OrsClient("KEY", httpx.Client(transport=httpx.MockTransport(fake)), sleep=lambda s: None)
    Commutes(vault).fill(ors, waiting(store))
    fit.refresh(10.0)
    assert waiting(store) == []  # no route is an answer too: not asked again
    assert store.row("devjobs:a2")["reach"] == 0


def test_annotate_and_sorting_follow_the_scenario(
    vault: Vault, store: JobStore, fit: FitIndex
) -> None:
    commutes = Commutes(vault)
    commutes.fill(client(FakeOrs()), waiting(store))
    fits = fit.all(list(store.index()))
    near = commutes.annotate(fits["devjobs:a1"])
    assert near == {"homes": {"Home A": {"car": 7.0, "estimated": False}}, "minutes": 7.0,
                    "factor": 1.0}  # fmt: skip
    far = commutes.annotate(fits["devjobs:a2"])  # 21.9 minutes: the wider scenario
    assert far["minutes"] == pytest.approx(21.9) and far["factor"] == 0.85
    assert commutes.annotate(fits["devjobs:b1"]) == {"homes": {}, "minutes": None, "factor": 1.0}

    app = FastAPI()
    app.include_router(build_router(store, "UTC", fit, None, commutes))
    api = TestClient(app)
    rows = api.get("/api/jobsearch/postings", params={"sort": "fit"}).json()["items"]
    keys = [r["key"] for r in rows]
    assert keys.index("devjobs:a1") < keys.index("devjobs:a2")  # same fit, better scenario
    row = next(r for r in rows if r["key"] == "devjobs:a1")
    assert row["commute"]["homes"]["Home A"]["car"] == 7.0
    detail = api.get("/api/jobsearch/postings/devjobs/a2").json()
    assert detail["commute"]["minutes"] == pytest.approx(21.9)
    assert detail["fit"]["scenario_label"] == "Wider A"
