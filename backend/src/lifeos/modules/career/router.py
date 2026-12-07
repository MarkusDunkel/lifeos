"""Career API: the job profiles, their weights, the target curriculum, and the profile
loop – each profile against what the postings really ask for, with findings the owner
accepts or dismisses (:mod:`lifeos.modules.career.reality`)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from lifeos.agents.comments import Texts
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.career import curriculum, reality
from lifeos.modules.career.profiles import (
    OVERVIEW_FILE,
    PROFILE_FILE,
    PROFILES_DIR,
    CareerFiles,
)


class FindingRequest(BaseModel):
    id: str
    status: str  # open | accepted | dismissed


Share = Literal["core", "secondary", "edge"]
FindingStatus = Literal["open", "accepted", "sent", "dismissed"]


class SourceOut(BaseModel):
    """A profile that asks for a skill, and how much."""

    model_config = ConfigDict(from_attributes=True)

    slug: str
    title: str
    share: Share


class CurriculumItemOut(BaseModel):
    """One skill of the target curriculum (``curriculum.Item``)."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    name: str
    importance: float
    level: int | None
    priority: float
    bucket: Literal["now", "soon", "later", "covered"]
    sources: list[SourceOut]


class WeightedProfileOut(BaseModel):
    """A profile with its weight (``curriculum.WeightedProfile``)."""

    model_config = ConfigDict(from_attributes=True)

    slug: str
    title: str
    status: Literal["active", "paused", "draft", "dropped"]
    weight: float
    share: float
    skills: int
    problems: list[str]


class CareerOverviewOut(BaseModel):
    profilesDir: str
    overviewFile: str
    overviewExists: bool
    profiles: list[WeightedProfileOut]
    items: list[CurriculumItemOut]
    warnings: list[str]


class RefreshOut(BaseModel):
    written: bool


class TierOut(BaseModel):
    """How often the postings of one tier ask for a skill."""

    count: int
    must: int
    demand: float


class TiersOut(BaseModel):
    """A skill in the three sets of postings: the owner's yes, the AI's apply/maybe, the market."""

    yes: TierOut
    ai: TierOut
    market: TierOut


class EvidenceOut(BaseModel):
    """How many postings each set holds for a profile."""

    yes: int
    ai: int
    market: int


class RealitySkillOut(BaseModel):
    """One skill of a profile set against what the postings ask for."""

    key: str
    name: str
    share: Share | None
    tiers: TiersOut
    verdict: Literal["missing", "underrated", "overrated", "unused", "confirmed", "quiet", "none"]
    proposed: Share | None
    finding: str | None
    status: FindingStatus
    postings: list[str]


class CoveragePointOut(BaseModel):
    day: str
    value: float


class RealityProfileOut(BaseModel):
    slug: str
    title: str
    path: str
    evidence: EvidenceOut
    basis: Literal["yes", "ai"]
    hint: bool
    coverage: float | None
    coverageHistory: list[CoveragePointOut]
    skills: list[RealitySkillOut]
    open: int
    accepted: int


class ProfileWeightOut(BaseModel):
    """The weight of a profile next to where the yes decisions and AI ratings went."""

    slug: str
    title: str
    weight: float
    yes: int
    yesShare: float | None
    ai: int
    aiShare: float | None


class OutsidePostingOut(BaseModel):
    """A posting the owner said yes to that fits no profile well."""

    key: str
    title: str | None
    profile: str | None
    fit: float


class RealityOut(BaseModel):
    minPostings: int
    profiles: list[RealityProfileOut]
    weights: list[ProfileWeightOut]
    outside: list[OutsidePostingOut]
    waiting: int
    titles: dict[str, str]
    skillNamesFile: str


class FindingOut(BaseModel):
    id: str
    status: Literal["open", "accepted", "dismissed"]


class FindingsSentOut(BaseModel):
    sent: int
    ticket: str | None
    url: str | None


