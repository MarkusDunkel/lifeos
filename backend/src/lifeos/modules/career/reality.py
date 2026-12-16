"""The profile loop: what a profile says the role needs against what postings really ask.

Per active profile two worlds are set side by side:

- **my profile** – the skills with the share the owner gave them (core / secondary / edge),
- **reality** – how often and how strongly postings of that profile ask for each skill, on
  three tiers of evidence, the strongest first:

  1. ``yes`` – postings the owner started an application to (and, as history, those he said
     yes to in the former review),
  2. ``ai`` – all postings the AI rated apply or maybe for this profile,
  3. ``market`` – all reachable postings whose prefilter fit to the profile is good; only a
     keyword count of their skill lists, no importance.

  Tiers 1 and 2 use the requirements the AI assessment lists per posting (must / should /
  nice). A finding rests on the strongest tier with at least ``MIN_POSTINGS`` postings; on
  fewer it is only a hint.

Findings per skill: **missing** (often asked for, not in the profile), **underrated** (asked
for more strongly than its share), **overrated** (core or secondary, hardly asked for),
**unused** (edge, never asked for) and **confirmed**. Across the profiles: the weights
against where the owner's yes actually falls, and yes postings no profile fits.

The owner accepts or dismisses each finding; accepted ones are sent as one review round to
the profile designer, which changes the profile (and its history). Nothing here changes a
profile by itself. ``coverage`` – how much of what the postings ask for the profile lists –
is the learning curve of this loop.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import yaml

from lifeos.core.vault import Vault
from lifeos.modules.career.prefilter import terms
from lifeos.modules.career.profiles import (
    PROFILES_DIR,
    SHARE_NAMES,
    CareerFiles,
    Overview,
    Profile,
    skill_key,
)

SKILL_NAMES_FILE = f"{PROFILES_DIR}/Skill-Names.yaml"
MIN_POSTINGS = 5  # below this a finding is only a hint
GOOD_FIT = 50  # prefilter fit from which a posting counts for the market tier
WEIGHT = {"must": 1.0, "should": 0.6, "nice": 0.25}
MISSING_DEMAND, MISSING_COUNT = 0.25, 2
CORE_DEMAND, SECONDARY_DEMAND = 0.5, 0.3
LOW_DEMAND = 0.1
UNUSED_MIN = 8  # postings without a single mention before an edge skill counts as unused
OUTSIDE_FIT = 50  # a yes posting whose best profile rating is below this fits no profile
EVIDENCE = 6  # postings named per skill
TIERS = ("yes", "ai", "market")
STATUSES = ("open", "accepted", "sent", "dismissed")


@dataclass
class Tier:
    postings: int = 0
    demand: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    count: Counter[str] = field(default_factory=Counter)
    must: Counter[str] = field(default_factory=Counter)
    keys: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    def add(self, key: str, skills: dict[str, str]) -> None:
        """One posting: canonical skill → importance (its strongest mention)."""
        self.postings += 1
        for skill, importance in skills.items():
            self.demand[skill] += WEIGHT.get(importance, 0.6)
            self.count[skill] += 1
            self.must[skill] += importance == "must"
            if len(self.keys[skill]) < EVIDENCE:
                self.keys[skill].append(key)

    def share(self, skill: str) -> float:
        return self.demand.get(skill, 0.0) / self.postings if self.postings else 0.0


class Names:
    """One name per skill: the spellings of the profiles (``Databricks / Spark`` is found
    as either), the synonyms of the overview and the owner's own list
    (``Skill-Names.yaml``: ``Name: [other spelling, …]``)."""

    def __init__(self, profiles: list[Profile], overview: Overview, extra: dict[str, list[str]]):
        self.alias: dict[str, str] = {}
        self.shown: dict[str, str] = {}
        synonyms: dict[str, list[str]] = {}
        for lvl in overview.levels:
            synonyms[skill_key(lvl.name)] = lvl.aliases
        for name, others in extra.items():
            self._add(name, [str(o) for o in others or []])
        for lvl in overview.levels:
            self._add(lvl.name, lvl.aliases)
        for p in profiles:
            for s in p.skills:
                self._add(s.name, terms(s.name, synonyms.get(skill_key(s.name), [])))

    def _add(self, name: str, others: list[str]) -> None:
        key = self.alias.get(skill_key(name), skill_key(name))
        self.shown.setdefault(key, name.strip())
        for spelling in [name, *others]:
            self.alias.setdefault(skill_key(spelling), key)

    def key(self, name: str) -> str:
        k = skill_key(name)
        key = self.alias.get(k, k)
        self.shown.setdefault(key, name.strip())
        return key

    def name(self, key: str) -> str:
        return self.shown.get(key, key)


def load_skill_names(vault: Vault) -> dict[str, list[str]]:
    path = vault.resolve(SKILL_NAMES_FILE)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {str(k): list(v or []) for k, v in data.items()} if isinstance(data, dict) else {}


def _requirements(record: dict[str, Any], names: Names) -> dict[str, str]:
    out: dict[str, str] = {}
    for req in (record.get("assessment") or {}).get("requirements") or []:
        skill = str(req.get("skill", "")).strip()
        if not skill:
            continue
        key, importance = names.key(skill), str(req.get("importance", "should"))
        if WEIGHT.get(importance, 0) > WEIGHT.get(out.get(key, ""), 0):
            out[key] = importance
    return out


def _verdict(share: int, basis: Tier, market: Tier, skill: str,
             hint: bool = False) -> tuple[str, str | None]:  # fmt: skip
    """The finding for a skill on the basis tier: (verdict, proposed share). On too few
    postings (``hint``) only what postings *do* ask for is reported: that a skill is rarely
    asked for cannot be read from a handful."""
    demand, count = basis.share(skill), basis.count.get(skill, 0)
    if share == 0:
        if count >= MISSING_COUNT and demand >= MISSING_DEMAND:
            return "missing", "core" if demand >= CORE_DEMAND else "secondary"
        return "none", None
    if share < 3 and demand >= CORE_DEMAND:
        return "underrated", "core"
    if share == 1 and demand >= SECONDARY_DEMAND:
        return "underrated", "secondary"
    if hint:
        return ("confirmed" if count else "quiet"), None
    quiet_market = market.postings == 0 or market.count.get(skill, 0) / market.postings <= 0.03
    if share >= 2 and demand <= LOW_DEMAND and quiet_market:
        return "overrated", SHARE_NAMES[share - 1]
    if share == 1 and count == 0 and basis.postings >= UNUSED_MIN and quiet_market:
        return "unused", None
    return ("confirmed" if count else "quiet"), None


def analyse(
    vault: Vault,
    assessments: dict[str, dict[str, Any]],
    decisions: dict[str, dict[str, Any]],
    market_rows: list[Any],
    findings: dict[str, dict[str, Any]],
    titles: dict[str, str] | None = None,
) -> dict[str, Any]:
    """``assessments``: key → record; ``decisions``: the owner's latest per key;
    ``market_rows``: reachable good-fit postings (``source``, ``id``, ``fit_profile``,
    ``skills``); ``findings``: what the owner did with earlier findings."""
    files = CareerFiles(vault)
    overview = files.overview()
    weights = {e.slug: e.weight for e in overview.entries if e.status == "active"}
    profiles = [p for p in files.profiles() if p.slug in weights]
    names = Names(profiles, overview, load_skill_names(vault))
    titles = titles or {}
    yes = {k for k, d in decisions.items() if d.get("decision") == "yes"}

    tiers: dict[str, dict[str, Tier]] = {p.slug: {t: Tier() for t in TIERS} for p in profiles}
    yes_by_profile: Counter[str] = Counter()
    ai_by_profile: Counter[str] = Counter()
    outside: list[dict[str, Any]] = []
    waiting = 0  # yes postings whose requirements are not read yet
    for key, record in assessments.items():
        a = record.get("assessment") or {}
        slug = a.get("best_profile")
        positive = a.get("recommendation") in ("apply", "maybe")
        if key in yes:
            best = max((r.get("fit", 0) for r in a.get("profiles") or []), default=a.get("fit", 0))
            if slug not in tiers or best < OUTSIDE_FIT:
                outside.append({"key": key, "title": titles.get(key, decisions[key].get("title")),
                                "profile": slug, "fit": best})  # fmt: skip
                continue
        if slug not in tiers or not (positive or key in yes):
            continue
        skills = _requirements(record, names)
        if key in yes:
            yes_by_profile[slug] += 1
        if positive:
            ai_by_profile[slug] += 1
        if "requirements" not in a:
            waiting += key in yes or positive
            continue
        if key in yes:
            tiers[slug]["yes"].add(key, skills)
        if positive:
            tiers[slug]["ai"].add(key, skills)
    for row in market_rows:
        slug = row["fit_profile"]
        if slug in tiers:
            found = {names.key(s): "should" for s in json.loads(row["skills"] or "[]") if s}
            tiers[slug]["market"].add(f"{row['source']}:{row['id']}", found)

    out_profiles = []
    for p in profiles:
        t = tiers[p.slug]
        basis_name = next((n for n in ("yes", "ai") if t[n].postings >= MIN_POSTINGS), None)
        hint = basis_name is None
        if hint:
            basis_name = "yes" if t["yes"].postings > t["ai"].postings else "ai"
        basis = t[basis_name]
        mine = {names.key(s.name): s for s in p.skills}
        keys = list(mine) + [k for k in basis.count if k not in mine]
        skills = []
        covered = total = 0.0
        for key in keys:
            share = mine[key].share if key in mine else 0
            verdict, proposed = (("none", None) if basis.postings == 0
                                 else _verdict(share, basis, t["market"], key, hint))  # fmt: skip
            demand = basis.demand.get(key, 0.0)
            total += demand
            covered += demand if share else 0.0
            if share == 0 and verdict == "none" and basis.count.get(key, 0) < 2:
                continue  # a single mention of something outside the profile is noise
            fid = f"profile:{p.slug}:{key}:{verdict}"
            stored = findings.get(fid, {})
            skills.append({
                "key": key,
                "name": mine[key].name if key in mine else names.name(key),
                "share": SHARE_NAMES.get(share),
                "tiers": {n: {"count": t[n].count.get(key, 0), "must": t[n].must.get(key, 0),
                              "demand": round(t[n].share(key), 3)} for n in TIERS},
                "verdict": verdict,
                "proposed": proposed,
                "finding": fid if verdict in ("missing", "underrated", "overrated",
                                              "unused") else None,
                "status": stored.get("status", "open"),
                "postings": basis.keys.get(key, []),
            })  # fmt: skip
        order = {"missing": 0, "underrated": 1, "overrated": 2, "unused": 3}
        skills.sort(
            key=lambda s: (
                order.get(s["verdict"], 9),
                -s["tiers"][basis_name]["demand"],
                s["name"].casefold(),
            )
        )
        out_profiles.append({
            "slug": p.slug,
            "title": p.title,
            "path": f"{PROFILES_DIR}/{p.slug}",
            "evidence": {n: t[n].postings for n in TIERS},
            "basis": basis_name,
            "hint": hint,
            "coverage": round(covered / total, 3) if total else None,
            "skills": skills,
            "open": sum(1 for s in skills if s["finding"] and s["status"] == "open"),
            "accepted": sum(1 for s in skills if s["finding"] and s["status"] == "accepted"),
        })  # fmt: skip

    total_weight = sum(weights.values()) or 1
    total_yes = sum(yes_by_profile.values())
    total_ai = sum(ai_by_profile.values())
    return {
        "minPostings": MIN_POSTINGS,
        "profiles": out_profiles,
        "weights": [
            {
                "slug": p.slug,
                "title": p.title,
                "weight": round(weights[p.slug] / total_weight, 3),
                "yes": yes_by_profile[p.slug],
                "yesShare": round(yes_by_profile[p.slug] / total_yes, 3) if total_yes else None,
                "ai": ai_by_profile[p.slug],
                "aiShare": round(ai_by_profile[p.slug] / total_ai, 3) if total_ai else None,
            }
            for p in profiles
        ],  # fmt: skip
        "outside": outside,
        "waiting": waiting,
    }


def comment(skill: dict[str, Any], basis: str, postings: int) -> str:
    """An accepted finding as a comment for the profile designer."""
    where = {"yes": "postings I applied to", "ai": "postings the AI rated apply or maybe"}[basis]
    tier = skill["tiers"][basis]
    seen = (f"asked for in {tier['count']} of {postings} {where} "
            f"({tier['must']} as a must)")  # fmt: skip
    name = skill["name"]
    if skill["verdict"] == "missing":
        return (f"Add the skill „{name}“ as {skill['proposed']}: {seen}, and the profile "
                "does not list it.")  # fmt: skip
    if skill["verdict"] == "underrated":
        return f"Raise „{name}“ from {skill['share']} to {skill['proposed']}: {seen}."
    if skill["verdict"] == "overrated":
        return (f"Lower „{name}“ from {skill['share']} to {skill['proposed']}: only {seen}, "
                "and it is rare in the wider postings too.")  # fmt: skip
    return f"Remove the edge skill „{name}“: {seen}."


def skill_line(text: str, name: str) -> int:
    """The line of a skill's row in the profile document (1-based), else its skill table,
    else the first line."""
    lines = text.replace("\r\n", "\n").split("\n")
    fallback = 1
    for number, line in enumerate(lines, 1):
        if line.strip().startswith("|"):
            first = line.strip().strip("|").split("|")[0].strip().strip("`* ")
            if skill_key(first) == skill_key(name):
                return number
            if skill_key(first) == "skill":
                fallback = number
    return fallback
