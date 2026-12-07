"""Job search API.

``/api/jobsearch/import/*`` is used by importers that push postings (bearer token
``LIFEOS_JOBSEARCH_IMPORT_TOKEN``, checked in the auth middleware); the other routes serve
the web app: the catalogue of all postings of all sources, the AI's recommendations with
the owner's decisions, and the dashboard.

Sources are never ranked against each other: a list sorted by fit or by recommendation
keeps each source's postings together when it spans several sources.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from lifeos.core.vault import write_atomic
from lifeos.modules.jobsearch.decisions import WISHES_FILE, Decisions, Stage, stage_of
from lifeos.modules.jobsearch.model import ID_PATTERN, SOURCE_PATTERN, Posting
from lifeos.modules.jobsearch.source import job_sources, label_of
from lifeos.modules.jobsearch.store import ENTRY_COLUMNS, JobStore, _entry, priority, split_key

MAX_IDS = 50_000
RANK = {"apply": 0, "maybe": 1, None: 2, "no": 3}  # order of sort=match
MAX_POSTINGS = 200
LEARNED_HEADING = "## Learned from decisions"


class DiffRequest(BaseModel):
    source: str
    ids: list[str] = Field(max_length=MAX_IDS)


class PostingsRequest(BaseModel):
    postings: list[Posting] = Field(max_length=MAX_POSTINGS)


class FinishRequest(BaseModel):
    source: str
    started: str | None = None
    listed: int = 0
    new: int = 0
    duplicates: int = 0
    reposts: int = 0
    failed: int = 0
    complete: bool = True  # False when the run was interrupted or limited
    errors: list[str] = Field(default_factory=list, max_length=20)


class DecisionRequest(BaseModel):
    decision: str | None  # "yes", "no" or null (withdraw)
    reason: str = Field(default="", max_length=2000)


class FindingRequest(BaseModel):
    status: str  # "accepted" | "dismissed" | "open"


# -- response models -----------------------------------------------------------------------
# Runs, decisions and matcher state are stored JSON. Records written by older versions may miss
# fields, hence the defaults on those models.

Verdict = Literal["apply", "maybe", "no"]


class ImportRunOut(BaseModel):
    """One pushed import as recorded by ``/import/finish``."""

    at: str = ""
    source: str = ""
    started: str | None = None
    listed: int = 0
    new: int = 0
    duplicates: int = 0
    reposts: int = 0
    failed: int = 0
    complete: bool = False
    pruned: int = 0
    errors: list[str] = []


class ImportStatusOut(BaseModel):
    lastImport: ImportRunOut | None
    doneToday: bool


class ImportDiffOut(BaseModel):
    """``unknown``: the ids whose posting the pool does not have yet."""

    unknown: list[str]
    known: int
    gone: int
    back: int


class ImportStoredOut(BaseModel):
    stored: int
    added: int
    duplicates: int
    reposts: int


class ImportFinishOut(BaseModel):
    run: ImportRunOut
    doneToday: bool


class PoolCountsOut(BaseModel):
    active: int
    duplicates: int
    reposts: int
    gone: int


class SourceCountsOut(BaseModel):
    """How far the postings of one source are; all zero for a source without postings."""

    listed: int = 0
    fetched: int = 0
    pending: int = 0
    failed: int = 0
    unscored: int = 0
    gone: int = 0
    total: int = 0


class SourceRunOut(BaseModel):
    at: str


class SourceStatusOut(BaseModel):
    """A job board: how its postings are collected and how far along they are."""

    name: str
    label: str
    collect: Literal["server", "pc"] | None
    steps: list[str]
    installed: bool
    counts: SourceCountsOut
    lastRun: SourceRunOut | None


class JobsearchStatusOut(BaseModel):
    lastImport: ImportRunOut | None
    doneToday: bool
    counts: PoolCountsOut
    runs: list[ImportRunOut]
    sources: list[SourceStatusOut]


class MatcherStatusOut(BaseModel):
    """Today's assessments against the daily quotas; all zero while the matcher is not set up."""

    configured: bool
    dailyLimit: int = 0
    dailyLimits: dict[str, int] = {}
    manualLimit: int = 0
    autoToday: int = 0
    autoBySource: dict[str, int] = {}
    samplesBySource: dict[str, int] = {}
    screenedBySource: dict[str, int] = {}
    screenLimits: dict[str, int] = {}
    sampleSlots: int = 0
    manualToday: int = 0
    queued: int = 0


class AssessQueuedOut(BaseModel):
    queued: bool
    position: int


class DiagnosisOut(BaseModel):
    """At which stage of the pipeline a posting got stuck."""

    stage: str = ""
    detail: str = ""


class DecisionOut(BaseModel):
    """The owner's answer to a posting (``decision`` null: withdrawn)."""

    decision: Literal["yes", "no"] | None
    reason: str = ""
    origin: Literal["recommended", "missed"]
    at: str
    diagnosis: DiagnosisOut | None
    verdict: Verdict | None


class DecisionSavedOut(BaseModel):
    decision: DecisionOut
    queued: bool


class FindingAnsweredOut(BaseModel):
    id: str
    status: Literal["accepted", "dismissed"]