class CareerService:
    def __init__(self, vault: Vault, committer: Callable[[list[str], str], None] | None = None,
                 jobs: Any | None = None, matcher: Any | None = None,
                 decisions: Any | None = None, reviews: Any | None = None) -> None:  # fmt: skip
        self.vault = vault
        self.files = CareerFiles(vault)
        self.committer = committer
        self.jobs = jobs  # the pool (JobStore)
        self.matcher = matcher
        self.decisions = decisions
        self.reviews = reviews

    # -- the profile loop ---------------------------------------------------------------

    def reality(self) -> dict[str, Any]:
        """Every active profile against the postings, with today's coverage recorded for
        the learning curve."""
        if self.jobs is None or self.matcher is None or self.decisions is None:
            raise HTTPException(503, "the job search is not set up")
        rows = self.jobs.rows(
            "source, id, fit_profile, skills",
            "gone_at IS NULL AND duplicate_of IS NULL AND reach = 1 AND fit >= ?",
            (reality.GOOD_FIT,),
        )
        decided = self.decisions.latest()
        records = self.matcher.load()
        titles = {k: e["title"] for k in {*records, *decided}
                  if (e := self.jobs.entry(k)) is not None}  # fmt: skip
        result = reality.analyse(self.vault, records, decided, rows,
                                 self.jobs.findings("profile"), titles)  # fmt: skip
        today = date.today().isoformat()
        for p in result["profiles"]:
            if p["coverage"] is not None:
                self.jobs.save_metric(today, "coverage", p["slug"], p["coverage"])
        history: dict[str, list[dict[str, Any]]] = {}
        for m in self.jobs.metrics("coverage"):
            history.setdefault(m["scope"], []).append({"day": m["day"], "value": m["value"]})
        for p in result["profiles"]:
            p["coverageHistory"] = history.get(p["slug"], [])[-60:]
        result["titles"] = titles
        result["skillNamesFile"] = reality.SKILL_NAMES_FILE
        return result

    def set_finding(self, finding_id: str, status: str) -> dict[str, Any]:
        if self.jobs is None:
            raise HTTPException(503, "the job search is not set up")
        if status not in ("open", "accepted", "dismissed") or not finding_id.startswith("profile:"):
            raise HTTPException(400, "invalid finding")
        self.jobs.save_finding(finding_id, "profile", status)
        return {"id": finding_id, "status": status}

    def send_findings(self, slug: str) -> dict[str, Any]:
        """Send the accepted findings of a profile as one review round to its ticket (the
        profile designer reworks the profile when the ticket goes back to it)."""
        from lifeos.modules.workspaces.rounds import FeedbackError

        if self.reviews is None:
            raise HTTPException(503, "reviews are not set up")
        profile = next((p for p in self.reality()["profiles"] if p["slug"] == slug), None)
        if profile is None:
            raise HTTPException(404, "profile not found")
        accepted = [s for s in profile["skills"] if s["finding"] and s["status"] == "accepted"]
        if not accepted:
            raise HTTPException(400, "no accepted findings to send")
        path = profile["path"]
        postings = profile["evidence"][profile["basis"]]
        text = self.vault.resolve(f"{path}/{PROFILE_FILE}").read_text(encoding="utf-8")
        try:
            round_id = self.reviews.start(path, 0)["round"]
            try:
                for skill in accepted:
                    line = reality.skill_line(text, skill["name"])
                    self.reviews.add_item(
                        path,
                        0,
                        round_id,
                        start_line=line,
                        end_line=line,
                        scope="blocks",
                        feedback=reality.comment(skill, profile["basis"], postings),
                    )
                sent = self.reviews.send(path)
            except Exception:
                self.reviews.discard(path, 0, round_id)
                raise
        except FeedbackError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        for skill in accepted:
            self.jobs.save_finding(skill["finding"], "profile", "sent")
        return {"sent": len(accepted), "ticket": sent.get("ticket"), "url": sent.get("url")}

    def curriculum(self) -> curriculum.Curriculum:
        return curriculum.compute(self.files.profiles(), self.files.overview())

    def overview(self) -> CareerOverviewOut:
        result = self.curriculum()
        return CareerOverviewOut.model_validate(
            {
                "profilesDir": PROFILES_DIR,
                "overviewFile": OVERVIEW_FILE,
                "overviewExists": bool(self.files.overview_text()),
                "profiles": result.profiles,
                "items": result.items,
                "warnings": result.warnings,
            }
        )

    def refresh(self) -> dict[str, bool]:
        """Rewrite the generated curriculum block in ``Overview.md``."""
        text = self.files.overview_text()
        if not text:
            return {"written": False}
        texts = Texts.load(self.vault)
        block = curriculum.block(self.curriculum(), texts, date.today().isoformat())
        new = curriculum.with_block(text, block)
        if new != text:
            write_atomic(self.vault.resolve(OVERVIEW_FILE), new)
            if self.committer:
                self.committer([OVERVIEW_FILE], "career: curriculum recalculated")
        return {"written": new != text}


def build_router(service: CareerService) -> APIRouter:
    router = APIRouter(prefix="/api/career", tags=["career"])

    @router.get("/overview")
    def overview() -> CareerOverviewOut:
        return service.overview()

    @router.post("/curriculum/refresh")
    def refresh() -> RefreshOut:
        return RefreshOut.model_validate(service.refresh())

    @router.get("/reality")
    def reality_() -> RealityOut:
        return RealityOut.model_validate(service.reality())

    @router.post("/findings")
    def finding(body: FindingRequest) -> FindingOut:
        return FindingOut.model_validate(service.set_finding(body.id, body.status))

    @router.post("/profiles/{slug}/send")
    def send(slug: str) -> FindingsSentOut:
        return FindingsSentOut.model_validate(service.send_findings(slug))

    return router
