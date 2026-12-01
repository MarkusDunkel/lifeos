"""Driving times from the homes to the postings, fetched from OpenRouteService.

The living scenarios (:mod:`lifeos.modules.career.scenarios`) ask how many minutes by car a
posting is from a home. Durations (``driving-car``) are fetched with the matrix API – one
home as source, many posting locations as destinations – for every location the prefilter
is waiting for (a posting is ``pending`` while minutes that could change its scenario are
missing). Many postings share a location (a city centre), so the cache is per home and
rounded coordinate, not per posting:
``.lifeos/jobsearch/commute.json`` = ``{home label: {"lat,lon": {"car": min}}}``.

The worker job ``commute`` fills what is missing (``LIFEOS_ORS_API_KEY``; free plan: 500
matrix requests a day, 40 a minute); the prefilter then scores the waiting postings again.
The times are without live traffic.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterable
from typing import Any

import httpx

from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.career.prefilter import Fit, fit_from
from lifeos.modules.career.scenarios import CACHE_FILE, Home, coord, load_homes, read_cache

log = logging.getLogger("lifeos.career.commute")

# api.openrouteservice.org is gone since 2026-11-24 (410); same keys, new host
ORS_URL = "https://api.heigit.org/openrouteservice/v2/matrix/{profile}"
PROFILE = "driving-car"
BATCH = 100  # destinations per request (the free plan allows 3500 routes per request)
PAUSE = 1.6  # seconds between requests (40 per minute)
MAX_REQUESTS = 60  # per round, well below the daily quota
PENDING = "gone_at IS NULL AND fit_detail LIKE '%\"pending\": true%'"


def describe(exc: Exception) -> str:
    """A short reason for the job message (status code, not the HTML error page)."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} from {exc.request.url.host}"
    return f"{type(exc).__name__}: {exc}"[:120]


class OrsClient:
    def __init__(self, api_key: str, http: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:  # fmt: skip
        self.api_key = api_key
        self.http = http or httpx.Client(timeout=60)
        self.sleep = sleep
        self.requests = 0
        self.last_error = ""

    def durations(self, home: Home, targets: list[tuple[float, float]]) -> list[float | None]:
        """Minutes by car from ``home`` to each ``(lat, lon)`` target (None: no route)."""
        if self.requests:
            self.sleep(PAUSE)
        self.requests += 1
        body = {
            "locations": [[home.lon, home.lat]] + [[lon, lat] for lat, lon in targets],
            "sources": [0],
            "destinations": list(range(1, len(targets) + 1)),
            "metrics": ["duration"],
        }
        r = self.http.post(ORS_URL.format(profile=PROFILE), json=body,
                           headers={"Authorization": self.api_key})  # fmt: skip
        r.raise_for_status()
        row = (r.json().get("durations") or [[]])[0]
        return [round(d / 60, 1) if d is not None else None for d in row]


def waiting(store: Any) -> list[Fit]:
    """The stored fits of the postings the prefilter is waiting for minutes on."""
    return [fit_from(json.loads(r["fit_detail"])) for r in store.rows("fit_detail", PENDING)]


class Commutes:
    """The cache of driving times, read by the prefilter and filled by the worker."""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault

    def read(self) -> dict[str, dict[str, dict[str, float | None]]]:
        return read_cache(self.vault)

    def homes(self) -> dict[str, Home]:
        return {h.label: h for h in load_homes(self.vault)}

    def annotate(self, fit: Fit) -> dict[str, Any]:
        """The minutes per home in reach, those of the scenario's home (else the quickest)
        and the rank of the scenario (the factor on the ranking)."""
        per_home = {n.label: {"car": n.minutes, "estimated": n.estimated}
                    for n in fit.homes if n.minutes is not None}  # fmt: skip
        known = [n.minutes for n in fit.homes if n.minutes is not None]
        best = fit.minutes if fit.minutes is not None else min(known) if known else None
        return {"homes": per_home, "minutes": best,
                "factor": round(fit.penalty, 3)}  # fmt: skip

    def fill(self, client: OrsClient, fits: Iterable[Fit],
             max_requests: int = MAX_REQUESTS) -> dict[str, int]:  # fmt: skip
        """Fetch the minutes that are missing for the homes of ``fits``."""
        cache = self.read()
        homes = self.homes()
        wanted: dict[str, dict[str, tuple[float, float]]] = {}
        for f in fits:
            for near in f.homes:
                if near.minutes is not None or near.lat is None or near.lon is None:
                    continue
                if near.label not in homes:
                    continue
                c = coord(near.lat, near.lon)
                if c not in (cache.get(near.label) or {}):
                    wanted.setdefault(near.label, {})[c] = (round(near.lat, 3), round(near.lon, 3))
        fetched = failed = 0
        for label, targets in wanted.items():
            items = list(targets.items())
            for i in range(0, len(items), BATCH):
                if client.requests >= max_requests:
                    break
                chunk = items[i : i + BATCH]
                try:
                    minutes = client.durations(homes[label], [t for _, t in chunk])
                except (httpx.HTTPError, ValueError) as exc:
                    log.warning("driving times for %s failed: %s", label, exc)
                    client.last_error = describe(exc)
                    failed += len(chunk)
                    continue
                results = {c: {"car": m} for (c, _), m in zip(chunk, minutes, strict=False)}
                cache.setdefault(label, {}).update(results)
                fetched += len(results)
                write_atomic(self.vault.resolve(CACHE_FILE), json.dumps(cache))
        missing = sum(len(t) for t in wanted.values()) - fetched - failed
        return {"fetched": fetched, "failed": failed, "left": max(missing, 0),
                "requests": client.requests}  # fmt: skip
