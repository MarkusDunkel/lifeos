from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import PERSONAL_FILE
from lifeos.modules.career.prefilter import FitIndex, Scorer, fit_from, terms
from lifeos.modules.career.profiles import (
    OVERVIEW_FILE,
    PROFILES_DIR,
    parse_overview,
    parse_profile,
)
from lifeos.modules.career.scenarios import (
    CACHE_FILE,
    Home,
    Scenario,
    coord,
    haversine,
    load_homes,
    load_scenarios,
)
from lifeos.modules.jobsearch.decisions import Decisions, stage_of
from lifeos.modules.jobsearch.model import Location, Posting
from lifeos.modules.jobsearch.router import build_router
from lifeos.modules.jobsearch.store import JobStore

DATA = """# Data Engineer / Data Platform Engineer

## Typische Stellentitel

- Data Engineer
- Analytics Engineer

## Skills

| Skill | Anteil | Begründung |
|---|---|---|
| SQL | Kern | x |
| Python | Kern | x |
| Databricks / Spark | Kern | x |
| Airflow / Dagster | Neben | x |
| ERP-Integration (SAP/Odoo) | Rand | x |
"""

QA = """# Test Automation Engineer

## Typische Stellentitel

- QA Engineer

## Skills

| Skill | Anteil |
|---|---|
| Playwright | Kern |
| Python | Neben |
"""

OVERVIEW = """| Profil | Gewicht % | Status |
|---|---|---|
| `data` | 70 | aktiv |
| `qa` | 30 | aktiv |
| `old` | 0 | verworfen |

| Skill | Stand | Synonyme |
|---|---|---|
| Python | 2 | Python3 |
"""

PERSONAL = """name: Someone
homes:
  - {label: Home A, lat: 47.0, lon: 15.5}
  - {label: Home B, lat: 47.9, lon: 15.0}
  - {label: broken}
scenarios:
  - {key: near-a, label: Near A, home: Home A, max_minutes: 20, points: 10, region: a}
  - {key: wider-a, label: Wider A, home: Home A, max_minutes: 45, homeoffice_days: 2, region: a}
  - key: flat
    label: Flat
    states: [Wien]
    east_of: {Kärnten: 14.2}
    homeoffice_days: 2
    points: -10
    region: city
    how: a flat near the job, home at the weekend
  - {key: remote, label: Remote, remote: true, points: 10, region: city}
  - {key: ghost, label: Ghost, home: Nowhere, max_minutes: 10}
  - {key: near-a, label: Twice, remote: true}
  - {label: no key}
"""

HOME_A = Home("Home A", 47.0, 15.5)
NEAR = Scenario("near-a", "Near A", 1.0, home="Home A", max_minutes=20)
WIDER = Scenario("wider-a", "Wider A", 0.85, home="Home A", max_minutes=45, homeoffice_days=2)
FLAT = Scenario("flat", "Flat", 0.75, states=["Wien"], east_of={"Kärnten": 14.2},
                homeoffice_days=2)  # fmt: skip
REMOTE = Scenario("remote", "Remote", 1.0, remote=True)
SCENARIOS = [NEAR, WIDER, FLAT, REMOTE]

GRAZ = Location(city="Graz", lat=47.07, lon=15.44)
VIENNA = Location(city="Wien", lat=48.21, lon=16.37)


def posting(pid: str, title: str, skills: list[str], desc: str = "", locs=None) -> Posting:
    return Posting(source="devjobs", id=pid, url=f"https://example.org/{pid}", title=title,
                   company="ACME", skills=skills, description=desc,
                   locations=locs if locs is not None else [GRAZ])  # fmt: skip


def scorer(cache: dict | None = None, drive_times: bool = False) -> Scorer:
    profiles = [parse_profile(DATA, "data", "d"), parse_profile(QA, "qa", "q"),
                parse_profile(QA, "old", "o")]  # fmt: skip
    return Scorer(profiles, parse_overview(OVERVIEW), [HOME_A], SCENARIOS, cache=cache,
                  drive_times=drive_times)  # fmt: skip


def minutes(loc: Location, value: float | None) -> dict:
    return {"Home A": {coord(loc.lat, loc.lon): {"car": value}}}


def test_terms_split_compound_skill_names() -> None:
    assert terms("Databricks / Spark", []) == ["Databricks", "Spark"]
    assert terms("ERP-Integration (SAP/Odoo)", ["SAP"]) == ["ERP-Integration", "SAP", "Odoo"]
    assert terms("CI/CD", []) == ["CI/CD"]


def test_haversine_graz_vienna() -> None:
    assert haversine(47.07, 15.44, 48.21, 16.37) == pytest.approx(145, abs=5)


