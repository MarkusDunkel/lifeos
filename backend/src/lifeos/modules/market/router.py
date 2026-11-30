"""Market API: the pool of all postings of the market sources, its analysis and the
decisions which postings go on to the job search."""

from __future__ import annotations

import json
import statistics
from collections import Counter
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from lifeos.modules.career.market import title_stem
from lifeos.modules.jobsearch.model import ID_PATTERN, SOURCE_PATTERN
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.market.service import MarketService
from lifeos.modules.market.store import MarketStore

TOP = 30


class DecisionRequest(BaseModel):
    decision: str | None  # "manual" (promote), "rejected", None (back to the rules)


def build_router(
    store: MarketStore,
    service: MarketService,
    jobs: JobStore,
    sources: list[Any],
    promote_fit: int,
) -> APIRouter:
    router = APIRouter(prefix="/api/market", tags=["market"])
    labels = {s.name: s.label for s in sources}

    def _check(source: str, posting_id: str) -> None:
        if not SOURCE_PATTERN.match(source) or not ID_PATTERN.match(posting_id):
            raise HTTPException(400, "invalid posting")

    @router.get("/status")
    def status() -> dict:
        counts = store.counts()
        names = sorted(set(labels) | set(counts))
        return {
            "sources": [
                {
                    "name": n,
                    "label": labels.get(n, n),
                    "installed": n in labels,
                    "counts": counts.get(n, {}),
                }
                for n in names
            ],  # fmt: skip
            "promoteFit": promote_fit,
            "runs": store.runs(20),
        }

    @router.get("/postings")
    def postings(
        q: str = "",
        source: str | None = None,
        decision: str | None = Query(
            default=None, pattern="^(none|promoted|auto|manual|rejected)$"
        ),
        min_fit: int | None = Query(default=None, alias="minFit", ge=0, le=100),
        reach: bool | None = None,
        profile: str | None = None,
        sort: str = Query(default="new", pattern="^(new|fit)$"),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict:
        total, rows = store.search(q, source, decision, min_fit, reach, profile, offset,
                                   limit, sort)  # fmt: skip
        index = jobs.index()
        return {"total": total, "rows": [_row(r, labels, index) for r in rows]}

    @router.get("/postings/{source}/{posting_id}")
    def posting(source: str, posting_id: str) -> dict:
        _check(source, posting_id)
        row = store.row(source, posting_id)
        if row is None or not row.get("posting"):
            raise HTTPException(404, "posting not found")
        out = _row(row, labels, jobs.index())
        out["posting"] = json.loads(row["posting"])
        out["facts"] = json.loads(row["facts"] or "{}")
        return out

    @router.post("/postings/{source}/{posting_id}/decision")
    def decide(source: str, posting_id: str, body: DecisionRequest) -> dict:
        _check(source, posting_id)
        if body.decision not in (None, "manual", "rejected"):
            raise HTTPException(400, "decision must be manual, rejected or null")
        if not store.decide(source, posting_id, body.decision):
            raise HTTPException(404, "posting not found")
        sync = service.sync(source)
        return {"decision": body.decision, **sync}

    @router.get("/stats")
    def stats(source: str | None = None) -> dict:
        rows = store.active_rows(
            "source, id, title, company, cities, region, job_level, home_office, agency, "
            "salary_year, skills, employment, fit, fit_profile, reach, decision"
        )
        if source:
            rows = [r for r in rows if r["source"] == source]
        return market_stats(rows, jobs.index(), promote_fit)

    return router


def _row(r: dict[str, Any], labels: dict[str, str], index: dict[str, Any]) -> dict[str, Any]:
    key = f"{r['source']}:{r['id']}"
    entry = index.get(key)
    return {
        "key": key,
        "source": r["source"],
        "sourceLabel": labels.get(r["source"], r["source"]),
        "id": r["id"],
        "title": r.get("title") or "",
        "company": r.get("company") or "",
        "cities": json.loads(r.get("cities") or "[]"),
        "region": r.get("region"),
        "datePosted": r.get("date_posted"),
        "firstSeen": r.get("first_seen"),
        "salaryYear": r.get("salary_year"),
        "jobLevel": r.get("job_level"),
        "homeOffice": _flag(r.get("home_office")),
        "agency": _flag(r.get("agency")),
        "skills": json.loads(r.get("skills") or "[]"),
        "fit": r.get("fit"),
        "profile": r.get("fit_profile"),
        "reach": _flag(r.get("reach")),
        "decision": r.get("decision"),
        # in the job search: as its own posting or as a duplicate of another board's
        "inJobs": bool(entry) and not entry.get("goneAt"),
        "duplicateOf": entry.get("duplicateOf") if entry else None,
    }


def _flag(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _share(rows: list[dict[str, Any]], column: str) -> dict[str, Any]:
    known = [r[column] for r in rows if r[column] is not None]
    yes = sum(1 for v in known if v)
    return {"yes": yes, "known": len(known), "share": round(yes / len(known), 3) if known else None}


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values)) if values else None


def market_stats(
    rows: list[dict[str, Any]], index: dict[str, dict[str, Any]], promote_fit: int
) -> dict[str, Any]:
    """What the market asks for: regions, levels, home office, agencies, salaries, skills,
    companies and titles of the online postings, and how many fit the profiles."""
    skills: Counter[str] = Counter()
    for r in rows:
        skills.update(set(json.loads(r["skills"] or "[]")))
    employment: Counter[str] = Counter()
    for r in rows:
        employment.update(json.loads(r["employment"] or "[]"))
    salaries = [r["salary_year"] for r in rows if r["salary_year"]]
    by_level: dict[str, list[float]] = {}
    for r in rows:
        if r["salary_year"] and r["job_level"]:
            by_level.setdefault(r["job_level"], []).append(r["salary_year"])
    direct = [r for r in rows if not r["agency"]]
    relevant = [r for r in rows if r["reach"] and (r["fit"] or 0) >= promote_fit]
    in_jobs = [
        index[k]
        for r in rows
        if r["decision"] in ("auto", "manual")
        and (k := f"{r['source']}:{r['id']}") in index
        and not index[k].get("goneAt")
    ]
    return {
        "postings": len(rows),
        "regions": Counter(r["region"] or "?" for r in rows).most_common(),
        "levels": Counter(r["job_level"] or "?" for r in rows).most_common(),
        "employment": employment.most_common(),
        "homeOffice": _share(rows, "home_office"),
        "agency": _share(rows, "agency"),
        "salary": {
            "known": len(salaries),
            "median": _median(salaries),
            "byLevel": sorted(
                (
                    {"level": k, "postings": len(v), "median": _median(v)}
                    for k, v in by_level.items()
                ),
                key=lambda x: -x["postings"],
            ),  # fmt: skip
        },
        "skills": skills.most_common(TOP),
        "companies": Counter(r["company"] for r in direct if r["company"]).most_common(TOP),
        "titles": [
            (t, n)
            for t, n in Counter(title_stem(r["title"] or "") for r in rows).most_common(TOP)
            if t
        ],
        "fit": {
            "promoteFit": promote_fit,
            "relevant": len(relevant),
            "byProfile": Counter(r["fit_profile"] or "?" for r in relevant).most_common(),
            "unscored": sum(1 for r in rows if r["fit"] is None),
        },
        # in the job search: its own posting = a job the curated boards do not have
        "jobs": {
            "promoted": len(in_jobs),
            "own": sum(1 for e in in_jobs if not e.get("duplicateOf")),
            "duplicates": sum(1 for e in in_jobs if e.get("duplicateOf")),
        },
    }
