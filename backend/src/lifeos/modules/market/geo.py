"""Coordinates for posting locations that come without them.

Boards like devjobs.at publish coordinates; others only a place name. The prefilter needs
coordinates to tell whether a posting is near a home, so missing ones are looked up with
OpenStreetMap's Nominatim and cached in ``market_geo`` – the same few hundred place names
come up again and again, so the service sees each only once. Its usage policy: at most one
request a second, an identifying ``User-Agent``, no heavy bulk use; a place it does not
know is cached as unknown too.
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

URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "LifeOS-jobsearch/0.1 (personal job search; place names of job postings)"
PAUSE = 1.1  # the usage policy allows one request a second
NOT_PLACES = {"remote", "homeoffice", "home office", "österreich", "austria", "europa"}


def query_of(city: str, region: str = "", country: str = "") -> str | None:
    """'Salzburg (Stadt)', 'Salzburg', 'AT' → 'Salzburg|AT'; 'Wien 3. Bezirk' → 'Wien'
    (a district number would be taken for a house number)."""
    city = re.sub(r"\(.*?\)", " ", city or "")
    city = re.sub(r"\s*,?\s*\d{1,2}\.\s*(Bezirk\b)?.*$", "", city)
    city = re.sub(r"\s+", " ", city).strip(" ,-")
    if not city or city.casefold() in NOT_PLACES:
        return None
    parts = [city] + ([region.strip()] if region and region.strip() != city else [])
    return ", ".join(parts) + "|" + (country or "").strip().upper()


class Geocoder:
    """``enabled=False``: only the cache answers (the web process never calls out)."""

    def __init__(
        self,
        store: MarketStore,
        enabled: bool = True,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_calls: int = 60,
    ) -> None:
        self.store = store
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT})
        self.sleep = sleep
        self.max_calls = max_calls
        self.calls = 0
        self.stopped = not enabled

    def locate(self, posting: Posting) -> bool:
        """Fill in missing coordinates of ``posting``'s locations; True if all have some
        (or are no places, or are known to be unknown)."""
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
            if found is None:  # not looked up yet (switched off, budget used up, error)
                complete = False
                continue
            if found[0] is not None:
                loc.lat, loc.lon = found
        return complete

    def _lookup(self, q: str) -> tuple[float | None, float | None] | None:
        if self.stopped or self.calls >= self.max_calls:
            return None
        text, _, country = q.partition("|")
        # settlements only: no street addresses, no centroids of whole states
        params = {"q": text, "format": "jsonv2", "limit": "1", "featureType": "settlement"}
        if len(country) == 2:
            params["countrycodes"] = country.lower()
        if self.calls:
            self.sleep(PAUSE)
        self.calls += 1
        try:
            r = self.http.get(URL, params=params)
        except httpx.HTTPError as exc:
            log.warning("geocoder unreachable (%s); no more lookups this round", type(exc).__name__)
            self.stopped = True
            return None
        if r.status_code != 200:
            # never log the URL: a geocoder with a key would carry it there
            log.warning("geocoder answered %s; no more lookups this round", r.status_code)
            self.stopped = True
            return None
        try:
            hits = r.json()
        except ValueError:
            self.stopped = True
            return None
        if not hits:
            self.store.save_geo(q, None, None, "")
            return (None, None)
        lat, lon = float(hits[0]["lat"]), float(hits[0]["lon"])
        self.store.save_geo(q, lat, lon, str(hits[0].get("display_name", ""))[:200])
        return (lat, lon)
