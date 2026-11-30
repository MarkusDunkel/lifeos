from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_career_prefilter import DATA, OVERVIEW, PERSONAL, QA, posting

from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import PERSONAL_FILE
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.jobsearch.model import Location, Posting
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.market.geo import Geocoder, query_of
from lifeos.modules.market.router import build_router
from lifeos.modules.market.service import MarketService
from lifeos.modules.market.skills import SkillVocabulary, vocabulary_from
from lifeos.modules.market.source import MarketItem, SourceBlocked, SourceGone
from lifeos.modules.market.store import MarketStore

GRAZ_DESC = "Wir suchen Verstärkung. Du kennst SQL, Python und Spark und sprichst Deutsch."


def board_posting(pid: str, title: str, desc: str = GRAZ_DESC, city: str = "Graz") -> Posting:
    return Posting(source="board", id=pid, url=f"https://example.org/jobs/{pid}", title=title,
                   company="ACME", description=desc,
                   locations=[Location(city=city, region="Steiermark", country="AT")])  # fmt: skip


class FakeSource:
    name = "board"
    label = "board.example"
    min_delay = 1.0

    def __init__(self, items: dict[str, MarketItem | Exception]) -> None:
        self.items = items
        self.listed: dict[str, str | None] = {k: "2026-11-30" for k in items}
        self.fetched: list[str] = []

    def listing(self) -> dict[str, str | None]:
        return dict(self.listed)

    def fetch(self, posting_id: str) -> MarketItem:
        self.fetched.append(posting_id)
        item = self.items[posting_id]
        if isinstance(item, Exception):
            raise item
        return item


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


PLACES = {"Graz": (47.07, 15.44), "Wien": (48.21, 16.37)}


def geocoder(store: MarketStore, calls: list[str] | None = None) -> Geocoder:
    def handler(request: httpx.Request) -> httpx.Response:
        text = request.url.params["q"]
        if calls is not None:
            calls.append(text)
        city = text.split(",")[0]
        if city == "Broken":
            return httpx.Response(410)
        if city not in PLACES:
            return httpx.Response(200, json=[])
        lat, lon = PLACES[city]
        return httpx.Response(200, json=[{"lat": str(lat), "lon": str(lon), "display_name": city}])

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return Geocoder(store, http=http, sleep=lambda s: None)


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
def market(vault: Vault) -> MarketStore:
    return MarketStore(Database.for_vault(vault))


@pytest.fixture
def jobs(vault: Vault) -> JobStore:
    s = JobStore(vault)
    # the curated board: its skill lists make the vocabulary (Kotlin three times)
    s.add([posting(f"d{i}", "Backend Developer", ["Kotlin", "SQL"]) for i in range(3)])
    return s


def service(vault: Vault, market: MarketStore, jobs: JobStore, clock: Clock | None = None):
    clock = clock or Clock()
    return MarketService(market, jobs, FitIndex(vault, jobs), geocoder(market),
                         clock=clock, sleep=clock.sleep)  # fmt: skip


# -- store ----------------------------------------------------------------------------------


def test_listing_tracks_new_gone_and_back(market: MarketStore) -> None:
    assert market.apply_listing("board", {"1": "a", "2": "a"})["new"] == 2
    r = market.apply_listing("board", {"2": "b", "3": None})
    assert (r["new"], r["gone"], r["changed"]) == (1, 1, 1)
    assert market.row("board", "1")["gone_at"]
    r = market.apply_listing("board", {"1": "a", "2": "b", "3": None})
    assert r["back"] == 1 and market.row("board", "1")["gone_at"] is None
    assert market.pending("board", 10) == ["3", "2", "1"]  # newest ids first


def test_vocabulary_matches_short_terms_case_sensitively() -> None:
    vocab = SkillVocabulary(["SQL", "Go", "Python", "C++", ".NET"])
    found = vocab.extract("Wir go-live mit python, SQL, C++ und .NET. Go ist nett.")
    assert found == ["Python", "SQL", "C++", ".NET", "Go"]
    index = {"devjobs:1": {"skills": ["Kotlin"]}, "devjobs:2": {"skills": ["kotlin"]},
             "board:1": {"skills": ["Kotlin"]}}  # fmt: skip
    vocab = vocabulary_from(index, ["Spark"], exclude_sources=["board"], min_count=2)
    assert sorted(vocab.canon) == ["kotlin", "spark"]


