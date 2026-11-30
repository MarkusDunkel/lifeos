"""One round of the worker job ``job-collect``: the sources the server collects itself.

1. **list** – every ``LIST_EVERY`` the ids each source has now: new ones are added, ids
   that disappeared are marked offline,
2. **fetch** – postings not fetched yet, the newest first, paced by the source's
   ``min_delay`` and limited by a time budget, so a round stays short and the scheduler's
   other jobs run in between (the first fill of a large board takes many rounds),
3. **prepare and score** – for all sources, also those an importer pushes: the preparation
   steps each source asks for (coordinates, skills from the text), then the prefilter
   (:meth:`lifeos.modules.career.prefilter.FitIndex.refresh`).

From there every posting is on the same path: its source's quota for the AI stages, the
assessment, the owner's review.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from lifeos.modules.jobsearch.geo import Geocoder
from lifeos.modules.jobsearch.source import SourceBlocked, SourceGone
from lifeos.modules.jobsearch.store import JobStore, now_iso

log = logging.getLogger("lifeos.jobsearch.collect")

LIST_EVERY = timedelta(hours=6)
SCORE_BUDGET = 120.0  # seconds of scoring per round


class Collector:
    def __init__(
        self,
        store: JobStore,
        fit: Any,  # lifeos.modules.career.prefilter.FitIndex
        geocoder: Geocoder,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.fit = fit
        self.geocoder = geocoder
        self.clock = clock
        self.sleep = sleep
        self.now = now

    def run(self, sources: list[Any], fetch_budget: float) -> list[str]:
        events: list[str] = []
        deadline = self.clock() + fetch_budget
        for source in sources:
            if getattr(source, "collect", "server") != "server":
                continue
            try:
                events += self._list(source)
                events += self._fetch(source, deadline)
            except SourceBlocked as exc:
                events.append(f"{source.name} blocked: {exc}")
                self.store.add_run(source.name, "blocked", {"error": str(exc)[:500]})
            except Exception as exc:  # one broken source must not stop the others
                log.exception("job source %s failed", source.name)
                events.append(f"{source.name} failed: {exc}")
        scored = self.fit.refresh(SCORE_BUDGET, self.clock)
        if scored:
            events.append(f"scored {scored}")
        return events

    def _list(self, source: Any) -> list[str]:
        last = self.store.last_run(source.name, "listing")
        if last and self.now() - datetime.fromisoformat(last["at"]) < LIST_EVERY:
            return []
        listing = source.listing()
        if not listing:
            # an empty list is a broken listing, not a board without postings: marking
            # every posting offline would end their history
            raise RuntimeError("the listing is empty")
        result = self.store.apply_listing(source.name, listing)
        self.store.add_run(source.name, "listing", result)
        return [f"{source.name} listed {result['listed']} (+{result['new']}, −{result['gone']})"]

    def _fetch(self, source: Any, deadline: float) -> list[str]:
        fetched = gone = failed = 0
        started = now_iso()
        tried: set[str] = set()  # a posting that failed waits for the next round
        try:
            while self.clock() < deadline:
                ids = [i for i in self.store.pending(source.name, 50 + len(tried))
                       if i not in tried]  # fmt: skip
                if not ids:
                    break
                for pid in ids:
                    if tried:
                        self.sleep(source.min_delay)
                    if self.clock() >= deadline:
                        break
                    tried.add(pid)
                    try:
                        item = source.fetch(pid)
                    except SourceGone:
                        self.store.mark_gone(source.name, pid)
                        gone += 1
                        continue
                    except SourceBlocked:
                        raise
                    except Exception as exc:
                        log.warning("fetching %s:%s failed: %s", source.name, pid, exc)
                        self.store.fetch_failed(source.name, pid, str(exc))
                        failed += 1
                        continue
                    if "geocode" in getattr(source, "steps", ()):
                        self.geocoder.locate(item.posting)
                    self.store.add([item])
                    fetched += 1
        finally:
            if fetched or gone or failed:
                self.store.add_run(
                    source.name,
                    "fetch",
                    {"started": started, "fetched": fetched, "gone": gone, "failed": failed},
                )
        if not (fetched or gone or failed):
            return []
        return [f"{source.name} fetched {fetched}" + (f", {failed} failed" if failed else "")]
