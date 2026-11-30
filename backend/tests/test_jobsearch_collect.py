from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from test_career_prefilter import DATA, OVERVIEW, PERSONAL, QA, posting

from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import PERSONAL_FILE
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.jobsearch.collect import Collector
from lifeos.modules.jobsearch.geo import Geocoder, query_of
from lifeos.modules.jobsearch.model import Location, Posting
from lifeos.modules.jobsearch.skills import SkillVocabulary, vocabulary_from
from lifeos.modules.jobsearch.source import (
    BUILTIN,
    SourceBlocked,
    SourceGone,
    SourceItem,
    job_sources,
)
from lifeos.modules.jobsearch.store import JobStore

GRAZ_DESC = "Wir suchen Verstärkung. Du kennst SQL, Python und Spark und sprichst Deutsch."


def board_posting(pid: str, title: str, desc: str = GRAZ_DESC, city: str = "Graz") -> Posting:
    return Posting(source="board", id=pid, url=f"https://example.org/jobs/{pid}", title=title,
                   company="ACME", description=desc,
                   locations=[Location(city=city, region="Steiermark", country="AT")])  # fmt: skip


class FakeSource:
    name = "board"
    label = "board.example"
    collect = "server"
    steps = ("geocode", "skills_from_text")
    min_delay = 1.0

    def __init__(self, items: dict[str, SourceItem | Exception]) -> None:
        self.items = items
        self.listed: dict[str, str | None] = {k: "2026-11-30" for k in items}
        self.fetched: list[str] = []

    def listing(self) -> dict[str, str | None]:
        return dict(self.listed)

    def fetch(self, posting_id: str) -> SourceItem:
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


def geocoder(store: JobStore, calls: list[str] | None = None) -> Geocoder:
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
def jobs(vault: Vault) -> JobStore:
    s = JobStore(vault)
    # a board with skill lists: they make the vocabulary (Kotlin three times)
    s.add([posting(f"d{i}", "Backend Developer", ["Kotlin", "SQL"]) for i in range(3)])
    return s


def collector(vault: Vault, jobs: JobStore, source: FakeSource, clock: Clock | None = None,
              **kw) -> Collector:  # fmt: skip
    clock = clock or Clock()
    geo = geocoder(jobs)
    fit = FitIndex(vault, jobs, [*BUILTIN, source], geo)
    return Collector(jobs, fit, geo, clock=clock, sleep=clock.sleep, **kw)


# -- sources ------------------------------------------------------------------------------------


def test_built_in_sources_are_pushed_and_need_no_steps() -> None:
    sources = job_sources()
    assert [(s.name, s.collect, s.steps) for s in sources] == [("devjobs", "pc", ())]


def test_listing_tracks_new_gone_and_back(jobs: JobStore) -> None:
    assert jobs.apply_listing("board", {"1": "a", "2": "a"})["new"] == 2
    r = jobs.apply_listing("board", {"2": "b", "3": None})
    assert (r["new"], r["gone"], r["changed"]) == (1, 1, 1)
    assert jobs.row("board:1")["gone_at"]
    r = jobs.apply_listing("board", {"1": "a", "2": "b", "3": None})
    assert r["back"] == 1 and jobs.row("board:1")["gone_at"] is None
    assert jobs.pending("board", 10) == ["3", "2", "1"]  # newest ids first


def test_vocabulary_matches_short_terms_case_sensitively() -> None:
    vocab = SkillVocabulary(["SQL", "Go", "Python", "C++", ".NET"])
    found = vocab.extract("Wir go-live mit python, SQL, C++ und .NET. Go ist nett.")
    assert found == ["Python", "SQL", "C++", ".NET", "Go"]
    index = {"devjobs:1": {"skills": ["Kotlin"]}, "devjobs:2": {"skills": ["kotlin"]},
             "board:1": {"skills": ["Kotlin"]}}  # fmt: skip
    vocab = vocabulary_from(index, ["Spark"], exclude_sources=["board"], min_count=2)
    assert sorted(vocab.canon) == ["kotlin", "spark"]


def test_geocoder_caches_found_and_unknown_places(jobs: JobStore) -> None:
    calls: list[str] = []
    geo = geocoder(jobs, calls)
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


def test_geocoder_switched_off_leaves_places_open(jobs: JobStore) -> None:
    p = board_posting("1", "x")
    assert Geocoder(jobs, enabled=False).locate(p) is False and p.locations[0].lat is None


