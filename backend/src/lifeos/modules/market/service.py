"""One round of the worker job ``market-import``.

1. **list** – every ``LIST_EVERY`` the ids each source has now: new ones are added, ids
   that disappeared are marked offline (the market's history keeps them),
2. **fetch** – postings not fetched yet, the newest first, paced by the source's
   ``min_delay`` and limited by a time budget, so a round stays short and the scheduler's
   other jobs run in between (the first fill of a large board takes many rounds),
3. **triage** – coordinates for the locations, skills from the text, then the prefilter
   fit against all job profiles – the same rules as for the job search,
4. **promote** – reachable postings from ``promote_fit`` on are handed to the job search
   (``JobStore``) like an import, together with those promoted by hand; postings that go
   offline or are rejected leave it again. The job search then treats them like any other
   posting (duplicates, AI matcher, applications).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.market.geo import Geocoder
from lifeos.modules.market.skills import SkillVocabulary, vocabulary_from
from lifeos.modules.market.source import MarketSource, SourceBlocked, SourceGone
from lifeos.modules.market.store import MarketStore, now_iso

log = logging.getLogger("lifeos.market")

LIST_EVERY = timedelta(hours=6)
SCORE_CHUNK = 200
SCORE_BUDGET = 120.0  # seconds of scoring per round
ADD_BATCH = 100


class MarketService:
    def __init__(
        self,
        store: MarketStore,
        jobs: JobStore,
        fit: Any,  # lifeos.modules.career.prefilter.FitIndex
        geocoder: Geocoder,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.jobs = jobs
        self.fit = fit
        self.geocoder = geocoder
        self.clock = clock
        self.sleep = sleep
        self.now = now

    # -- the round ------------------------------------------------------------------------

    def run(self, sources: list[MarketSource], fetch_budget: float, promote_fit: int) -> list[str]:
        events: list[str] = []
        deadline = self.clock() + fetch_budget
        for source in sources:
            try:
                events += self._list(source)
                events += self._fetch(source, deadline)
            except SourceBlocked as exc:
                events.append(f"{source.name} blocked: {exc}")
                self.store.add_run(source.name, "blocked", {"error": str(exc)[:500]})
            except Exception as exc:  # one broken source must not stop the others
                log.exception("market source %s failed", source.name)
                events.append(f"{source.name} failed: {exc}")
        scored = self.triage(SCORE_BUDGET)
        if scored:
            events.append(f"scored {scored}")
        promoted = self.store.promote_auto(promote_fit)
        if promoted:
            events.append(f"promoted {promoted}")
        for source in sources:
            sync = self.sync(source.name)
            if sync["added"] or sync["gone"]:
                events.append(f"{source.name}: job search +{sync['added']} −{sync['gone']}")
        return events

    def _list(self, source: MarketSource) -> list[str]:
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

    def _fetch(self, source: MarketSource, deadline: float) -> list[str]:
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
                    self.geocoder.locate(item.posting)
                    self.store.save(item)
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

    # -- triage ---------------------------------------------------------------------------

    def vocabulary(self, scorer: Any) -> SkillVocabulary:
        market_sources = list(self.store.counts())
        return vocabulary_from(self.jobs.index(), scorer.terms, exclude_sources=market_sources)

    def triage(self, budget: float) -> int:
        """Score postings whose inputs changed (profiles, homes, vocabulary); returns how
        many. Postings whose places could not be located yet are scored again later."""
        fit_signature, scorer = self.fit.scorer()
        vocab = self.vocabulary(scorer)
        signature = f"{fit_signature}.{vocab.signature}"
        deadline = self.clock() + budget
        after = ("", "")
        done = 0
        while self.clock() < deadline:
            chunk = self.store.to_score(signature, SCORE_CHUNK, after)
            if not chunk:
                break
            after = (chunk[-1].source, chunk[-1].id)
            complete: list[tuple[Any, int, str | None, bool]] = []
            partial: list[tuple[Any, int, str | None, bool]] = []
            for posting in chunk:
                located = self.geocoder.locate(posting)
                text = f"{posting.title}\n{posting.description}"
                posting.skills = list(dict.fromkeys([*posting.skills, *vocab.extract(text)]))
                fit = scorer.score(posting)
                reach = bool(fit.homes or fit.remote or not scorer.homes)
                (complete if located else partial).append((posting, fit.fit, fit.profile, reach))
            self.store.save_scores(complete, signature)
            self.store.save_scores(partial, "")  # scored, but again once located
            done += len(chunk)
        return done

    # -- hand over to the job search --------------------------------------------------------

    def sync(self, source: str) -> dict[str, int]:
        """Make the job search hold exactly the promoted online postings of ``source``."""
        ids = self.store.promoted(source)
        has_any = any(k.startswith(f"{source}:") for k in self.jobs.index())
        if not ids and not has_any:
            return {"added": 0, "gone": 0}
        diff = self.jobs.diff(source, ids)
        added = 0
        unknown = diff["unknown"]
        for i in range(0, len(unknown), ADD_BATCH):
            postings = self.store.postings(source, unknown[i : i + ADD_BATCH])
            added += self.jobs.add(postings)["added"] if postings else 0
        return {"added": added, "gone": diff["gone"]}
