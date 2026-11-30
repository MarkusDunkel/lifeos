"""Rule prefilter: how well a posting fits each active profile, and where it is.

Cheap and deterministic, for every posting; the AI job matcher only looks at postings that
pass. Per posting and active profile:

- **skills** – the profile's skills found in the posting (its skill list and title count
  fully, the description 0.7), weighted by share (core 3, secondary 2, edge 1) and capped at
  ``SKILL_CAP`` points, so four core skills make a full match,
- **title** – the best share of words of a typical title of the profile that the posting's
  title contains,
- ``fit = 60 % skills + 40 % title`` (0–100); the posting's fit is that of its best profile.

Where: the distance to each home (``homes:`` in ``Career/CV/personal.yaml``, with a label and
a radius) – a posting within the radius of a home gets that home's label; postings that say
they are fully remote get "remote". Beside the homes there are ``regions:`` – wider areas
(by state name or as a circle) that only count when the posting mentions home office
(``requires_homeoffice``), and then with a ``penalty`` on the ranking. The rule only sees
whether home office is *mentioned* (a fact of the source or the text); how clearly and how
much is the AI's part. A posting is reachable when it is near a home, remote, or in such a
region with home office; it passes the prefilter when it is reachable and its fit reaches
the pass mark (``PASS_FIT``, or the source's own in ``agents/job-matcher.md``). Salary is
deliberately not part of it.

Before scoring, a posting gets the preparation steps its source asks for
(:mod:`lifeos.modules.jobsearch.source`): coordinates for place names and the skill list from
the text. Results are stored with the posting in the pool under a signature of the profiles,
the overview, the homes and regions (and the skill vocabulary where it was used); a change
recalculates – the worker for everything, a request only for the postings it shows.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import yaml

from lifeos.core.vault import Vault
from lifeos.modules.applications.profile import PERSONAL_FILE
from lifeos.modules.career.profiles import (
    CareerFiles,
    Overview,
    Profile,
    skill_key,
)
from lifeos.modules.jobsearch.model import Posting
from lifeos.modules.jobsearch.skills import SkillVocabulary, vocabulary_from
from lifeos.modules.jobsearch.source import job_sources, steps_of

SKILL_CAP = 12.0  # share points for a full skill match (four core skills)
SKILL_PART, TITLE_PART = 0.6, 0.4
DESCRIPTION_WEIGHT = 0.7
PASS_FIT = 35
VERSION = 3  # bump when the scoring changes
SCORE_CHUNK = 200
VOCABULARY_TTL = 600.0  # seconds the skill vocabulary is reused

REMOTE = re.compile(
    r"\b(100\s?%\s?remote|full[ -]?remote|fully remote|remote[- ]first|komplett remote|"
    r"vollständig remote|ausschließlich remote|rein remote|remote only)\b",
    re.I,
)
HOMEOFFICE = re.compile(
    r"home[\s-]?office|hybrid|remote|mobiles? arbeiten|mobile working|telearbeit|"
    r"teleworking|work(?:ing)? from home|von zu ?hause",
    re.I,
)
STOP = {"m/w/d", "w/m/d", "m/f/d", "f/m/d", "mwd", "all", "genders", "und", "and", "the",
        "für", "for", "mit", "with", "später", "-", "–", "/"}  # fmt: skip


@dataclass
class Home:
    label: str
    lat: float
    lon: float
    radius_km: float = 40.0
    comfort_minutes: float = 30.0  # commute without penalty
    max_minutes: float = 75.0  # half the score at this commute; longer is flagged


@dataclass
class Region:
    """A wider area that counts as reachable under a condition (home office)."""

    label: str
    states: list[str] = field(default_factory=list)  # names as postings give them
    lat: float | None = None  # optional circle
    lon: float | None = None
    radius_km: float = 0.0
    requires_homeoffice: bool = True
    penalty: float = 0.85  # factor on the ranking

    def holds(self, state: str, lat: float | None, lon: float | None) -> bool:
        if state and state.strip().casefold() in {s.casefold() for s in self.states}:
            return True
        if self.lat is None or self.lon is None or lat is None or lon is None:
            return False
        return haversine(self.lat, self.lon, lat, lon) <= self.radius_km


@dataclass
class Near:
    label: str
    km: float
    lat: float | None = None  # the posting's location nearest to the home
    lon: float | None = None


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
    homes: list[Near] = field(default_factory=list)  # within the radius, nearest first
    nearest: Near | None = None  # nearest home, also when outside every radius
    remote: bool = False
    passed: bool = False
    regions: list[str] = field(default_factory=list)  # labels of the regions it lies in
    homeoffice: bool = False  # home office is mentioned
    reach: bool = False  # near a home, remote, or in a region under its condition
    penalty: float = 1.0  # factor on the ranking (regions)


# -- reading the inputs ----------------------------------------------------------------------


def load_homes(vault: Vault) -> list[Home]:
    path = vault.resolve(PERSONAL_FILE)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    out = []
    for raw in data.get("homes") or []:
        try:
            out.append(Home(str(raw["label"]), float(raw["lat"]), float(raw["lon"]),
                            float(raw.get("radius_km", 40)),
                            float(raw.get("comfort_minutes", 30)),
                            float(raw.get("max_minutes", 75))))  # fmt: skip
        except (KeyError, TypeError, ValueError):
            continue
    return out


def load_regions(vault: Vault) -> list[Region]:
    path = vault.resolve(PERSONAL_FILE)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    out = []
    for raw in data.get("regions") or []:
        try:
            lat, lon = raw.get("lat"), raw.get("lon")
            out.append(Region(
                str(raw["label"]), [str(s) for s in raw.get("states") or []],
                float(lat) if lat is not None else None,
                float(lon) if lon is not None else None,
                float(raw.get("radius_km", 0)),
                bool(raw.get("requires_homeoffice", True)),
                float(raw.get("penalty", 0.85)),
            ))  # fmt: skip
        except (KeyError, TypeError, ValueError):
            continue
    return out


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


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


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
        regions: list[Region] | None = None,
        pass_fit: int = PASS_FIT,
    ) -> None:
        active = {e.slug for e in overview.entries if e.status == "active"}
        self.profiles = [p for p in profiles if p.slug in active]
        self.homes = homes
        self.regions = regions or []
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

    def _where(self, posting: Posting, fit: Fit, facts: dict[str, Any]) -> None:
        text = " ".join([posting.title, *(loc.city for loc in posting.locations),
                         posting.description[:4000]])  # fmt: skip
        fit.remote = bool(REMOTE.search(text)) or any(
            loc.city.casefold() in ("remote", "homeoffice", "home office")
            for loc in posting.locations
        )
        best: Near | None = None
        near: dict[str, Near] = {}
        for loc in posting.locations:
            if loc.lat is None or loc.lon is None:
                continue
            for home in self.homes:
                km = round(haversine(home.lat, home.lon, loc.lat, loc.lon), 1)
                if best is None or km < best.km:
                    best = Near(home.label, km, loc.lat, loc.lon)
                if km <= home.radius_km and (home.label not in near or km < near[home.label].km):
                    near[home.label] = Near(home.label, km, loc.lat, loc.lon)
        fit.nearest = best
        fit.homes = sorted(near.values(), key=lambda n: n.km)
        fit.homeoffice = (
            bool(facts.get("home_office"))
            or fit.remote
            or bool(HOMEOFFICE.search(f"{posting.title}\n{posting.description}"))
        )
        inside = [
            r
            for r in self.regions
            if any(r.holds(loc.region, loc.lat, loc.lon) for loc in posting.locations)
        ]
        fit.regions = [r.label for r in inside]
        open_regions = [r for r in inside if fit.homeoffice or not r.requires_homeoffice]
        fit.reach = bool(fit.homes) or fit.remote or bool(open_regions)
        if not fit.homes and not fit.remote and open_regions:
            fit.penalty = max(r.penalty for r in open_regions)

    def score(self, posting: Posting, facts: dict[str, Any] | None = None) -> Fit:
        fit = Fit(0, None, None)
        self._where(posting, fit, facts or {})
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
        if not self.homes and not self.regions:  # no places set up: everything is reachable
            fit.reach = True
        fit.passed = fit.fit >= self.pass_fit and fit.reach
        return fit


# -- stored with the postings ---------------------------------------------------------------


def fit_from(data: dict[str, Any]) -> Fit:
    fit = Fit(**{k: v for k, v in data.items() if k not in ("profiles", "homes", "nearest")})
    fit.profiles = [ProfileFit(**p) for p in data.get("profiles", [])]
    fit.homes = [Near(**n) for n in data.get("homes", [])]
    fit.nearest = Near(**data["nearest"]) if data.get("nearest") else None
    return fit


class FitIndex:
    """Prepares and scores postings and keeps the result with them in the pool.

    ``sources``: the job sources (for their preparation steps); ``geocoder`` looks up
    coordinates (the web process passes none: only cached places are used there)."""

    def __init__(self, vault: Vault, store: Any, sources: list[Any] | None = None,
                 geocoder: Any | None = None) -> None:  # fmt: skip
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
        regions = load_regions(self.vault)
        raw = json.dumps({
            "v": VERSION,
            "profiles": [(p.slug, p.title, p.titles, [asdict(s) for s in p.skills])
                         for p in profiles],
            "overview": overview_text,
            "homes": [asdict(h) for h in homes],
            "regions": [asdict(r) for r in regions],
        }, sort_keys=True, ensure_ascii=False)  # fmt: skip
        signature = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        overview = self.files.overview()
        return signature, Scorer(profiles, overview, homes, regions)

    def homes(self) -> list[Home]:
        return load_homes(self.vault)

    def regions(self) -> list[Region]:
        return load_regions(self.vault)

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
        return scorer.score(posting, facts), located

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