class MapPostingOut(BaseModel):
    """A reachable posting for the map; ``lat``/``lon`` are null for remote ones."""

    key: str
    title: str
    company: str
    source: str
    firstSeen: str | None
    lat: float | None
    lon: float | None
    scenario: str | None
    rank: float
    minutes: float | None
    fit: int
    profile: str | None
    stage: Stage
    passed: bool


class MapOut(BaseModel):
    items: list[MapPostingOut]


class ProfileRefOut(BaseModel):
    slug: str
    title: str


class HomeOut(BaseModel):
    label: str
    lat: float
    lon: float


class ScenarioOut(BaseModel):
    """A living scenario: where it holds, what to negotiate, and how the owner ranks it."""

    key: str
    label: str
    kind: Literal["drive", "area", "remote"]
    rank: float
    area: str
    condition: str
    homeofficeDays: int
    how: str


class ScenarioReachOut(ScenarioOut):
    """With the online postings the scenario holds and how many of them pass the prefilter."""

    reach: int
    passed: int


class SourceRefOut(BaseModel):
    name: str
    label: str


class FitOptionsOut(BaseModel):
    profiles: list[ProfileRefOut]
    homes: list[HomeOut]
    scenarios: list[ScenarioReachOut]
    sources: list[SourceRefOut]


class _Filled(BaseModel):
    """A response whose fields are always in the answer: one the service left out is null (or
    its default) there, so the contract can name every field as present."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class LocationOut(_Filled):
    city: str = ""
    region: str = ""
    country: str = ""
    lat: float | None = None
    lon: float | None = None


class SalaryOut(BaseModel):
    """Minimum salary as published; ``unit`` is YEAR, MONTH or HOUR."""

    amount: float
    unit: str
    currency: str


class NearOut(_Filled):
    """A home in reach of a posting; ``minutes`` by car, one way (null: not fetched yet)."""

    label: str
    km: float
    lat: float | None = None
    lon: float | None = None
    minutes: float | None = None
    estimated: bool = False


class ProfileFitOut(_Filled):
    slug: str
    title: str
    fit: int
    skills: int
    title_match: int
    matched: list[str] = []


class FitOut(_Filled):
    """The prefilter's result for a posting (``lifeos.modules.career.prefilter.Fit``)."""

    fit: int
    profile: str | None
    profile_title: str | None
    profiles: list[ProfileFitOut] = []
    homes: list[NearOut] = []
    nearest: NearOut | None = None
    remote: bool = False
    passed: bool = False
    scenario: str | None = None
    scenario_label: str = ""
    homeoffice_days: int = 0
    minutes: float | None = None
    at: list[float] | None = None
    reach: bool = False
    penalty: float = 1.0
    pending: bool = False


class CommuteHomeOut(BaseModel):
    car: float | None
    estimated: bool


class CommuteOut(BaseModel):
    """Driving minutes per home in reach, those that count, and the factor on the ranking."""

    homes: dict[str, CommuteHomeOut]
    minutes: float | None
    factor: float


class AssessmentSummaryOut(_Filled):
    """What the AI said about a posting, in short (``stale``: the profiles changed since)."""

    recommendation: Verdict | None = None
    fit: int | None = None
    bestProfile: str | None = None
    summary: str = ""
    at: str | None = None
    kind: str | None = None  # auto | manual | sample
    stale: bool = False


class CardAssessmentOut(AssessmentSummaryOut):
    strengths: list[str] = []
    gaps: list[str] = []
    redFlags: list[str] = []
    homeOffice: str = ""
    error: str | None = None


class ProfileRatingOut(_Filled):
    slug: str = ""
    fit: int = 0
    reason: str = ""


class RequirementOut(_Filled):
    skill: str = ""
    importance: str = "should"  # must | should | nice
    group: str = ""


class AssessmentRecordOut(_Filled):
    """The stored assessment as the AI wrote it; older ones miss the later fields."""

    recommendation: Verdict
    fit: int
    best_profile: str = ""
    summary: str = ""
    profiles: list[ProfileRatingOut] = []
    strengths: list[str] = []
    gaps: list[str] = []
    red_flags: list[str] = []
    questions: list[str] = []
    company: str = ""
    missing_skills: list[str] = []
    requirements: list[RequirementOut] = []
    home_office: str = ""


class UsageOut(_Filled):
    eur: float = 0
    tokens: int = 0
    searches: int = 0
    listEur: float = 0


class AssessmentDetailOut(AssessmentSummaryOut):
    detail: AssessmentRecordOut | None = None
    research: str = ""
    error: str | None = None
    usage: UsageOut | None = None


class PostingRefOut(_Filled):
    """A posting as every list shows it. Dates are null until known; ``application`` is the
    ticket of the application once one was started."""

    key: str
    source: str
    sourceLabel: str
    id: str
    url: str
    title: str
    company: str = ""
    place: str = ""
    locations: list[LocationOut] = []
    salary: SalaryOut | None = None
    employment_type: list[str] = []
    skills: list[str] = []
    industry: str = ""
    date_posted: str | None = None
    valid_through: str | None = None
    firstSeen: str | None = None
    lastSeen: str | None = None
    goneAt: str | None = None
    duplicateOf: str | None = None
    repostOf: str | None = None
    application: str | None = None