def test_geocoder_caches_found_and_unknown_places(market: MarketStore) -> None:
    calls: list[str] = []
    geo = geocoder(market, calls)
    p = board_posting("1", "x")
    p.locations.append(Location(city="Nirgendwo", country="AT"))
    p.locations.append(Location(city="Remote"))
    assert geo.locate(p) is True
    assert (p.locations[0].lat, p.locations[1].lat) == (47.07, None)
    geo.locate(board_posting("2", "y"))
    assert calls == ["Graz, Steiermark", "Nirgendwo"]  # the cache answers the second time
    assert query_of("Salzburg (Stadt)", "Salzburg", "at") == "Salzburg|AT"
    assert query_of("Wien 3. Bezirk", "Wien", "AT") == "Wien|AT"
    assert query_of("Wien 10., Favoriten", "Wien", "AT") == "Wien|AT"
    assert query_of("St. Pölten", "Niederösterreich", "AT") == "St. Pölten, Niederösterreich|AT"


def test_geocoder_switched_off_leaves_places_open(market: MarketStore) -> None:
    p = board_posting("1", "x")
    assert Geocoder(market, enabled=False).locate(p) is False and p.locations[0].lat is None


def test_geocoder_stops_at_an_error_and_logs_no_url(market: MarketStore, caplog) -> None:
    calls: list[str] = []
    geo = geocoder(market, calls)
    p = board_posting("1", "x", city="Broken")
    p.locations.append(Location(city="Graz"))
    assert geo.locate(p) is False and calls == ["Broken, Steiermark"]  # no second call
    assert "410" in caplog.text and "http" not in caplog.text.lower()
    assert market.geo("Broken, Steiermark|AT") is None  # not cached: tried again later


# -- the round ------------------------------------------------------------------------------


def test_round_fetches_scores_and_promotes(vault: Vault, market: MarketStore, jobs: JobStore):
    source = FakeSource({
        "10": MarketItem(board_posting("10", "Data Engineer"), {"home_office": True}),
        "11": MarketItem(board_posting("11", "Koch (m/w/d)", "Kochen mit Leidenschaft.")),
        "12": MarketItem(board_posting("12", "Data Engineer", city="Wien")),  # too far
        "13": SourceGone(),
        "14": RuntimeError("timeout"),
    })  # fmt: skip
    events = service(vault, market, jobs).run([source], 60, promote_fit=25)
    assert events[0] == "board listed 5 (+5, −0)"
    assert "board fetched 3, 1 failed" in events
    row = market.row("board", "10")
    assert row["fit_profile"] == "data" and row["fit"] >= 25 and row["reach"] == 1
    assert "SQL" in row["skills"] and row["home_office"] == 1
    assert market.row("board", "11")["fit"] < 25
    assert market.row("board", "12")["reach"] == 0
    assert market.row("board", "13")["gone_at"] and market.row("board", "14")["attempts"] == 1
    assert {k for k in jobs.index() if k.startswith("board:")} == {"board:10"}
    # the copy in the job search carries the coordinates and the skills
    copy = jobs.posting("board:10")
    assert copy.locations[0].lat == 47.07 and "Python" in copy.skills


def test_fetching_stops_at_the_budget_and_continues(vault, market, jobs) -> None:
    source = FakeSource({str(i): MarketItem(board_posting(str(i), "Koch")) for i in range(10)})
    clock = Clock()
    service(vault, market, jobs, clock).run([source], 3.5, promote_fit=25)
    assert len(source.fetched) == 4  # 0 s, 1 s, 2 s, 3 s
    service(vault, market, jobs, clock).run([source], 100, promote_fit=25)
    assert len(source.fetched) == 10 and len(set(source.fetched)) == 10