def test_titles_are_read_from_the_profile() -> None:
    assert parse_profile(DATA, "data", "d").titles == ["Data Engineer", "Analytics Engineer"]


def test_a_matching_posting_fits_its_profile_and_is_near() -> None:
    fit = scorer().score(posting("1", "Senior Data Engineer (m/w/d)", ["SQL", "Python"],
                                 "We use Spark and Airflow."))  # fmt: skip
    assert fit.profile == "data" and fit.profile_title.startswith("Data Engineer")
    data = fit.profiles[0]
    assert data.title_match == 100
    # SQL 3 + Python 3 (listed) + Spark 3×0.7 + Airflow 2×0.7 = 9.5 of 12 points
    assert data.skills == round(100 * 9.5 / 12)
    assert data.matched == ["SQL", "Python", "Databricks / Spark", "Airflow / Dagster"]
    assert [p.slug for p in fit.profiles] == ["data", "qa"]  # the dropped profile is ignored
    assert fit.homes[0].label == "Home A" and fit.homes[0].km < 10
    assert fit.homes[0].estimated and fit.homes[0].minutes < 20  # no routing service: estimate
    assert fit.scenario == "near-a" and fit.passed


def test_far_postings_do_not_pass_unless_remote() -> None:
    far = scorer().score(posting("2", "Data Engineer", ["SQL", "Python"], locs=[VIENNA]))
    assert not far.homes and far.nearest.label == "Home A" and not far.passed
    assert far.scenario is None and not far.reach
    remote = scorer().score(posting("3", "Data Engineer", ["SQL", "Python"],
                                    "This role is 100% remote.", locs=[VIENNA]))  # fmt: skip
    assert remote.remote and remote.passed and remote.scenario == "remote"


def test_aliases_and_word_boundaries() -> None:
    fit = scorer().score(posting("4", "QA Engineer", ["Python3"], "Sparkling office"))
    data = next(p for p in fit.profiles if p.slug == "data")
    assert "Python" in data.matched  # alias from the overview
    assert "Databricks / Spark" not in data.matched  # "Sparkling" is not Spark


def test_load_homes_skips_broken_entries(tmp_path: Path) -> None:
    vault = Vault.open(tmp_path)
    path = vault.resolve(PERSONAL_FILE)
    path.parent.mkdir(parents=True)
    path.write_text(PERSONAL, encoding="utf-8")
    assert [h.label for h in load_homes(vault)] == ["Home A", "Home B"]
    found = load_scenarios(vault)  # a home that does not exist, a second key, no key: skipped
    assert [s.key for s in found] == ["near-a", "wider-a", "flat", "remote"]
    assert found[1].condition() == "≥ 2 home office days a week"
    assert found[0].area() == "≤ 20 min by car from Home A" and found[0].condition() == ""
    assert found[2].public()["how"].startswith("a flat")


