"""Rule prefilter: how well a posting fits each active profile, and where it is.

Cheap and deterministic, for every posting; the AI job matcher only looks at postings that
pass. Per posting and active profile:

- **skills** – the profile's skills found in the posting (its skill list and title count
  fully, the description 0.7), weighted by share (core 3, secondary 2, edge 1) and capped at
  ``SKILL_CAP`` points, so four core skills make a full match,
- **title** – the best share of words of a typical title of the profile that the posting's
  title contains,
- ``fit = 60 % skills + 40 % title`` (0–100); the posting's fit is that of its best profile.

Where: the living scenario the posting falls into (:mod:`lifeos.modules.career.scenarios`,
``scenarios:`` in the personal data, ``Master/personal.yaml``) – within so many minutes by car of
a home, in
an area, or fully remote. A posting gets the first scenario of the file it lies in. A posting
is reachable when a scenario holds; it passes the prefilter when it is reachable and its fit
reaches the pass mark (``PASS_FIT``). How many postings of a scenario go on is decided later,
by the scenario's share (:mod:`lifeos.modules.career.selection`); the fit is never weighed
against the place. Home office is not looked
at here (the owner negotiates it; the AI only reacts to a posting that rules it out), and
salary is deliberately not part of it either.

Driving minutes come from the commute cache. While the minutes of a location are not fetched
yet the posting is ``pending``: it is scored with what is known and scored again later.
Without a routing service (``drive_times=False``) the minutes are estimated from the
distance.

Before scoring, a posting gets the preparation steps its source asks for
(:mod:`lifeos.modules.jobsearch.source`): coordinates for place names and the skill list from
the text. Results are stored with the posting in the pool under a signature of the profiles,
the overview, the homes and scenarios (and the skill vocabulary where it was used); a change
recalculates – the worker for everything, a request only for the postings it shows.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from lifeos.core.vault import Vault
from lifeos.modules.career.profiles import (
    CareerFiles,
    Overview,
    Profile,
    skill_key,
)
from lifeos.modules.career.scenarios import (
    MINUTES_PER_KM,
    Home,
    Scenario,
    bounds,
    haversine,
    load_homes,
    load_scenarios,
    minutes_in,
    read_cache,
)
from lifeos.modules.jobsearch.model import Posting
from lifeos.modules.jobsearch.skills import SkillVocabulary, vocabulary_from
from lifeos.modules.jobsearch.source import job_sources, steps_of

SKILL_CAP = 12.0  # share points for a full skill match (four core skills)
SKILL_PART, TITLE_PART = 0.6, 0.4
DESCRIPTION_WEIGHT = 0.7
PASS_FIT = 35
VERSION = 5  # bump when the scoring changes
SCORE_CHUNK = 200
VOCABULARY_TTL = 600.0  # seconds the skill vocabulary is reused

REMOTE = re.compile(
    r"\b(100\s?%\s?remote|full[ -]?remote|fully remote|remote[- ]first|komplett remote|"
    r"vollständig remote|ausschließlich remote|rein remote|remote only)\b",
    re.I,
)
STOP = {"m/w/d", "w/m/d", "m/f/d", "f/m/d", "mwd", "all", "genders", "und", "and", "the",
        "für", "for", "mit", "with", "später", "-", "–", "/"}  # fmt: skip


@dataclass
class Near:
    """A home a scenario could reach the posting from (within the distance bound)."""

    label: str
    km: float
    lat: float | None = None  # the posting's location quickest from the home
    lon: float | None = None
    minutes: float | None = None  # by car, one way; None = not fetched yet
    estimated: bool = False  # from the distance, not from a routing service


@dataclass
class ProfileFit:
    slug: str
    title: str
    fit: int
    skills: int  # 0–100
    title_match: int  # 0–100
    matched: list[str] = field(default_factory=list)


@dataclass
class Fit:
    fit: int  # of the best profile
    profile: str | None
    profile_title: str | None
    profiles: list[ProfileFit] = field(default_factory=list)
    homes: list[Near] = field(default_factory=list)  # within the bound, quickest first
    nearest: Near | None = None  # nearest home, also when outside every bound
    remote: bool = False
    passed: bool = False
    scenario: str | None = None  # key of the scenario that counts
    scenario_label: str = ""
    homeoffice_days: int = 0  # what that scenario wants negotiated
    minutes: float | None = None  # by car from the home of that scenario
    at: list[float] | None = None  # [lat, lon] of the location the scenario holds for
    reach: bool = False  # a scenario holds
    penalty: float = 1.0  # no longer used (was the rank of the scenario); kept for stored fits
    pending: bool = False  # driving minutes that could change the scenario are missing


def terms(name: str, aliases: list[str]) -> list[str]:
    """Spellings to look for: 'Databricks / Spark' → Databricks, Spark; 'ERP-Integration
    (SAP/Odoo)' → ERP-Integration, SAP, Odoo; plus the overview's aliases."""
    out: list[str] = []
    inner = re.findall(r"\(([^)]*)\)", name)
    outer = re.sub(r"\([^)]*\)", " ", name)
    for part in re.split(r"\s/\s|,", outer):
        out.append(part.strip())
    for group in inner:
        out += [p.strip() for p in re.split(r"[/,]", group)]
    out += aliases
    seen, clean = set(), []
    for t in out:
        t = t.strip("`* ")
        if len(t) >= 2 and t.casefold() not in seen:
            seen.add(t.casefold())
            clean.append(t)
    return clean


def _pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w])" + re.escape(term) + r"(?![\w])", re.I)


def _words(text: str) -> list[str]:
    text = re.sub(r"\(.*?\)", " ", text.casefold())
    return [w for w in re.split(r"[\s,;:|()]+", text) if w and w not in STOP]


# -- scoring --------------------------------------------------------------------------------


class Scorer:
    def __init__(
        self,
        profiles: list[Profile],
        overview: Overview,
        homes: list[Home],
        scenarios: list[Scenario] | None = None,
        pass_fit: int = PASS_FIT,
        cache: dict[str, Any] | None = None,
        drive_times: bool = False,
    ) -> None:
        active = {e.slug for e in overview.entries if e.status == "active"}
        self.profiles = [p for p in profiles if p.slug in active]
        self.scenarios = scenarios or []
        self.bounds = bounds(self.scenarios)
        self.homes = [h for h in homes if h.label in self.bounds]
        self.cache = cache or {}
        self.drive_times = drive_times
        self.pass_fit = pass_fit
        aliases: dict[str, list[str]] = {}
        for lvl in overview.levels:
            aliases[skill_key(lvl.name)] = lvl.aliases
        canonical = overview.aliases()
        self.patterns: dict[str, list[re.Pattern[str]]] = {}
        self.terms: list[str] = []  # every spelling looked for, e.g. to extract skills
        for p in self.profiles:
            for need in p.skills:
                key = canonical.get(skill_key(need.name), skill_key(need.name))
                if need.name not in self.patterns:
                    found = terms(need.name, aliases.get(key, []))
                    self.patterns[need.name] = [_pattern(t) for t in found]
                    self.terms += found

    def _near(self, posting: Posting, fit: Fit) -> dict[str, Near]:
        """Per home within its bound the posting's location quickest from it."""
        best: Near | None = None
        near: dict[str, Near] = {}
        for loc in posting.locations:
            if loc.lat is None or loc.lon is None:
                continue
            for home in self.homes:
                km = round(haversine(home.lat, home.lon, loc.lat, loc.lon), 1)
                if best is None or km < best.km:
                    best = Near(home.label, km, loc.lat, loc.lon)
                if km > self.bounds[home.label]:
                    continue
                minutes = minutes_in(self.cache, home.label, loc.lat, loc.lon)
                estimated = minutes is None and not self.drive_times
                if estimated:
                    minutes = round(km * MINUTES_PER_KM, 1)
                found = Near(home.label, km, loc.lat, loc.lon, minutes, estimated)
                old = near.get(home.label)
                if old is None or _sooner(found, old):
                    near[home.label] = found
        fit.nearest = best
        return near

    def _where(self, posting: Posting, fit: Fit) -> None:
        text = " ".join([posting.title, *(loc.city for loc in posting.locations),
                         posting.description[:4000]])  # fmt: skip
        fit.remote = bool(REMOTE.search(text)) or any(
            loc.city.casefold() in ("remote", "homeoffice", "home office")
            for loc in posting.locations
        )
        near = self._near(posting, fit)
        fit.homes = sorted(near.values(),
                           key=lambda n: (n.minutes is None, n.minutes or 0.0, n.km))  # fmt: skip
        chosen: Scenario | None = None
        waiting = False  # a scenario before the chosen one still lacks driving minutes
        for s in self.scenarios:  # the order of the file is the priority
            if s.remote:
                holds = fit.remote
            elif s.home:
                found = near.get(s.home)
                if found is not None and found.minutes is None:
                    waiting = True
                holds = bool(found and found.minutes is not None
                             and found.minutes <= s.max_minutes)  # fmt: skip
            else:
                holds = any(s.holds(loc.region, loc.lon) for loc in posting.locations)
            if holds:
                chosen = s
                break
        fit.pending = waiting
        if chosen is not None:
            fit.scenario, fit.scenario_label = chosen.key, chosen.label
            fit.homeoffice_days = chosen.homeoffice_days
            fit.reach, fit.penalty = True, 1.0
            if chosen.home and chosen.home in near:
                found = near[chosen.home]
                fit.minutes = found.minutes
                if found.lat is not None and found.lon is not None:
                    fit.at = [found.lat, found.lon]
            elif not chosen.remote:
                fit.at = next(
                    ([loc.lat, loc.lon] for loc in posting.locations
                     if loc.lat is not None and loc.lon is not None
                     and chosen.holds(loc.region, loc.lon)),
                    None,
                )  # fmt: skip

    def score(self, posting: Posting, facts: dict[str, Any] | None = None) -> Fit:
        fit = Fit(0, None, None)
        self._where(posting, fit)
        listed = " · ".join(posting.skills)
        title = posting.title
        description = posting.description
        title_words = set(_words(title))
        for p in self.profiles:
            points, total, matched = 0.0, 0.0, []
            for need in p.skills:
                total += need.share
                pats = self.patterns.get(need.name, [])
                if any(x.search(listed) or x.search(title) for x in pats):
                    points += need.share
                    matched.append(need.name)
                elif any(x.search(description) for x in pats):
                    points += need.share * DESCRIPTION_WEIGHT
                    matched.append(need.name)
            skills = min(points / min(SKILL_CAP, total or 1), 1.0) if total else 0.0
            best_title = 0.0
            for t in [p.title, *p.titles]:
                for variant in re.split(r"\s/\s", t):
                    words = _words(variant)
                    if words:
                        share = sum(w in title_words for w in words) / len(words)
                        best_title = max(best_title, share)
            value = round(100 * (SKILL_PART * skills + TITLE_PART * best_title))
            fit.profiles.append(ProfileFit(p.slug, p.title, value, round(100 * skills),
                                           round(100 * best_title), matched))  # fmt: skip
        fit.profiles.sort(key=lambda f: -f.fit)
        if fit.profiles:
            top = fit.profiles[0]
            fit.fit, fit.profile, fit.profile_title = top.fit, top.slug, top.title
        if not self.scenarios:  # no scenarios set up: everything is reachable
            fit.reach = True
        fit.passed = fit.fit >= self.pass_fit and fit.reach
        return fit


