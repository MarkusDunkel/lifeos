"""The job search dashboard: funnel, learning curve, AI quality, demand per profile and
profile × place.

Every section is split by source: sources deliver postings of different maturity and are
not compared with each other, so nothing here adds their scores up – only counts.
Everything is derived from the pool (postings, prefilter columns, assessments, trace), the
owner's decisions and the commute cache, so building it is cheap. "Good fit" means a
prefilter fit of at least :data:`GOOD_FIT` to the best profile.

The learning curve is the measure of the job loop: of what the AI recommended, how much the
owner said yes to (per source and week), which postings the owner had to pick by hand and
at which stage those got stuck, and what the sample slots below the cut turned up.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from lifeos.modules.career.profiles import CareerFiles
from lifeos.modules.career.scenarios import NO_ROUTE, Scenario
from lifeos.modules.career.scenarios import shares as scenario_shares
from lifeos.modules.jobsearch.decisions import Decisions
from lifeos.modules.jobsearch.source import job_sources, label_of
from lifeos.modules.jobsearch.store import JobStore, priority

GOOD_FIT = 50
TOP_CITIES = 5
WEEKS = 8
REMOTE = "Remote"
STAGES = ("active", "reach", "passed", "screened", "assessed", "apply", "yes", "applied")


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 1) if values else None


def _week(at: str, tz: ZoneInfo) -> str:
    """The Monday of the week of an ISO timestamp, in the owner's time zone."""
    moment = datetime.fromisoformat(at)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    day = moment.astimezone(tz).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def build_dashboard(
    store: JobStore,
    fit: Any,
    matcher: Any | None = None,
    commutes: Any | None = None,
    files: CareerFiles | None = None,
    decisions: Decisions | None = None,
    sources: list[Any] | None = None,
    now: datetime | None = None,
    timezone: str = "UTC",
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    tz = ZoneInfo(timezone)
    files = files or CareerFiles(store.vault)
    decisions = decisions or Decisions(store.vault)
    sources = sources if sources is not None else job_sources()
    fit.refresh(2.0)  # a moment at most; the worker does the bulk
    overview = files.overview()
    weights = {e.slug: e.weight for e in overview.entries if e.status == "active"}
    total_weight = sum(weights.values()) or 1
    titles = {p.slug: p.title for p in files.profiles() if p.slug in weights}
    homes = [h.label for h in fit.homes()]
    scenarios = fit.scenarios()
    plan = matcher.plan() if matcher is not None else None
    status: dict[str, Any] = matcher.status() if matcher is not None else {}
    version = matcher.version() if matcher is not None else None

    rows = store.rows(
        "source, id, title, first_seen, date_posted, cities, fit, fit_profile, reach, places, "
        "fit_detail, application, screen, screen_version",
        "gone_at IS NULL AND duplicate_of IS NULL",
    )
    names = sorted({r["source"] for r in rows} | {s.name for s in sources},
                   key=lambda n: (priority(f"{n}:"), n))  # fmt: skip
    key_of = lambda r: f"{r['source']}:{r['id']}"  # noqa: E731
    by_key = {key_of(r): r for r in rows}

    def mark(source: str) -> int:
        from lifeos.modules.career.prefilter import PASS_FIT

        return plan.pass_mark(source) if plan else PASS_FIT

    records = matcher.load() if matcher is not None else {}
    assessed = {k: r for k, r in records.items() if r.get("assessment")}
    failed = [k for k, r in records.items() if r.get("error") and not r.get("assessment")]
    decided = decisions.latest()

    # -- funnel -------------------------------------------------------------------------------
    per: dict[str, Counter[str]] = {n: Counter() for n in names}
    for r in rows:
        key, c = key_of(r), per[r["source"]]
        c["active"] += 1
        if not r["reach"]:
            continue
        c["reach"] += 1
        if (r["fit"] or 0) < mark(r["source"]):
            continue
        c["passed"] += 1
        c["screened"] += r["screen"] is not None and r["screen_version"] == version
        if key not in records and not r["application"]:
            c["open"] += 1
    for key, r in assessed.items():
        source = key.partition(":")[0]
        c = per.setdefault(source, Counter())
        if key in by_key:
            c["assessed"] += 1
            verdict = r["assessment"]["recommendation"]
            c[verdict] += 1
    for d in decided.values():
        if d.get("decision") == "yes":
            per.setdefault(str(d.get("source", "")), Counter())["yes"] += 1
    for r in rows:
        per[r["source"]]["applied"] += bool(r["application"])
    names = [n for n in names if n in per] + [n for n in per if n not in names]
    counts = store.source_counts()
    total: Counter[str] = Counter()
    for c in per.values():
        total.update(c)
    daily = status.get("dailyLimit") or 0
    ops = []
    for n in names:
        src = next((s for s in sources if s.name == n), None)
        kind = "import" if src is None or src.collect == "pc" else "fetch"
        ops.append({
            "source": n,
            "collect": getattr(src, "collect", None),
            "lastRun": (store.last_run(n, kind) or {}).get("at"),
            "pending": counts.get(n, {}).get("pending", 0),
            "unscored": counts.get(n, {}).get("unscored", 0),
            "used": (status.get("autoBySource") or {}).get(n, 0),
            "screened": (status.get("screenedBySource") or {}).get(n, 0),
        })  # fmt: skip
    places = scenario_places(store, scenarios, status, now, tz)
    funnel = {
        "stages": list(STAGES),
        "bySource": {n: {s: per[n].get(s, 0) for s in (*STAGES, "maybe", "no", "open")}
                     for n in names},
        "total": {s: total.get(s, 0) for s in (*STAGES, "maybe", "no", "open")},
        "active": total["active"],
        "reach": total["reach"],
        "passed": total["passed"],
        "assessed": total["assessed"],
        "verdicts": {v: total.get(v, 0) for v in ("apply", "maybe", "no")},
        "applied": total["applied"],
        "open": total["open"],
        "daysLeft": -(-total["open"] // daily) if daily else None,
        "matcher": status,
        "ops": ops,
        "scenarios": places,
    }  # fmt: skip

    # -- learning curve -----------------------------------------------------------------------
    first_week = _week((now - timedelta(weeks=WEEKS - 1)).isoformat(), tz)
    weeks: dict[str, dict[str, Counter[str]]] = {}
    picked_weeks: dict[str, Counter[str]] = {}
    learn: dict[str, Counter[str]] = {n: Counter() for n in names}
    for key, r in assessed.items():
        if r["assessment"]["recommendation"] != "apply":
            continue
        source = key.partition(":")[0]
        d = decided.get(key)
        if d and d.get("origin") == "missed":
            continue  # counted with what the owner picked
        answer = d.get("decision") if d else None
        bucket = "yes" if answer == "yes" else "no" if answer == "no" else "undecided"
        learn.setdefault(source, Counter()).update(["recommended", bucket])
        week = _week(r.get("at") or now.isoformat(), tz)
        if week >= first_week:
            weeks.setdefault(week, {}).setdefault(source, Counter()).update(["recommended",
                                                                             bucket])  # fmt: skip
    picked: Counter[str] = Counter()
    for d in decided.values():
        if d.get("origin") != "missed" or d.get("decision") != "yes":
            continue
        stage = (d.get("diagnosis") or {}).get("stage", "unknown")
        picked[stage] += 1
        learn.setdefault(str(d.get("source", "")), Counter())["picked"] += 1
        week = _week(d["at"], tz)
        if week >= first_week:
            picked_weeks.setdefault(week, Counter())[stage] += 1
    for key, r in assessed.items():
        if r.get("kind") != "sample":
            continue
        c = learn.setdefault(key.partition(":")[0], Counter())
        c["samples"] += 1
        c["sampleApply"] += r["assessment"]["recommendation"] == "apply"
        c["sampleYes"] += (decided.get(key) or {}).get("decision") == "yes"
    week_list = []
    monday = datetime.fromisoformat(first_week).date()
    for i in range(WEEKS):
        week = (monday + timedelta(weeks=i)).isoformat()
        week_list.append({
            "week": week,
            "bySource": {n: {k: weeks.get(week, {}).get(n, Counter()).get(k, 0)
                             for k in ("recommended", "yes", "no", "undecided")}
                         for n in names},
            "picked": dict(picked_weeks.get(week, {})),
        })  # fmt: skip
    watch = sum(
        1 for k, d in decided.items()
        if d.get("decision") == "yes" and k in by_key and not by_key[k]["application"]
    )  # fmt: skip
    learning = {
        "weeks": week_list,
        "bySource": {
            n: {
                "recommended": c["recommended"], "yes": c["yes"], "no": c["no"],
                "undecided": c["undecided"], "picked": c["picked"],
                "yesRate": round(c["yes"] / (c["yes"] + c["no"]), 3) if c["yes"] + c["no"]
                else None,
                "samples": c["samples"], "sampleApply": c["sampleApply"],
                "sampleYes": c["sampleYes"],
            }
            for n, c in ((n, learn.get(n, Counter())) for n in names)
        },
        "picked": [{"stage": s, "count": n} for s, n in picked.most_common()],
        "watch": watch,
        "applied": total["applied"],
    }  # fmt: skip

    # -- good postings: demand per profile, profile × place -------------------------------------
    good = [r for r in rows if (r["fit"] or 0) >= GOOD_FIT and r["fit_profile"] in titles]
    week_ago = (now - timedelta(days=7)).isoformat()
    fortnight = (now - timedelta(days=14)).isoformat()

    def published(r: Any) -> str:
        """When the posting was published (the first import saw everything at once)."""
        return r["date_posted"] or r["first_seen"] or ""

    demand = []
    for slug, title in titles.items():
        mine = [r for r in good if r["fit_profile"] == slug]
        near = [r for r in mine if r["reach"]]
        demand.append({
            "slug": slug, "title": title, "good": len(mine), "near": len(near),
            "share": round(len(mine) / len(good), 3) if good else 0.0,
            "weight": round(weights[slug] / total_weight, 3),
            "newWeek": sum(1 for r in mine if published(r) >= week_ago),
            "newWeekBefore": sum(1 for r in mine if fortnight <= published(r) < week_ago),
            "bySource": {n: {"good": sum(1 for r in mine if r["source"] == n),
                             "near": sum(1 for r in near if r["source"] == n)}
                         for n in names},
        })  # fmt: skip
    demand.sort(key=lambda d: -d["good"])

    details = {key_of(r): json.loads(r["fit_detail"]) for r in good if r["fit_detail"]}

    def spots(r: Any) -> list[str]:
        """Where a good posting counts: its living scenario when one holds, else its
        cities."""
        out = json.loads(r["places"] or "[]") if r["reach"] else []
        return out or [f"city:{c}" for c in json.loads(r["cities"] or "[]")]

    cities: Counter[str] = Counter()
    for r in good:
        cities.update(s[5:] for s in spots(r) if s.startswith("city:"))
    columns = [s.key for s in scenarios] + [c for c, _ in cities.most_common(TOP_CITIES)]
    matrix: dict[str, dict[str, Counter[str]]] = {
        slug: {c: Counter() for c in columns} for slug in titles
    }
    for r in good:
        for spot in spots(r):
            column = spot[5:] if spot.startswith("city:") else spot
            if column in matrix[r["fit_profile"]]:
                matrix[r["fit_profile"]][column][r["source"]] += 1
    times: dict[str, list[float]] = {label: [] for label in homes}
    for detail in details.values():
        for near in detail.get("homes") or []:
            minutes = near.get("minutes")
            if minutes is not None and minutes < NO_ROUTE and near.get("label") in times:
                times[near["label"]].append(minutes)
    commute_median = {label: _median(times[label]) for label in homes if times[label]}

    # every online posting by its scenario: reachable → prefilter → assessed → apply → my yes
    by_scenario: dict[str, Counter[str]] = {s.key: Counter() for s in scenarios}
    for r in rows:
        if not r["reach"]:
            continue
        key = key_of(r)
        verdict = (assessed.get(key) or {}).get("assessment", {}).get("recommendation")
        for name in json.loads(r["places"] or "[]"):
            c = by_scenario.get(name)
            if c is None:
                continue
            c["reach"] += 1
            c["passed"] += (r["fit"] or 0) >= mark(r["source"])
            c["assessed"] += verdict is not None
            c["apply"] += verdict == "apply"
            c["yes"] += (decided.get(key) or {}).get("decision") == "yes"
    places = {
        "columns": columns,
        "scenarios": [
            s.public() | {n: by_scenario[s.key][n]
                          for n in ("reach", "passed", "assessed", "apply", "yes")}
            for s in scenarios
        ],
        "rows": [
            {"slug": s, "title": titles[s],
             "counts": {c: sum(matrix[s][c].values()) for c in columns},
             "bySource": {c: dict(matrix[s][c]) for c in columns}}
            for s in titles
        ],
        "commuteMedian": commute_median,
    }  # fmt: skip

    # -- AI quality ---------------------------------------------------------------------------
    quality: dict[str, Any] | None = None
    if assessed:
        signature = matcher.signature()

        def measure(keys: list[str]) -> dict[str, Any]:
            points, tokens, list_eur = [], [], []
            same_profile = 0
            by_profile: dict[str, Counter[str]] = {}
            verdicts: Counter[str] = Counter()
            for k in keys:
                r = assessed[k]
                a = r["assessment"]
                verdicts[a["recommendation"]] += 1
                row = by_key.get(k) or store.row(k)
                if row is not None and row["fit"] is not None:
                    points.append({"key": k, "title": row["title"] or "",
                                   "prefilter": row["fit"], "ai": a.get("fit"),
                                   "recommendation": a.get("recommendation"),
                                   "kind": r.get("kind")})  # fmt: skip
                    same_profile += row["fit_profile"] == a.get("best_profile")
                by_profile.setdefault(a.get("best_profile") or "?",
                                      Counter())[a["recommendation"]] += 1  # fmt: skip
                usage = r.get("usage") or {}
                if usage.get("tokens"):
                    tokens.append(usage["tokens"])
                if usage.get("listEur") is not None:
                    list_eur.append(usage["listEur"])
            ranked = sorted(by_profile.items(), key=lambda kv: -sum(kv[1].values()))
            diffs = [p["prefilter"] - p["ai"] for p in points if p["ai"] is not None]
            return {
                "assessed": len(keys),
                "points": points,
                "prefilterMean": _mean([p["prefilter"] for p in points]),
                "aiMean": _mean([p["ai"] for p in points if p["ai"] is not None]),
                "offset": _mean(diffs),
                "sameProfile": round(same_profile / len(points), 3) if points else None,
                "hitRate": round((verdicts["apply"] + verdicts["maybe"]) / len(keys), 3),
                "byProfile": [{"slug": s, "title": titles.get(s, s),
                               "counts": {v: c.get(v, 0) for v in ("apply", "maybe", "no")}}
                              for s, c in ranked],
                "stale": sum(1 for k in keys if assessed[k].get("signature") != signature),
                "tokensMean": _mean(tokens),
                "listEurMean": _mean(list_eur),
                "listEurTotal": round(sum(list_eur), 2),
            }  # fmt: skip

        keys_by_source: dict[str, list[str]] = {}
        for k in assessed:
            keys_by_source.setdefault(k.partition(":")[0], []).append(k)
        quality = measure(list(assessed)) | {
            "failed": len(failed),
            "bySource": {n: measure(keys_by_source[n]) for n in names if n in keys_by_source},
        }

    return {
        "generatedAt": now.isoformat(timespec="seconds"),
        "goodFit": GOOD_FIT,
        "sources": [{"name": n, "label": label_of(sources, n)} for n in names],
        "funnel": funnel,
        "learning": learning,
        "demand": demand,
        "places": places,
        "quality": quality,
    }


def _counts(status: dict[str, Any], key: str) -> dict[str, int]:
    found: Any = status.get(key) or {}
    return {str(k): int(v) for k, v in cast("dict[Any, Any]", found).items()}


def scenario_places(
    store: JobStore,
    scenarios: list[Scenario],
    status: dict[str, Any],
    now: datetime | None = None,
    tz: ZoneInfo | None = None,
) -> list[dict[str, Any]]:
    """Per living scenario: its share, today's places and what each stage used of them, and
    the share it really got among the suggestions of the last seven days (the target the
    control room checks)."""
    shares = scenario_shares(scenarios)
    whole = sum(shares.values()) or 1.0
    today = (now or datetime.now(UTC)).astimezone(tz or ZoneInfo("UTC")).date()
    week = store.suggestions((today - timedelta(days=6)).isoformat())
    week = [s for s in week if s["kind"] != "migrated"]
    got = Counter(str(s["scenario"]) for s in week)
    on_day = Counter(str(s["scenario"]) for s in week if s["day"] == today.isoformat())
    by = _counts(status, "autoByScenario")
    screened = _counts(status, "screenedByScenario")
    samples = _counts(status, "samplesByScenario")
    out: list[dict[str, Any]] = []
    for sc in scenarios:
        part = shares.get(sc.key, 0.0) / whole
        out.append({
            "key": sc.key, "label": sc.label, "share": round(100 * part, 1),
            "screened": screened.get(sc.key, 0), "assessed": by.get(sc.key, 0),
            "samples": samples.get(sc.key, 0), "suggestedToday": on_day.get(sc.key, 0),
            "suggestedWeek": got.get(sc.key, 0),
            "weekShare": round(100 * got.get(sc.key, 0) / len(week), 1) if week else None,
        })  # fmt: skip
    return out