def test_a_blocked_source_stops_and_an_empty_listing_is_refused(vault, market, jobs) -> None:
    source = FakeSource({"1": SourceBlocked("403"), "2": MarketItem(board_posting("2", "x"))})
    events = service(vault, market, jobs).run([source], 60, promote_fit=25)
    assert (
        any("blocked" in e for e in events) and source.fetched == ["2", "1"][: len(source.fetched)]
    )
    market.add_run("board", "listing", {}, at="2000-01-01T00:00:00+00:00")
    source.listed = {}
    later = MarketService(market, jobs, FitIndex(vault, jobs), geocoder(market),
                          now=lambda: datetime.now(UTC) + timedelta(days=1))  # fmt: skip
    assert any("listing is empty" in e for e in later.run([source], 1, promote_fit=25))
    assert market.row("board", "2")["gone_at"] is None


def test_decisions_and_going_offline_reach_the_job_search(vault, market, jobs) -> None:
    source = FakeSource({
        "10": MarketItem(board_posting("10", "Data Engineer")),
        "11": MarketItem(board_posting("11", "Koch", "Kochen.")),
    })  # fmt: skip
    svc = service(vault, market, jobs)
    svc.run([source], 60, promote_fit=25)
    market.decide("board", "11", "manual")  # promoted by hand although it does not fit
    svc.sync("board")
    assert "board:11" in jobs.index()
    market.decide("board", "10", "rejected")
    svc.sync("board")
    assert jobs.index()["board:10"].get("goneAt")
    market.decide("board", "10", None)
    svc.run([source], 60, promote_fit=25)  # the rule promotes it again
    assert not jobs.index()["board:10"].get("goneAt")


def test_the_curated_board_leads_duplicates(vault, market, jobs) -> None:
    source = FakeSource({"10": MarketItem(board_posting("10", "Data Engineer"))})
    service(vault, market, jobs).run([source], 60, promote_fit=25)
    assert "duplicateOf" not in jobs.index()["board:10"]
    # the same job turns up on devjobs later: devjobs takes the lead
    jobs.add([posting("d9", "Data Engineer", ["SQL"])])
    index = jobs.index()
    assert index["board:10"]["duplicateOf"] == "devjobs:d9"
    assert "duplicateOf" not in index["devjobs:d9"]
    # and when it goes offline, the other board's posting leads again
    jobs.diff("devjobs", [k.split(":")[1] for k in index if k.startswith("devjobs:d")
                          and k != "devjobs:d9"])  # fmt: skip
    assert "duplicateOf" not in jobs.index()["board:10"]


# -- API ------------------------------------------------------------------------------------


def test_api_lists_decides_and_analyses(vault, market, jobs) -> None:
    source = FakeSource({
        "10": MarketItem(board_posting("10", "Data Engineer"),
                         {"job_level": "Berufserfahrung", "home_office": True, "agency": False}),
        "11": MarketItem(board_posting("11", "Koch", "Kochen."), {"agency": True}),
    })  # fmt: skip
    svc = service(vault, market, jobs)
    svc.run([source], 60, promote_fit=25)
    app = FastAPI()
    app.include_router(build_router(market, svc, jobs, [source], 25))
    client = TestClient(app)
    status = client.get("/api/market/status").json()
    assert status["sources"][0]["counts"]["promoted"] == 1
    rows = client.get("/api/market/postings", params={"sort": "fit"}).json()
    assert rows["total"] == 2 and rows["rows"][0]["key"] == "board:10"
    assert rows["rows"][0]["inJobs"] is True and rows["rows"][0]["sourceLabel"] == "board.example"
    assert client.get("/api/market/postings", params={"q": "koch"}).json()["total"] == 1
    r = client.post("/api/market/postings/board/11/decision", json={"decision": "manual"})
    assert r.json()["added"] == 1
    assert client.post("/api/market/postings/board/11/decision",
                       json={"decision": "auto"}).status_code == 400  # fmt: skip
    detail = client.get("/api/market/postings/board/10").json()
    assert detail["facts"]["job_level"] == "Berufserfahrung" and detail["posting"]["title"]
    stats = client.get("/api/market/stats").json()
    assert stats["postings"] == 2 and stats["agency"]["yes"] == 1
    assert stats["homeOffice"] == {"yes": 1, "known": 1, "share": 1.0}
    assert stats["jobs"] == {"promoted": 2, "own": 2, "duplicates": 0}
    assert ["SQL", 1] in stats["skills"]
