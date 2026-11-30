"""Coordinates for posting locations that come without them.

Boards like devjobs.at publish coordinates; others only a place name. The prefilter needs
coordinates to tell whether a posting is near a home, so missing ones are looked up with
the OpenRouteService geocoder (the key of the commute times) and cached in
``market_geo`` – the same few hundred place names come up again and again. A place the
geocoder does not know is cached as unknown too.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable

import httpx

from lifeos.modules.jobsearch.model import Posting
from lifeos.modules.market.store import MarketStore

log = logging.getLogger("lifeos.market.geo")

URL = "https://api.openrouteservice.org/geocode/search"
PAUSE = 0.7  # the free plan allows 100 requests a minute
LAYERS = "locality,localadmin,county,borough,neighbourhood,macrocounty,region"
NOT_PLACES = {"remote", "homeoffice", "home office", "österreich", "austria", "europa"}


def query_of(city: str, region: str = "", country: str = "") -> str | None:
    """'Salzburg (Stadt)', 'Salzburg', 'AT' → 'Salzburg, Salzburg|AT'."""
    city = re.sub(r"\(.*?\)", " ", city or "")
    city = re.sub(r"\s+", " ", city).strip(" ,-")
    if not city or city.casefold() in NOT_PLACES:
        return None
    parts = [city] + ([region.strip()] if region and region.strip() != city else [])
    return ", ".join(parts) + "|" + (country or "").strip().upper()


class Geocoder:
    def __init__(
        self,
        store: MarketStore,
        api_key: str | None,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_calls: int = 60,
    ) -> None:
        self.store = store
        self.api_key = api_key
        self.http = http or httpx.Client(timeout=30)
        self.sleep = sleep
        self.max_calls = max_calls
        self.calls = 0
        self.stopped = not api_key

    def locate(self, posting: Posting) -> bool:
        """Fill in missing coordinates of ``posting``'s locations; True if all have some
        (or are no places)."""
        complete = True
        for loc in posting.locations:
            if loc.lat is not None and loc.lon is not None:
                continue
            q = query_of(loc.city, loc.region, loc.country)
            if q is None:
                continue
            found = self.store.geo(q)
            if found is None:
                found = self._lookup(q)
            if found is None:  # not looked up yet (no key, budget used up, error)
                complete = False
                continue
            if found[0] is not None:
                loc.lat, loc.lon = found
        return complete

    def _lookup(self, q: str) -> tuple[float | None, float | None] | None:
        if self.stopped or self.calls >= self.max_calls:
            return None
        text, _, country = q.partition("|")
        params = {"api_key": self.api_key, "text": text, "size": "1", "layers": LAYERS}
        if len(country) == 2:
            params["boundary.country"] = country
        if self.calls:
            self.sleep(PAUSE)
        self.calls += 1
        try:
            r = self.http.get(URL, params=params)
            if r.status_code in (401, 403, 429):
                log.warning("geocoder refused (%s); no more lookups this round", r.status_code)
                self.stopped = True
                return None
            r.raise_for_status()
            features = r.json().get("features") or []
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("geocoding %r failed: %s", text, exc)
            return None
        if not features:
            self.store.save_geo(q, None, None, "")
            return (None, None)
        lon, lat = features[0]["geometry"]["coordinates"][:2]
        label = (features[0].get("properties") or {}).get("label", "")
        self.store.save_geo(q, float(lat), float(lon), label)
        return (float(lat), float(lon))