class PostingRowOut(PostingRefOut):
    """A row of the catalogue: with the prefilter fit, the AI's verdict and the decision."""

    duplicateCount: int = 0
    fit: FitOut | None = None
    commute: CommuteOut | None = None
    assessment: AssessmentSummaryOut | None = None
    decision: DecisionOut | None = None


class PostingsPageOut(BaseModel):
    total: int
    offset: int
    items: list[PostingRowOut]


class CardOut(PostingRefOut):
    """A posting as the recommendations show it. ``missing``: the posting is gone for good and
    only what the decision remembers is left."""

    missing: bool = False
    queued: bool = False
    fit: FitOut | None = None
    commute: CommuteOut | None = None
    assessment: CardAssessmentOut | None = None
    decision: DecisionOut | None = None


class WishFindingOut(_Filled):
    """A wish the decisions suggest, waiting for the owner's answer."""

    id: str
    kind: str
    status: str
    at: str
    text: str = ""
    because: str = ""
    keys: list[str] = []


class RecommendationsOut(BaseModel):
    open: list[CardOut]
    yes: list[CardOut]
    picked: list[CardOut]
    no: list[CardOut]
    findings: list[WishFindingOut]
    wishesFile: str


def _text(value: object) -> object:
    """The trace columns ``detail`` and ``version`` may be NULL."""
    return "" if value is None else value


class ScreenOut(BaseModel):
    """The prescreen's score for a posting."""

    score: float
    note: str
    at: str | None


class TraceOut(BaseModel):
    """One step a posting took through the AI stages or the owner's review."""

    stage: str
    outcome: str
    score: float | None
    detail: Annotated[str, BeforeValidator(_text)]
    version: Annotated[str, BeforeValidator(_text)]
    at: str


class PostingDetailOut(PostingRefOut):
    """One posting in full, with everything the stages recorded about it."""

    description: str
    benefits: list[str]
    related: list[PostingRefOut]
    trace: list[TraceOut]
    facts: dict[str, Any]
    fit: FitOut | None = None
    commute: CommuteOut | None = None
    assessment: AssessmentDetailOut | None = None
    queued: bool = False
    diagnosis: DiagnosisOut | None = None
    screen: ScreenOut | None = None
    decision: DecisionOut | None = None


# -- dashboard ---------------------------------------------------------------------------
# Built by ``lifeos.modules.career.dashboard.build_dashboard``. Maps keyed by a source name,
# a column or a home label stay maps; everything with fixed keys is a model.


class StageCountsOut(BaseModel):
    """Online postings per stage of the funnel, plus the AI's other verdicts and the queue."""

    active: int
    reach: int
    passed: int
    screened: int
    assessed: int
    apply: int
    yes: int
    applied: int
    maybe: int
    no: int
    open: int


class VerdictCountsOut(BaseModel):
    apply: int
    maybe: int
    no: int


class SourceOpsOut(BaseModel):
    """How a job board is collected and what it used of today's quotas."""

    source: str
    collect: Literal["server", "pc"] | None
    lastRun: str | None
    pending: int
    unscored: int
    quota: int | None  # null: the boards share one quota
    used: int
    screenQuota: int
    screened: int
    sampleSlots: int
    samples: int


FunnelStage = Literal[
    "active", "reach", "passed", "screened", "assessed", "apply", "yes", "applied"
]


class FunnelOut(BaseModel):
    stages: list[FunnelStage]
    bySource: dict[str, StageCountsOut]
    total: StageCountsOut
    active: int
    reach: int
    passed: int
    assessed: int
    verdicts: VerdictCountsOut
    applied: int
    open: int
    daysLeft: int | None  # null: no daily limit
    matcher: MatcherStatusOut
    ops: list[SourceOpsOut]


class LearnCountsOut(BaseModel):
    """What became of the AI's recommendations: the owner's answers."""

    recommended: int
    yes: int
    no: int
    undecided: int


class LearnSourceOut(LearnCountsOut):
    picked: int
    yesRate: float | None  # null: nothing answered yet
    samples: int
    sampleApply: int
    sampleYes: int


class LearnWeekOut(BaseModel):
    week: str  # the Monday, ISO date
    bySource: dict[str, LearnCountsOut]
    picked: dict[str, int]  # by the stage the picked posting got stuck at


class PickedStageOut(BaseModel):
    stage: str
    count: int


class LearningOut(BaseModel):
    weeks: list[LearnWeekOut]
    bySource: dict[str, LearnSourceOut]
    picked: list[PickedStageOut]
    watch: int
    applied: int


class DemandSourceOut(BaseModel):
    good: int
    near: int


class DemandOut(BaseModel):
    """Good postings of one profile: how many, how near, and against the profile's weight."""

    slug: str
    title: str
    good: int
    near: int
    share: float
    weight: float
    newWeek: int
    newWeekBefore: int
    bySource: dict[str, DemandSourceOut]


class ScenarioFunnelOut(ScenarioReachOut):
    """Every online posting of a scenario, down the funnel."""

    assessed: int
    apply: int
    yes: int


class PlaceRowOut(BaseModel):
    slug: str
    title: str
    counts: dict[str, int]  # by column
    bySource: dict[str, dict[str, int]]  # column → source → count