# -- stored with the postings ---------------------------------------------------------------


def _sooner(a: Near, b: Near) -> bool:
    """Whether location ``a`` is the better one for a home: fewer minutes, else nearer."""
    if a.minutes is not None and b.minutes is not None:
        return a.minutes < b.minutes
    if (a.minutes is None) != (b.minutes is None):
        return a.minutes is not None
    return a.km < b.km


_FIT_FIELDS = {f.name for f in fields(Fit)} - {"profiles", "homes", "nearest"}
_NEAR_FIELDS = {f.name for f in fields(Near)}


def _near_from(data: dict[str, Any]) -> Near:
    return Near(**{k: v for k, v in data.items() if k in _NEAR_FIELDS})


def fit_from(data: dict[str, Any]) -> Fit:
    """A stored fit; fields of older versions are dropped."""
    fit = Fit(**{k: v for k, v in data.items() if k in _FIT_FIELDS})
    fit.profiles = [ProfileFit(**p) for p in data.get("profiles", [])]
    fit.homes = [_near_from(n) for n in data.get("homes", [])]
    fit.nearest = _near_from(data["nearest"]) if data.get("nearest") else None
    return fit


class FitIndex:
    """Prepares and scores postings and keeps the result with them in the pool.

    ``sources``: the job sources (for their preparation steps); ``geocoder`` looks up
    coordinates (the web process passes none: only cached places are used there);
    ``drive_times``: a routing service fills the commute cache, so missing minutes are
    waited for instead of estimated."""

    def __init__(self, vault: Vault, store: Any, sources: list[Any] | None = None,
                 geocoder: Any | None = None, drive_times: bool = False) -> None:  # fmt: skip
        self.drive_times = drive_times
        self.vault = vault
        self.store = store
        self.files = CareerFiles(vault)
        self.steps = {s.name: steps_of(s) for s in (sources or job_sources())}
        self.geocoder = geocoder
        self._lock = threading.Lock()
        self._vocabulary: tuple[str, float, SkillVocabulary] | None = None

    def _inputs(self) -> tuple[str, Scorer]:
        profiles = self.files.profiles()
        overview_text = self.files.overview_text()
        homes = load_homes(self.vault)
        scenarios = load_scenarios(self.vault)
        raw = json.dumps({
            "v": VERSION,
            "profiles": [(p.slug, p.title, p.titles, [asdict(s) for s in p.skills])
                         for p in profiles],
            "overview": overview_text,
            "homes": [asdict(h) for h in homes],
            "scenarios": [asdict(s) for s in scenarios],
            "drive_times": self.drive_times,
        }, sort_keys=True, ensure_ascii=False)  # fmt: skip
        signature = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        overview = self.files.overview()
        cache = read_cache(self.vault)
        return signature, Scorer(profiles, overview, homes, scenarios, cache=cache,
                                 drive_times=self.drive_times)  # fmt: skip

    def homes(self) -> list[Home]:
        return load_homes(self.vault)

    def scenarios(self) -> list[Scenario]:
        return load_scenarios(self.vault)

    def scorer(self) -> tuple[str, Scorer]:
        """The signature of the current inputs and a scorer for them."""
        return self._inputs()

    def profiles(self) -> list[dict[str, str]]:
        _, scorer = self._inputs()
        return [{"slug": p.slug, "title": p.title} for p in scorer.profiles]

    # -- preparation ------------------------------------------------------------------------

    def vocabulary(self, signature: str, scorer: Scorer) -> SkillVocabulary:
        """The skills the pool knows: those of sources that publish skill lists plus the
        terms of the profiles (reused for a while; building it reads many postings)."""
        cached = self._vocabulary
        if cached and cached[0] == signature and time.monotonic() - cached[1] < VOCABULARY_TTL:
            return cached[2]
        extracting = [name for name, steps in self.steps.items() if "skills_from_text" in steps]
        where = " AND ".join(["skills IS NOT NULL"] + ["source != ?"] * len(extracting))
        index = {i: {"skills": json.loads(r["skills"] or "[]")}
                 for i, r in enumerate(self.store.rows("skills", where, extracting))}  # fmt: skip
        vocabulary = vocabulary_from(index, scorer.terms)
        self._vocabulary = (signature, time.monotonic(), vocabulary)
        return vocabulary

    def signature_of(self, source: str, signature: str, scorer: Scorer) -> str:
        """The signature a posting of ``source`` is scored under."""
        if "skills_from_text" in self.steps.get(source, ()):
            return f"{signature}.{self.vocabulary(signature, scorer).signature}"
        return signature

    def judge(self, posting: Posting, facts: dict[str, Any], signature: str,
              scorer: Scorer) -> tuple[Fit, bool]:  # fmt: skip
        """Prepare ``posting`` (in place) as its source asks and score it. The flag is False
        while places could not be located yet (it is then scored again later)."""
        steps = self.steps.get(posting.source, ())
        located = True
        if "geocode" in steps and self.geocoder is not None:
            located = self.geocoder.locate(posting)
        if "skills_from_text" in steps:
            found = self.vocabulary(signature, scorer).extract(
                f"{posting.title}\n{posting.description}"
            )
            posting.skills = list(dict.fromkeys([*posting.skills, *found]))
        fit = scorer.score(posting, facts)
        return fit, located and not fit.pending

    # -- scoring ----------------------------------------------------------------------------

    def all(self, keys: list[str]) -> dict[str, Fit]:
        """The fit of ``keys``, calculating what is missing or outdated. Meant for the
        postings a request shows; bulk views read the pool's columns."""
        with self._lock:
            signature, scorer = self._inputs()
            stored = self.store.fits(keys)
            out: dict[str, Fit] = {}
            fresh: dict[str, list[tuple[Posting, dict[str, Any]]]] = {}
            for key in keys:
                source = key.partition(":")[0]
                wanted = self.signature_of(source, signature, scorer)
                if key in stored and stored[key][1] == wanted:
                    out[key] = fit_from(stored[key][0])
                    continue
                posting = self.store.posting(key)
                if posting is None:
                    continue
                fit, located = self.judge(posting, self.store.facts(key), signature, scorer)
                out[key] = fit
                fresh.setdefault(wanted if located else "", []).append((posting, asdict(fit)))
            for wanted, rows in fresh.items():
                self.store.save_fits(rows, wanted)
            return out

    def refresh(self, budget: float, clock: Any = time.monotonic) -> int:
        """Score every online posting whose inputs changed, source by source, for at most
        ``budget`` seconds; returns how many. Postings whose places could not be located
        yet stay due."""
        signature, scorer = self._inputs()
        deadline = clock() + budget
        done = 0
        for source in self.store.sources():
            wanted = self.signature_of(source, signature, scorer)
            after = ""
            while clock() < deadline:
                chunk = self.store.to_score(source, wanted, SCORE_CHUNK, after)
                if not chunk:
                    break
                after = chunk[-1][0].id
                complete, partial = [], []
                for posting, facts in chunk:
                    fit, located = self.judge(posting, facts, signature, scorer)
                    (complete if located else partial).append((posting, asdict(fit)))
                self.store.save_fits(complete, wanted)
                self.store.save_fits(partial, "")
                done += len(chunk)
        return done

    def warm(self, budget: float = 120.0) -> None:
        """Score what is due in a background thread (e.g. after an import)."""

        def work() -> None:
            try:
                self.refresh(budget)
            except Exception:  # the worker's next round catches up
                logging.getLogger("lifeos.career").exception("scoring the postings failed")

        threading.Thread(target=work, name="fit-warm", daemon=True).start()