# -- cache and API ---------------------------------------------------------------------------


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    root = tmp_path / "vault"
    files = {
        f"{PROFILES_DIR}/data/Profile.md": DATA,
        f"{PROFILES_DIR}/qa/Profile.md": QA,
        OVERVIEW_FILE: OVERVIEW,
        PERSONAL_FILE: PERSONAL,
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return Vault.open(root)


@pytest.fixture
def store(vault: Vault) -> JobStore:
    s = JobStore(vault)
    s.add([
        posting("a1", "Data Engineer", ["SQL", "Python", "Spark"]),
        posting("b2", "QA Engineer", ["Playwright"], locs=[VIENNA]),
        posting("c3", "Office Manager", []),
    ])  # fmt: skip
    return s


def test_fit_index_stores_until_the_profiles_change(vault: Vault, store: JobStore) -> None:
    index = FitIndex(vault, store)
    keys = list(store.index())
    first = index.all(keys)
    assert first["devjobs:a1"].profile == "data"
    signature = store.fits(keys)["devjobs:a1"][1]
    index.all(keys)
    assert store.fits(keys)["devjobs:a1"][1] == signature
    assert store.row("devjobs:a1")["reach"] == 1 and store.row("devjobs:b2")["reach"] == 0
    overview = vault.resolve(OVERVIEW_FILE)
    overview.write_text(OVERVIEW.replace("| `qa` | 30 | aktiv |", "| `qa` | 30 | pausiert |"),
                        encoding="utf-8")  # fmt: skip
    again = index.all(keys)
    assert [p.slug for p in again["devjobs:b2"].profiles] == ["data"]
    assert store.fits(keys)["devjobs:a1"][1] != signature


def test_refresh_scores_what_is_due(vault: Vault, store: JobStore) -> None:
    index = FitIndex(vault, store)
    assert index.refresh(10.0) == 3 and index.refresh(10.0) == 0
    store.add([posting("d4", "Analytics Engineer", ["SQL"])])
    assert index.refresh(10.0) == 1
    assert store.row("devjobs:d4")["fit_profile"] == "data"


def test_the_scenario_follows_the_driving_minutes() -> None:
    def scenario_at(value: float | None) -> tuple[str | None, float]:
        fit = scorer(minutes(GRAZ, value), drive_times=True).score(
            posting("s", "Data Engineer", ["SQL", "Python"]))  # fmt: skip
        return fit.scenario

    assert scenario_at(15) == "near-a"
    assert scenario_at(20) == "near-a"
    assert scenario_at(30) == "wider-a"
    assert scenario_at(50) is None  # beyond every limit
    assert scenario_at(None) is None  # fetched, but no road leads there
    wider = scorer(minutes(GRAZ, 30), drive_times=True).score(posting("s", "Data Engineer", []))
    assert wider.homeoffice_days == 2 and wider.scenario_label == "Wider A" and not wider.pending
    assert wider.minutes == 30


def test_missing_minutes_leave_a_posting_pending() -> None:
    s = scorer({}, drive_times=True)
    waiting = s.score(posting("p1", "Data Engineer", ["SQL", "Python"]))
    assert waiting.pending and waiting.scenario is None and not waiting.passed
    assert waiting.homes[0].minutes is None
    # an area holds already, but a better scenario is still open
    graz_in_area = Location(city="Graz", region="Wien", lat=47.07, lon=15.44)
    area = s.score(posting("p2", "Data Engineer", ["SQL", "Python"], locs=[graz_in_area]))
    assert area.scenario == "flat" and area.pending and area.passed
    # remote holds, but a scenario before it in the file may still take it
    remote = s.score(posting("p3", "Data Engineer", ["SQL"], "This role is 100% remote."))
    assert remote.scenario == "remote" and remote.pending
    far = s.score(posting("p4", "Data Engineer", ["SQL"], "This role is 100% remote.",
                          locs=[VIENNA]))  # fmt: skip
    assert far.scenario == "remote" and not far.pending


def test_areas_by_state_and_east_of_a_longitude() -> None:
    s = scorer()
    vienna = Location(city="Wien", region="Wien", lat=48.21, lon=16.37)
    fit = s.score(posting("r1", "Data Engineer", ["SQL", "Python"], locs=[vienna]))
    assert fit.scenario == "flat" and fit.passed
    assert fit.homeoffice_days == 2  # to negotiate: nothing the prefilter looks for
    klagenfurt = Location(city="Klagenfurt", region="Kärnten", lat=46.62, lon=14.31)
    villach = Location(city="Villach", region="Kärnten", lat=46.61, lon=13.85)
    assert s.score(posting("r2", "Data Engineer", [], locs=[klagenfurt])).scenario == "flat"
    assert s.score(posting("r3", "Data Engineer", [], locs=[villach])).scenario is None
    both = s.score(posting("r4", "Data Engineer", [], locs=[villach, GRAZ]))
    assert both.scenario == "near-a"  # the best scenario of any of its locations


def test_without_scenarios_everything_is_reachable() -> None:
    s = Scorer([parse_profile(DATA, "data", "d")], parse_overview(OVERVIEW), [HOME_A], [])
    fit = s.score(posting("n1", "Data Engineer", ["SQL", "Python"], locs=[VIENNA]))
    assert fit.reach and fit.passed and fit.scenario is None


def test_fits_of_older_versions_can_still_be_read() -> None:
    old = {"fit": 40, "profile": "data", "profile_title": "Data", "regions": ["X"],
           "homeoffice": True, "reach": True, "penalty": 0.85,
           "homes": [{"label": "Home A", "km": 3.0, "lat": 47.0, "lon": 15.5}]}  # fmt: skip
    fit = fit_from(old)
    assert fit.fit == 40 and fit.homes[0].minutes is None and fit.scenario is None


def test_pending_postings_are_scored_again_when_the_minutes_arrive(
    vault: Vault, store: JobStore
) -> None:
    index = FitIndex(vault, store, drive_times=True)
    assert index.refresh(10.0) == 3
    assert store.row("devjobs:a1")["reach"] == 0  # waiting for the minutes
    assert index.refresh(10.0) == 2  # the two in Graz stay due, Vienna is settled
    cache = vault.resolve(CACHE_FILE)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text('{"Home A": {"47.070,15.440": {"car": 12.0}}}', encoding="utf-8")
    assert index.refresh(10.0) == 2 and index.refresh(10.0) == 0
    row = store.row("devjobs:a1")
    assert row["reach"] == 1 and row["places"] == '["near-a"]'


def test_postings_sorted_and_filtered_by_fit(vault: Vault, store: JobStore) -> None:
    app = FastAPI()
    app.include_router(build_router(store, "UTC", FitIndex(vault, store)))
    client = TestClient(app)
    store.save_screen("devjobs:a1", 80, "fits", "v1")  # only this one passed the reading
    rows = client.get("/api/jobsearch/postings", params={"sort": "fit"}).json()["items"]
    assert [r["key"] for r in rows][0] == "devjobs:a1"
    assert rows[0]["fit"]["homes"][0]["label"] == "Home A"
    by_qa = client.get("/api/jobsearch/postings", params={"profile": "qa"}).json()["items"]
    assert by_qa[0]["key"] == "devjobs:b2"
    assert rows[0]["fit"]["scenario"] == "near-a" and rows[0]["fit"]["homes"][0]["minutes"] < 20
    near = client.get("/api/jobsearch/postings", params={"scenario": "near-a"}).json()
    assert {r["key"] for r in near["items"]} == {"devjobs:a1", "devjobs:c3"}
    assert client.get("/api/jobsearch/postings", params={"scenario": "flat"}).json()["total"] == 0
    passed = client.get("/api/jobsearch/postings", params={"passed": True}).json()
    assert [r["key"] for r in passed["items"]] == ["devjobs:a1"]
    default = client.get("/api/jobsearch/postings").json()["items"]
    assert all("fit" in r for r in default)  # the page gets its fit also without sorting
    options = client.get("/api/jobsearch/fit/options").json()
    assert [p["slug"] for p in options["profiles"]] == ["data", "qa"]
    assert [h["label"] for h in options["homes"]] == ["Home A", "Home B"]
    first = options["scenarios"][0]
    assert first["key"] == "near-a" and first["reach"] == 2 and first["passed"] == 1
    assert first["area"] == "≤ 20 min by car from Home A" and first["points"] == 10
    assert options["scenarios"][2]["condition"] == "≥ 2 home office days a week"
    detail = client.get("/api/jobsearch/postings/devjobs/a1").json()
    assert detail["fit"]["profile"] == "data"


def test_the_map_lists_the_passing_postings_with_place_and_stage(
    vault: Vault, store: JobStore
) -> None:
    vienna = Location(city="Wien", region="Wien", lat=48.21, lon=16.37)
    store.add([
        posting("m1", "Data Engineer", ["SQL", "Python"], locs=[vienna]),
        posting("m2", "Analytics Engineer", ["SQL", "Python"], "This role is 100% remote.",
                locs=[VIENNA]),
    ])  # fmt: skip
    app = FastAPI()
    app.include_router(build_router(store, "UTC", FitIndex(vault, store)))
    client = TestClient(app)
    for key in ("devjobs:a1", "devjobs:m1", "devjobs:m2"):
        store.save_screen(key, 80, "fits", "v1")
    rows = {r["key"]: r for r in client.get("/api/jobsearch/map").json()["items"]}
    assert set(rows) == {"devjobs:a1", "devjobs:m1", "devjobs:m2"}  # c3 was not read yet
    near = rows["devjobs:a1"]
    assert (near["lat"], near["lon"]) == (47.07, 15.44) and near["scenario"] == "near-a"
    assert near["stage"] == "prefiltered" and near["points"] == 10 and near["minutes"] < 20
    assert (rows["devjobs:m1"]["lat"], rows["devjobs:m1"]["scenario"]) == (48.21, "flat")
    assert rows["devjobs:m2"]["lat"] is None and rows["devjobs:m2"]["scenario"] == "remote"
    # the owner's decision and a started application move a posting on
    decisions = Decisions(vault)  # the history of the former review
    decisions.add({"key": "devjobs:m1", "decision": "yes"})
    decisions.add({"key": "devjobs:c3", "decision": "yes"})
    store.mark("devjobs:a1", application="https://example.org/ticket/1")
    rows = {r["key"]: r for r in client.get("/api/jobsearch/map").json()["items"]}
    assert rows["devjobs:m1"]["stage"] == "yes" and rows["devjobs:a1"]["stage"] == "application"
    assert rows["devjobs:c3"]["stage"] == "yes" and not rows["devjobs:c3"]["passed"]
    below = client.get("/api/jobsearch/map", params={"below": True}).json()["items"]
    assert len(below) == 4 and "devjobs:b2" not in {r["key"] for r in below}  # out of reach


def test_stage_of_takes_the_furthest_step() -> None:
    assert stage_of(None, None, None) == "prefiltered"
    assert stage_of(None, None, "maybe") == "maybe" and stage_of(None, None, "apply") == "apply"
    assert stage_of(None, "yes", "no") == "yes" and stage_of("ticket", "no", "no") == "application"
    assert stage_of(None, "no", "apply") == "no" and stage_of(None, None, "no") == "no"