class PlacesOut(BaseModel):
    columns: list[str]
    scenarios: list[ScenarioFunnelOut]
    rows: list[PlaceRowOut]
    commuteMedian: dict[str, float]  # home label → minutes; homes without a time are left out


class QualityPointOut(BaseModel):
    """One assessed posting: the prefilter's fit against the AI's."""

    key: str
    title: str
    prefilter: float
    ai: float | None
    recommendation: Verdict | None
    kind: str | None  # auto | manual | sample


class ProfileVerdictsOut(BaseModel):
    slug: str
    title: str
    counts: VerdictCountsOut


class QualityOut(BaseModel):
    assessed: int
    points: list[QualityPointOut]
    prefilterMean: float | None
    aiMean: float | None
    offset: float | None
    sameProfile: float | None
    hitRate: float
    byProfile: list[ProfileVerdictsOut]
    stale: int
    tokensMean: float | None
    listEurMean: float | None
    listEurTotal: float


class QualityAllOut(QualityOut):
    failed: int
    bySource: dict[str, QualityOut]


class DashboardOut(BaseModel):
    generatedAt: str
    goodFit: int
    sources: list[SourceRefOut]
    funnel: FunnelOut
    learning: LearningOut
    demand: list[DemandOut]
    places: PlacesOut
    quality: QualityAllOut | None  # null: nothing assessed yet


