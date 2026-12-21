"""Living scenarios: where a job may be, and what life looks like if the owner takes it.

A posting is not simply "near" or "far". Depending on where it is, another way of living
applies – commuting daily from one home, staying at a second home during the week, taking a
flat near the job, working remotely – and the owner likes these differently. Each scenario
(``scenarios:`` in ``Career/Applications/Master/personal.yaml``) says

- **where** it holds – one of
  ``home`` + ``max_minutes``: within that many minutes by car (one way) from a home
  (``homes:`` in the same file, a label with coordinates),
  ``states`` (names as postings give them) and/or ``east_of`` (state → longitude: only the
  part of the state east of it),
  ``remote: true``: postings that say they are fully remote,
- ``share`` – the percent of the places of every stage (prescreen, assessment, suggestions)
  that go to postings of this scenario (:mod:`lifeos.modules.career.selection`),
- ``apply_order`` – the turn of the scenario when applications are picked automatically (1 first;
  scenarios with the same number compete by fit; without one the scenario comes last, see
  :mod:`lifeos.modules.career.dailypicks`),
- ``homeoffice_days`` – the home office the owner wants to negotiate in the interview. It is
  **not** a condition for the recommendation: only a posting that rules home office out
  fails a scenario that needs it (the AI's part, see ``matcher.py``),
- ``how`` – a few words on how the owner would live it, shown in the app and to the AI,
- ``where`` – optional: the area in the owner's words (else it is put together from the
  fields above).

A posting gets the first scenario of the file it lies in (the order of the file is the
priority, so put the scenario that should win an overlap first). Driving
minutes come from the commute cache (``commute.py`` fills it with OpenRouteService); a
location is only looked up for a home when it lies within a generous distance as the crow
flies (``KM_PER_MINUTE``), so far-away postings cost no request.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, cast

import yaml

from lifeos.core.vault import STATE, Vault
from lifeos.modules.applications.profile import PERSONAL_FILE

CACHE_FILE = f"{STATE}/jobsearch/commute.json"  # {home label: {"lat,lon": {"car": min}}}
KM_PER_MINUTE = 1.4  # no car covers more distance as the crow flies: the bound for a lookup
MINUTES_PER_KM = 1.3  # the estimate where no driving times are available
NO_ROUTE = 9999.0  # minutes of a location no road leads to


@dataclass
class Home:
    label: str
    lat: float
    lon: float


@dataclass
class Scenario:
    key: str
    label: str
    share: float = 0.0  # percent of the places of every stage
    apply_order: int = 0  # turn in the automatic picks, 1 first; 0 = after all others
    home: str = ""  # label of a home: reachable by car within max_minutes
    max_minutes: float = 0.0
    states: list[str] = field(default_factory=list)
    east_of: dict[str, float] = field(default_factory=dict)  # state → longitude
    remote: bool = False
    homeoffice_days: int = 0  # to negotiate; 0 = none needed
    how: str = ""
    where: str = ""  # the area in the owner's words, instead of the generated text
    address: str = ""  # key of the sender address applications of this scenario carry
    address_in: dict[str, str] = field(default_factory=dict)  # state of the job → address key

    @property
    def kind(self) -> str:
        return "remote" if self.remote else "drive" if self.home else "area"

    def holds(self, state: str, lon: float | None) -> bool:
        """Whether a location in ``state`` lies in the area of this scenario."""
        name = (state or "").strip().casefold()
        if not name:
            return False
        if name in {s.casefold() for s in self.states}:
            return True
        for other, limit in self.east_of.items():
            if name == other.casefold() and lon is not None and lon >= limit:
                return True
        return False

    def area(self) -> str:
        """Where it holds, in a few words."""
        if self.where:
            return self.where
        if self.remote:
            return "anywhere, fully remote"
        if self.home:
            return f"≤ {self.max_minutes:g} min by car from {self.home}"
        parts = list(self.states)
        parts += [f"{state} east of {lon:g}°" for state, lon in self.east_of.items()]
        return ", ".join(parts)

    def condition(self) -> str:
        """What to negotiate, in a few words ('' = nothing)."""
        if not self.homeoffice_days:
            return ""
        days = "day" if self.homeoffice_days == 1 else "days"
        return f"≥ {self.homeoffice_days} home office {days} a week"

    def public(self) -> dict[str, Any]:
        return {
            "key": self.key, "label": self.label, "kind": self.kind, "share": self.share,
            "area": self.area(), "condition": self.condition(),
            "homeofficeDays": self.homeoffice_days, "how": self.how,
        }  # fmt: skip


def _personal(vault: Vault) -> dict[str, Any]:
    try:
        data = yaml.safe_load(vault.resolve(PERSONAL_FILE).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def load_homes(vault: Vault) -> list[Home]:
    out = []
    for raw in _personal(vault).get("homes") or []:
        try:
            out.append(Home(str(raw["label"]), float(raw["lat"]), float(raw["lon"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def load_scenarios(vault: Vault) -> list[Scenario]:
    """The scenarios in the order of the file; broken entries and scenarios of a home that
    does not exist are skipped."""
    data = _personal(vault)
    homes = {str(h.get("label")) for h in data.get("homes") or [] if isinstance(h, dict)}
    out: list[Scenario] = []
    for raw in data.get("scenarios") or []:
        try:
            s = Scenario(
                key=str(raw["key"]),
                label=str(raw.get("label") or raw["key"]),
                share=_share(cast("dict[str, Any]", raw)),
                apply_order=_apply_order(cast("dict[str, Any]", raw)),
                home=str(raw.get("home") or ""),
                max_minutes=float(raw.get("max_minutes") or 0),
                states=[str(x) for x in raw.get("states") or []],
                east_of={str(k): float(v) for k, v in (raw.get("east_of") or {}).items()},
                remote=bool(raw.get("remote", False)),
                homeoffice_days=int(raw.get("homeoffice_days") or 0),
                how=str(raw.get("how") or ""),
                where=str(raw.get("where") or ""),
                address=str(raw.get("address") or ""),
                address_in={str(k): str(v) for k, v in (raw.get("address_in") or {}).items()},
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if s.home and (s.home not in homes or s.max_minutes <= 0):
            continue
        if not (s.remote or s.home or s.states or s.east_of):
            continue
        if any(s.key == o.key for o in out):
            continue
        out.append(s)
    return out


def _share(raw: dict[str, Any]) -> float:
    return max(float(raw.get("share") or 0.0), 0.0)


def _apply_order(raw: dict[str, Any]) -> int:
    return max(int(raw.get("apply_order") or 0), 0)


def shares(scenarios: list[Scenario]) -> dict[str, float]:
    """The share of every scenario in the order of the file; equal shares when none is set."""
    if not any(s.share > 0 for s in scenarios):
        return {s.key: 1.0 for s in scenarios}
    return {s.key: s.share for s in scenarios}


def address_of(scenario: Scenario | None, states: list[str]) -> str:
    """Key of the sender address for a posting of ``scenario`` with locations in ``states``:
    the address of a state named in ``address_in``, else the scenario's ('' = the default)."""
    if scenario is None:
        return ""
    names = {(s or "").strip().casefold() for s in states}
    for state, key in scenario.address_in.items():
        if state.casefold() in names:
            return key
    return scenario.address


def bounds(scenarios: list[Scenario]) -> dict[str, float]:
    """Per home the distance (km, as the crow flies) up to which a location is worth a
    look-up of the driving time."""
    out: dict[str, float] = {}
    for s in scenarios:
        if s.home:
            out[s.home] = max(out.get(s.home, 0.0), s.max_minutes * KM_PER_MINUTE)
    return out


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# -- the commute cache --------------------------------------------------------------------------


def coord(lat: float, lon: float) -> str:
    return f"{lat:.3f},{lon:.3f}"


def read_cache(vault: Vault) -> dict[str, dict[str, dict[str, float | None]]]:
    try:
        data = json.loads(vault.resolve(CACHE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def minutes_in(cache: dict[str, Any], home: str, lat: float, lon: float) -> float | None:
    """Minutes by car from ``home`` to a location, None when not fetched yet. A location no
    route leads to is stored as ``{"car": None}``: that counts as fetched and unreachable."""
    times = (cache.get(home) or {}).get(coord(lat, lon))
    if times is None:
        return None
    car = times.get("car")
    return float(car) if car is not None else NO_ROUTE
