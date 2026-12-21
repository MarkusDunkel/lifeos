"""Career API: the job profiles, their weights, the target curriculum, and the profile
loop – each profile against what the postings really ask for, with findings the owner
accepts or dismisses (:mod:`lifeos.modules.career.reality`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from lifeos.agents.comments import Texts
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.career import curriculum, reality
from lifeos.modules.career.dailypicks import picked_keys
from lifeos.modules.career.profiles import (
    OVERVIEW_FILE,
    PROFILE_FILE,
    PROFILES_DIR,
    CareerFiles,
)


class FindingRequest(BaseModel):
    id: str
    status: str  # open | accepted | dismissed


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

    def reality(self) -> dict:
        """Every active profile against the postings, with today's coverage recorded for
        the learning curve."""
        if self.jobs is None or self.matcher is None or self.decisions is None:
            raise HTTPException(503, "the job search is not set up")
        rows = self.jobs.rows(
            "source, id, fit_profile, skills",
            "gone_at IS NULL AND duplicate_of IS NULL AND reach = 1 AND fit >= ?",
            (reality.GOOD_FIT,),
        )
        # the strongest evidence: the postings the owner applied to himself (what the daily
        # picks started is not his choice); his yes of the former review stays as history
        automatic = picked_keys(self.vault)
        decided = {k: d for k, d in self.decisions.latest().items() if d.get("decision") == "yes"}
        for r in self.jobs.rows("source, id, title", "application IS NOT NULL"):
            if f"{r['source']}:{r['id']}" in automatic:
                continue
            decided[f"{r['source']}:{r['id']}"] = {"decision": "yes", "title": r["title"] or "",
                                                   "origin": "application"}  # fmt: skip
        records = self.matcher.load()
        titles = {k: e["title"] for k in {*records, *decided}
                  if (e := self.jobs.entry(k)) is not None}  # fmt: skip
        result = reality.analyse(self.vault, records, decided, rows,
                                 self.jobs.findings("profile"), titles)  # fmt: skip
        today = date.today().isoformat()
        for p in result["profiles"]:
            if p["coverage"] is not None:
                self.jobs.save_metric(today, "coverage", p["slug"], p["coverage"])
        history: dict[str, list[dict]] = {}
        for m in self.jobs.metrics("coverage"):
            history.setdefault(m["scope"], []).append({"day": m["day"], "value": m["value"]})
        for p in result["profiles"]:
            p["coverageHistory"] = history.get(p["slug"], [])[-60:]
        result["titles"] = titles
        result["skillNamesFile"] = reality.SKILL_NAMES_FILE
        return result

    def set_finding(self, finding_id: str, status: str) -> dict:
        if self.jobs is None:
            raise HTTPException(503, "the job search is not set up")
        if status not in ("open", "accepted", "dismissed") or not finding_id.startswith("profile:"):
            raise HTTPException(400, "invalid finding")
        self.jobs.save_finding(finding_id, "profile", status)
        return {"id": finding_id, "status": status}

    def send_findings(self, slug: str) -> dict:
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

    def overview(self) -> dict:
        result = self.curriculum()
        return {
            "profilesDir": PROFILES_DIR,
            "overviewFile": OVERVIEW_FILE,
            "overviewExists": bool(self.files.overview_text()),
            "profiles": [asdict(p) for p in result.profiles],
            "items": [asdict(i) for i in result.items],
            "warnings": result.warnings,
        }

    def refresh(self) -> dict:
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
    def overview() -> dict:
        return service.overview()

    @router.post("/curriculum/refresh")
    def refresh() -> dict:
        return service.refresh()

    @router.get("/reality")
    def reality_() -> dict:
        return service.reality()

    @router.post("/findings")
    def finding(body: FindingRequest) -> dict:
        return service.set_finding(body.id, body.status)

    @router.post("/profiles/{slug}/send")
    def send(slug: str) -> dict:
        return service.send_findings(slug)

    return router