def test_geocoder_stops_at_an_error_and_logs_no_url(jobs: JobStore, caplog) -> None:
    calls: list[str] = []
    geo = geocoder(jobs, calls)
    p = board_posting("1", "x", city="Broken")
    p.locations.append(Location(city="Graz"))
    assert geo.locate(p) is False and calls == ["Broken, Steiermark"]  # no second call
    assert "410" in caplog.text and "http" not in caplog.text.lower()
    assert jobs.geo("Broken, Steiermark|AT") is None  # not cached: tried again later


# -- the round ------------------------------------------------------------------------------


def test_round_fetches_prepares_and_scores(vault: Vault, jobs: JobStore) -> None:
    source = FakeSource({
        "10": SourceItem(board_posting("10", "Data Engineer"), {"home_office": True}),
        "11": SourceItem(board_posting("11", "Koch (m/w/d)", "Kochen mit Leidenschaft.")),
        "12": SourceItem(board_posting("12", "Data Engineer", city="Wien")),  # too far
        "13": SourceGone(),
        "14": RuntimeError("timeout"),
    })  # fmt: skip
    events = collector(vault, jobs, source).run([*BUILTIN, source], 60)
    assert events[0] == "board listed 5 (+5, −0)"
    assert "board fetched 3, 1 failed" in events and "scored 6" in events
    row = jobs.row("board:10")
    assert row["fit_profile"] == "data" and row["fit"] >= 35 and row["reach"] == 1
    assert "SQL" in row["skills"] and row["home_office"] == 1
    assert jobs.row("board:11")["fit"] < 25
    assert jobs.row("board:12")["reach"] == 0
    assert jobs.row("board:13")["gone_at"] and jobs.row("board:14")["attempts"] == 1
    # the posting carries the coordinates and the skills found in its text
    stored = jobs.posting("board:10")
    assert stored.locations[0].lat == 47.07 and "Python" in stored.skills
    # the pushed board went through the same scoring, without preparation steps
    assert jobs.row("devjobs:d0")["fit_signature"]
    assert jobs.posting("devjobs:d0").skills == ["Kotlin", "SQL"]
    # every posting is in the one catalogue, whatever its fit
    assert {k for k in jobs.index() if k.startswith("board:")} == {
        "board:10", "board:11", "board:12"}  # fmt: skip


def test_fetching_stops_at_the_budget_and_continues(vault: Vault, jobs: JobStore) -> None:
    source = FakeSource({str(i): SourceItem(board_posting(str(i), "Koch")) for i in range(10)})
    clock = Clock()
    collector(vault, jobs, source, clock).run([source], 3.5)
    assert len(source.fetched) == 4  # 0 s, 1 s, 2 s, 3 s
    collector(vault, jobs, source, clock).run([source], 100)
    assert len(source.fetched) == 10 and len(set(source.fetched)) == 10


def test_a_blocked_source_stops_and_an_empty_listing_is_refused(vault, jobs) -> None:
    source = FakeSource({"1": SourceBlocked("403"), "2": SourceItem(board_posting("2", "x"))})
    events = collector(vault, jobs, source).run([source], 60)
    assert any("blocked" in e for e in events)
    assert source.fetched == ["2", "1"][: len(source.fetched)]
    jobs.add_run("board", "listing", {}, at="2000-01-01T00:00:00+00:00")
    source.listed = {}
    later = collector(vault, jobs, source, now=lambda: datetime.now(UTC) + timedelta(days=1))
    assert any("listing is empty" in e for e in later.run([source], 1))
    assert jobs.row("board:2")["gone_at"] is None


def test_pushed_sources_are_not_fetched(vault: Vault, jobs: JobStore) -> None:
    source = FakeSource({"1": SourceItem(board_posting("1", "x"))})
    source.collect = "pc"
    assert collector(vault, jobs, source).run([source], 60) == ["scored 3"]
    assert source.fetched == []


def test_the_preferred_board_leads_duplicates(vault: Vault, jobs: JobStore) -> None:
    source = FakeSource({"10": SourceItem(board_posting("10", "Data Engineer"))})
    collector(vault, jobs, source).run([source], 60)
    assert "duplicateOf" not in jobs.index()["board:10"]
    # the same job turns up on the preferred board later: that one takes the lead
    jobs.add([posting("d9", "Data Engineer", ["SQL"])])
    index = jobs.index()
    assert index["board:10"]["duplicateOf"] == "devjobs:d9"
    assert "duplicateOf" not in index["devjobs:d9"]
    # and when it goes offline, the other board's posting leads again
    jobs.diff("devjobs", ["d0", "d1", "d2"])
    assert "duplicateOf" not in jobs.index()["board:10"]