def build_router(
    store: JobStore,
    timezone: str,
    fit: Any | None = None,
    matcher: Any | None = None,
    commute: Any | None = None,
    decisions: Decisions | None = None,
    sources: list[Any] | None = None,
) -> APIRouter:
    """``fit`` (a :class:`lifeos.modules.career.prefilter.FitIndex`) adds the profile fit
    and the places to the rows and allows sorting and filtering by them; ``matcher`` (a
    :class:`lifeos.modules.career.matcher.Matcher`) adds the AI assessments; ``commute``
    (a :class:`lifeos.modules.career.commute.Commutes`) the commute times, which weigh the
    sorting softly; ``decisions`` the owner's answers."""
    router = APIRouter(prefix="/api/jobsearch", tags=["jobsearch"])
    tz = ZoneInfo(timezone)
    sources = sources if sources is not None else job_sources()
    decisions = decisions or Decisions(store.vault)

    def _source(value: str) -> str:
        if not SOURCE_PATTERN.match(value):
            raise HTTPException(400, "invalid source")
        return value

    def _key(source: str, posting_id: str) -> str:
        if not ID_PATTERN.match(posting_id):
            raise HTTPException(404, "posting not found")
        return f"{_source(source)}:{posting_id}"

    def _last_import() -> dict[str, Any] | None:
        runs = store.runs()
        return runs[0] if runs else None

    def _today_done() -> bool:
        today = datetime.now(tz).date()
        for run in store.runs():
            at = datetime.fromisoformat(run["at"]).astimezone(tz).date()
            if at == today and run.get("complete"):
                return True
        return False

    def _pass_mark(source: str) -> int:
        from lifeos.modules.career.prefilter import PASS_FIT

        plan = matcher.plan() if matcher is not None else None
        return plan.pass_mark(source) if plan else PASS_FIT

    def _pass_marks() -> Callable[[str], int]:
        """The pass mark per source with the agent file read once – for loops over many
        postings (``_pass_mark`` reads the file on every call)."""
        from lifeos.modules.career.prefilter import PASS_FIT

        plan = matcher.plan() if matcher is not None else None
        return lambda source: plan.pass_mark(source) if plan else PASS_FIT

    def _fresh() -> None:
        """Score what is due (a moment at most; the worker does the bulk)."""
        if fit is not None:
            fit.refresh(2.0)

    # -- importer (PC) ------------------------------------------------------------

    @router.get("/import/status")
    def import_status() -> ImportStatusOut:
        return ImportStatusOut.model_validate(
            {"lastImport": _last_import(), "doneToday": _today_done()}
        )

    @router.post("/import/diff")
    def import_diff(body: DiffRequest) -> ImportDiffOut:
        source = _source(body.source)
        if any(not ID_PATTERN.match(i) for i in body.ids):
            raise HTTPException(400, "invalid posting id")
        return ImportDiffOut.model_validate(store.diff(source, body.ids))

    @router.post("/import/postings")
    def import_postings(body: PostingsRequest) -> ImportStoredOut:
        return ImportStoredOut.model_validate(store.add(body.postings))

    @router.post("/import/finish")
    def import_finish(body: FinishRequest) -> ImportFinishOut:
        _source(body.source)
        record = store.finish(body.model_dump())
        if fit is not None:
            fit.warm()
        return ImportFinishOut.model_validate({"run": record, "doneToday": _today_done()})

    # -- web app ------------------------------------------------------------------

    def _sources_status() -> list[dict[str, Any]]:
        counts = store.source_counts()
        known = {s.name: s for s in sources}
        out = []
        for name in sorted(set(known) | set(counts), key=lambda n: (priority(f"{n}:"), n)):
            src = known.get(name)
            kind = "import" if src is None or src.collect == "pc" else "fetch"
            out.append({
                "name": name,
                "label": label_of(sources, name),
                "collect": getattr(src, "collect", None),
                "steps": list(getattr(src, "steps", ())),
                "installed": src is not None,
                "counts": counts.get(name, {}),
                "lastRun": store.last_run(name, kind),
            })  # fmt: skip
        return out

    @router.get("/status")
    def status() -> JobsearchStatusOut:
        return JobsearchStatusOut.model_validate({
            "lastImport": _last_import(),
            "doneToday": _today_done(),
            "counts": store.counts(),
            "runs": store.runs()[:10],
            "sources": _sources_status(),
        })  # fmt: skip

    @router.get("/postings")
    def postings(
        q: str = "",
        source: str | None = None,
        duplicates: bool = False,
        gone: bool = False,
        applied: bool = False,
        days: int | None = Query(default=None, ge=1),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=200),
        sort: str = Query(default="new", pattern="^(new|fit|match)$"),
        profile: str | None = None,
        scenario: str | None = None,
        reach: bool = False,
        passed: bool = False,
        recommended: bool = False,
        assessed: bool = False,
        verdict: str | None = Query(default=None, pattern="^(apply|maybe|no|none)$"),
    ) -> PostingsPageOut:
        """The catalogue: every posting of every source, newest first. ``q`` matches title,
        company, place and skills (all words must match). ``source`` keeps one source;
        ``profile`` the postings whose best profile it is; ``scenario`` those of that living
        scenario; ``reach`` the reachable ones, ``passed`` those that pass the
        prefilter. ``sort=fit``: best prefilter fit first; ``sort=match``: the AI
        recommendation first (apply, maybe, not assessed, no), then the fit – both within
        each source. ``verdict`` keeps one recommendation (``none`` = not assessed);
        ``recommended`` = apply, ``assessed`` = any."""
        needs_fit = sort in ("fit", "match") or profile or scenario or reach or passed
        if needs_fit:
            _fresh()
        where = ["p.posting IS NOT NULL"]
        args: list[Any] = []
        if not gone:
            where.append("p.gone_at IS NULL")
        if not duplicates:
            where.append("p.duplicate_of IS NULL")
        if source:
            where.append("p.source = ?")
            args.append(_source(source))
        if applied:
            where.append("p.application IS NOT NULL")
        if days:
            where.append("p.first_seen >= ?")
            args.append((datetime.now(UTC) - timedelta(days=days)).isoformat())
        if profile:
            where.append("p.fit_profile = ? AND p.fit > 0")
            args.append(profile)
        if reach or passed:
            where.append("p.reach = 1")
        if scenario:
            where.append("p.reach = 1 AND p.places LIKE ?")
            args.append(f"%{json.dumps(scenario, ensure_ascii=False)}%")
        if recommended or verdict == "apply":
            where.append("a.recommendation = 'apply'")
        elif verdict == "none":
            where.append("a.recommendation IS NULL")
        elif verdict:
            where.append("a.recommendation = ?")
            args.append(verdict)
        if assessed:
            where.append("a.recommendation IS NOT NULL")
        for word in q.lower().split():
            where.append(
                "lower(coalesce(p.title, '') || ' ' || coalesce(p.company, '') || ' ' "
                "|| coalesce(p.cities, '') || ' ' || coalesce(p.skills, '')) LIKE ?"
            )
            args.append(f"%{word}%")
        columns = ", ".join(f"p.{c.strip()}" for c in ENTRY_COLUMNS.split(","))
        rows = (
            store.db.connect()
            .execute(
                f"SELECT {columns}, p.fit, p.penalty, p.places, a.recommendation AS verdict, "  # noqa: S608
                "a.fit AS ai_fit FROM job_postings p LEFT JOIN job_assessments a "
                "ON a.source = p.source AND a.id = p.id WHERE " + " AND ".join(where),
                args,
            )
            .fetchall()
        )
        if passed:
            marks = {s: _pass_mark(s) for s in {r["source"] for r in rows}}
            rows = [r for r in rows if (r["fit"] or 0) >= marks[r["source"]]]

        def key_of(row: Any) -> str:
            return f"{row['source']}:{row['id']}"

        rows.sort(key=lambda r: (r["first_seen"], key_of(r)), reverse=True)
        if sort != "new" or profile:

            def value(row: Any) -> float:
                weight = row["penalty"] or 1.0  # the rank of the living scenario
                if sort == "match" and row["ai_fit"] is not None:
                    return row["ai_fit"] * weight
                return (row["fit"] or 0) * weight

            several = len({r["source"] for r in rows}) > 1

            def order(row: Any) -> tuple:
                group = priority(key_of(row)) if several else 0
                name = row["source"] if several else ""
                if sort == "match":
                    return (group, name, RANK.get(row["verdict"], 2), -value(row))
                return (group, name, -value(row))

            rows.sort(key=order)  # stable: newest first among equals
        page = rows[offset : offset + limit]
        keys = [key_of(r) for r in page]
        fits = fit.all(keys) if fit is not None else {}
        verdicts = matcher.summaries(keys) if matcher is not None else {}
        decided = decisions.latest()
        dupes = _duplicate_counts(keys)
        items = []
        for r, key in zip(page, keys, strict=True):
            posting = store.posting(key)
            if posting is None:
                continue
            row = _row(key, _entry(r), posting) | {"duplicateCount": dupes.get(key, 0)}
            row["sourceLabel"] = label_of(sources, r["source"])
            if key in fits:
                row["fit"] = asdict(fits[key])
                if commute is not None:
                    row["commute"] = commute.annotate(fits[key])
            if key in verdicts:
                row["assessment"] = verdicts[key]
            if key in decided:
                row["decision"] = _decision(decided[key])
            items.append(row)
        return PostingsPageOut.model_validate(
            {"total": len(rows), "offset": offset, "items": items}
        )

    def _duplicate_counts(keys: list[str]) -> dict[str, int]:
        out: dict[str, int] = {}
        conn = store.db.connect()
        for key in keys:
            n = conn.execute(
                "SELECT COUNT(*) FROM job_postings WHERE duplicate_of = ? AND gone_at IS NULL "
                "AND posting IS NOT NULL",
                (key,),
            ).fetchone()[0]
            if n:
                out[key] = n
        return out

    def _card(key: str, record: dict[str, Any] | None, decided: dict[str, Any] | None,
              current: str | None) -> dict[str, Any] | None:  # fmt: skip
        """A posting with its assessment and decision, for the recommendations."""
        entry = store.entry(key)
        posting = store.posting(key) if entry else None
        if posting is None or entry is None:
            if decided is None:
                return None
            source, posting_id = split_key(key)
            return {  # the posting is gone for good: what the decision remembers
                "key": key, "source": source, "id": posting_id,
                "title": decided.get("title") or "", "company": decided.get("company") or "",
                "url": decided.get("url") or "", "sourceLabel": label_of(sources, source),
                "goneAt": decided.get("at"), "decision": _decision(decided), "missing": True,
            }  # fmt: skip
        row = _row(key, entry, posting) | {"sourceLabel": label_of(sources, posting.source)}
        if fit is not None:
            found = fit.all([key]).get(key)
            if found:
                row["fit"] = asdict(found)
                if commute is not None:
                    row["commute"] = commute.annotate(found)
        if record:
            a = record.get("assessment") or {}
            row["assessment"] = {
                "recommendation": a.get("recommendation"), "fit": a.get("fit"),
                "bestProfile": a.get("best_profile"), "summary": a.get("summary", ""),
                "strengths": a.get("strengths", []), "gaps": a.get("gaps", []),
                "redFlags": a.get("red_flags", []), "homeOffice": a.get("home_office", ""),
                "at": record.get("at"), "kind": record.get("kind"),
                "stale": record.get("signature") != current, "error": record.get("error"),
            }  # fmt: skip
        if decided:
            row["decision"] = _decision(decided)
        if matcher is not None:
            row["queued"] = key in matcher.queue()
        return row

    @router.get("/recommendations")
    def recommendations() -> RecommendationsOut:
        """What the owner reviews: the open recommendations of the AI (apply, not decided
        yet), the watch list (yes, not applied yet), what was picked from the catalogue,
        and the latest no."""
        if matcher is None:
            raise HTTPException(503, "the AI matcher is not set up")
        records = matcher.load()
        decided = decisions.latest()
        current = matcher.signature()
        open_cards, watch, picked, declined = [], [], [], []
        for key, record in records.items():
            a = record.get("assessment") or {}
            if a.get("recommendation") != "apply" or key in decided:
                continue
            card = _card(key, record, None, current)
            if card and not card.get("goneAt") and not card.get("duplicateOf") \
                    and not card.get("application"):  # fmt: skip
                open_cards.append(card)
        for key, d in decided.items():
            card = _card(key, records.get(key), d, current)
            if card is None:
                continue
            if d.get("decision") == "no":
                declined.append(card)
            elif d.get("origin") == "missed":
                picked.append(card)
            else:
                watch.append(card)
        by_source = lambda c: (priority(c["key"]), c.get("source") or "")  # noqa: E731
        open_cards.sort(key=lambda c: (by_source(c), -(c["assessment"]["fit"] or 0)))
        newest = lambda c: c["decision"]["at"]  # noqa: E731
        return RecommendationsOut.model_validate({
            "open": open_cards,
            "yes": sorted(watch, key=newest, reverse=True),
            "picked": sorted(picked, key=newest, reverse=True),
            "no": sorted(declined, key=newest, reverse=True)[:30],
            "findings": _wish_findings(),
            "wishesFile": WISHES_FILE,
        })  # fmt: skip

    @router.post("/postings/{source}/{posting_id}/decision")
    def decide(source: str, posting_id: str, body: DecisionRequest) -> DecisionSavedOut:
        """The owner's answer. On a posting the AI recommended: yes or no. On any other
        posting only yes – "this would have fitted" –, which also asks the AI for an
        assessment and records at which stage the posting got stuck."""
        key = _key(source, posting_id)
        entry = store.entry(key)
        posting = store.posting(key) if entry else None
        if posting is None:
            raise HTTPException(404, "posting not found")
        if body.decision not in ("yes", "no", None):
            raise HTTPException(400, "decision must be yes, no or null")
        record = matcher.load([key]).get(key) if matcher is not None else None
        a = (record or {}).get("assessment") or {}
        previous = decisions.latest().get(key)
        recommended = a.get("recommendation") == "apply"
        origin = (previous or {}).get("origin") or ("recommended" if recommended else "missed")
        if body.decision == "no" and origin == "missed":
            raise HTTPException(400, "only a recommendation can be declined")
        new: dict[str, Any] = {
            "key": key, "source": posting.source, "title": posting.title,
            "company": posting.company, "url": posting.url, "decision": body.decision,
            "reason": body.reason, "origin": origin, "verdict": a.get("recommendation"),
            "profile": a.get("best_profile"),
        }  # fmt: skip
        queued = False
        if origin == "missed" and body.decision == "yes":
            if previous and previous.get("diagnosis"):
                new["diagnosis"] = previous["diagnosis"]
            elif matcher is not None:
                new["diagnosis"] = matcher.diagnose(key)
            if matcher is not None and (record is None or body.reason):
                matcher.enqueue(key)
                queued = True
        saved = decisions.add(new)
        version = matcher.version() if matcher is not None else ""
        store.trace(key, "review", body.decision or "withdrawn", a.get("fit"),
                    f"{origin}: {body.reason}", version, at=saved["at"])  # fmt: skip
        return DecisionSavedOut.model_validate({"decision": _decision(saved), "queued": queued})

    # -- wishes the decisions suggest -----------------------------------------------

    def _wish_findings() -> list[dict[str, Any]]:
        return [
            {"id": fid, **f}
            for fid, f in sorted(store.findings("wish").items(), key=lambda kv: kv[1]["at"])
            if f["status"] == "open"
        ]

    @router.post("/findings/{finding_id}")
    def finding(finding_id: str, body: FindingRequest) -> FindingAnsweredOut:
        """Accept a proposed wish (it is written into the wishes document) or dismiss it."""
        found = store.findings("wish").get(finding_id)
        if found is None:
            raise HTTPException(404, "finding not found")
        if body.status not in ("accepted", "dismissed"):
            raise HTTPException(400, "status must be accepted or dismissed")
        if body.status == "accepted" and found["status"] != "accepted":
            path = store.vault.resolve(WISHES_FILE)
            text = path.read_text(encoding="utf-8") if path.is_file() else "# Wishes\n"
            if LEARNED_HEADING not in text:
                text = text.rstrip("\n") + f"\n\n{LEARNED_HEADING}\n"
            day = datetime.now(tz).date().isoformat()
            text = text.rstrip("\n") + f"\n- {found['text']} ({day})\n"
            write_atomic(path, text)
            if decisions.committer:
                decisions.committer([WISHES_FILE], f"jobs: wish – {found['text']}"[:120])
        store.save_finding(finding_id, "wish", body.status)
        return FindingAnsweredOut(id=finding_id, status=body.status)

    # -- dashboard, matcher, options ----------------------------------------------------

    dashboard_cache: dict[str, Any] = {}  # value: DashboardOut, at: datetime

    @router.get("/dashboard")
    def dashboard(refresh: bool = False) -> DashboardOut:
        """Funnel, learning curve, AI quality, demand per profile and profile × place, all
        per source (cached 5 min)."""
        if fit is None:
            raise HTTPException(503, "the job profiles are not set up")
        from lifeos.modules.career.dashboard import build_dashboard

        now = datetime.now(UTC)
        cached = dashboard_cache.get("value")
        if refresh or not cached or now - dashboard_cache["at"] > timedelta(minutes=5):
            _fresh()
            built = build_dashboard(store, fit, matcher, commute, decisions=decisions,
                                    sources=sources, now=now, timezone=timezone)  # fmt: skip
            cached = DashboardOut.model_validate(built)
            dashboard_cache.update(value=cached, at=now)
        return cached

    @router.get("/matcher")
    def matcher_status() -> MatcherStatusOut:
        """Today's assessments against the daily quotas, and the queue."""
        if matcher is None:
            return MatcherStatusOut(configured=False)
        return MatcherStatusOut.model_validate(matcher.status())

    @router.post("/postings/{source}/{posting_id}/assess")
    def assess(source: str, posting_id: str) -> AssessQueuedOut:
        """Queue a posting for the AI matcher (the worker assesses it within minutes)."""
        if matcher is None:
            raise HTTPException(503, "the AI matcher is not set up")
        key = _key(source, posting_id)
        if store.entry(key) is None:
            raise HTTPException(404, "posting not found")
        return AssessQueuedOut.model_validate(matcher.enqueue(key))

    @router.get("/map")
    def postings_map(below: bool = False) -> MapOut:
        """The reachable online postings for the map, one slim row each: where the posting
        is (the location its living scenario holds for; none for remote ones), its scenario
        and how far it is in the process (``stage``). Without ``below`` only postings that
        pass the prefilter – and those further on, whatever their fit."""
        _fresh()
        rows = store.db.connect().execute(
            "SELECT p.source, p.id, p.title, p.company, p.first_seen, p.fit, p.fit_profile, "
            "p.penalty, p.fit_detail, p.application, a.recommendation AS verdict "
            "FROM job_postings p LEFT JOIN job_assessments a "
            "ON a.source = p.source AND a.id = p.id "
            "WHERE p.posting IS NOT NULL AND p.gone_at IS NULL AND p.duplicate_of IS NULL "
            "AND p.reach = 1 AND p.fit_detail IS NOT NULL"
        ).fetchall()  # fmt: skip
        decided = decisions.latest()
        mark_of = _pass_marks()
        items = []
        for r in rows:
            key = f"{r['source']}:{r['id']}"
            stage = stage_of(r["application"], (decided.get(key) or {}).get("decision"),
                             r["verdict"])  # fmt: skip
            mark = mark_of(r["source"])
            passed = (r["fit"] or 0) >= mark
            if not (below or passed or stage != "prefiltered"):
                continue
            detail = json.loads(r["fit_detail"])
            at = detail.get("at") or [None, None]
            items.append({
                "key": key, "title": r["title"] or "", "company": r["company"] or "",
                "source": r["source"], "firstSeen": r["first_seen"],
                "lat": at[0], "lon": at[1],
                "scenario": detail.get("scenario"), "rank": r["penalty"] or 1.0,
                "minutes": detail.get("minutes"), "fit": r["fit"] or 0,
                "profile": r["fit_profile"], "stage": stage, "passed": passed,
            })  # fmt: skip
        return MapOut.model_validate({"items": items})

    @router.get("/fit/options")
    def fit_options() -> FitOptionsOut:
        """The active profiles, the homes, the living scenarios (with how many online
        postings each holds and how many of them pass the prefilter) and the sources."""
        names = [{"name": s["name"], "label": s["label"]} for s in _sources_status()]
        if fit is None:
            return FitOptionsOut.model_validate(
                {"profiles": [], "homes": [], "scenarios": [], "sources": names}
            )
        counts: dict[str, dict[str, int]] = {}
        mark_of = _pass_marks()
        for r in store.rows(
            "source, places, fit", "gone_at IS NULL AND duplicate_of IS NULL AND reach = 1"
        ):
            mark = mark_of(r["source"])
            for key in json.loads(r["places"] or "[]"):
                c = counts.setdefault(key, {"reach": 0, "passed": 0})
                c["reach"] += 1
                c["passed"] += (r["fit"] or 0) >= mark
        return FitOptionsOut.model_validate({
            "profiles": fit.profiles(),
            "homes": [asdict(h) for h in fit.homes()],
            "scenarios": [s.public() | counts.get(s.key, {"reach": 0, "passed": 0})
                          for s in fit.scenarios()],
            "sources": names,
        })  # fmt: skip

    @router.get("/postings/{source}/{posting_id}")
    def posting(source: str, posting_id: str) -> PostingDetailOut:
        key = _key(source, posting_id)
        entry = store.entry(key)
        found = store.posting(key) if entry else None
        if found is None or entry is None:
            raise HTTPException(404, "posting not found")
        others = [
            _row(k, e, p) | {"sourceLabel": label_of(sources, split_key(k)[0])}
            for k in store.duplicates(key)
            if (e := store.entry(k)) is not None and (p := store.posting(k)) is not None
        ]
        extra: dict[str, Any] = {"sourceLabel": label_of(sources, found.source),
                                 "facts": store.facts(key)}  # fmt: skip
        if fit is not None:
            found_fit = fit.all([key]).get(key)
            if found_fit:
                extra["fit"] = asdict(found_fit)
                if commute is not None:
                    extra["commute"] = commute.annotate(found_fit)
        if matcher is not None:
            record = matcher.load([key]).get(key)
            if record:
                summary = matcher.summaries([key]).get(key, {})
                extra["assessment"] = summary | {
                    "detail": record.get("assessment"),
                    "research": record.get("research", ""),
                    "error": record.get("error"),
                    "usage": record.get("usage"),
                }
            extra["queued"] = key in matcher.queue()
            extra["diagnosis"] = matcher.diagnose(key)
        row = store.row(key) or {}
        if row.get("screen") is not None:
            extra["screen"] = {"score": row["screen"], "note": row.get("screen_note") or "",
                               "at": row.get("screen_at")}  # fmt: skip
        decided = decisions.latest().get(key)
        if decided:
            extra["decision"] = _decision(decided)
        return PostingDetailOut.model_validate(
            _row(key, entry, found)
            | extra
            | {
                "description": found.description,
                "benefits": found.benefits,
                "related": others,
                "trace": store.traces(key),
            }
        )

    return router


def _decision(record: dict[str, Any]) -> dict[str, Any]:
    return {k: record.get(k) for k in ("decision", "reason", "origin", "at", "diagnosis",
                                       "verdict")}  # fmt: skip


def _row(key: str, entry: dict[str, Any], posting: Posting) -> dict[str, Any]:
    data = posting.model_dump(mode="json", exclude={"description", "benefits"})
    return data | {
        "key": key,
        "place": posting.place(),
        "firstSeen": entry.get("firstSeen"),
        "lastSeen": entry.get("lastSeen"),
        "goneAt": entry.get("goneAt"),
        "duplicateOf": entry.get("duplicateOf"),
        "repostOf": entry.get("repostOf"),
        "application": entry.get("application"),
    }


def finding_id(text: str) -> str:
    return "wish:" + hashlib.sha256(text.casefold().encode("utf-8")).hexdigest()[:12]
