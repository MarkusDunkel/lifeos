"""Applications API: start an application from a posting (or a pasted one), list them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from lifeos.modules.applications.candidates import CandidateError, Candidates
from lifeos.modules.applications.service import Applications, ManualPosting


class RatingRequest(BaseModel):
    candidate: str
    score: int = Field(ge=1, le=5)  # how far the writer's draft is the owner
    note: str = Field(default="", max_length=2000)


class ChoiceRequest(BaseModel):
    candidate: str
    margin: str  # "clear" or "close"
    reason: str = Field(default="", max_length=2000)


class OutcomeRequest(BaseModel):
    outcome: str | None = None  # invited, rejected, no_answer; None takes it back


class SheetRequest(BaseModel):
    sheet: str  # a sheet's slug, or "none"


class AddressRequest(BaseModel):
    address: str  # key of a sender address


class StartRequest(BaseModel):
    posting: str | None = None  # key of an imported posting, e.g. "devjobs:<id>"
    manual: ManualPosting | None = None


def build_router(service: Applications, candidates: Candidates | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/applications", tags=["applications"])
    found = candidates or Candidates(service.vault)

    def guarded[T](call: Callable[[], T]) -> T:
        try:
            return call()
        except CandidateError as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    @router.get("/candidates")
    def candidate_state(folder: str = Query(...)) -> dict[str, Any]:
        return guarded(lambda: found.state(folder))

    @router.get("/candidates/view")
    def candidate_view(
        folder: str = Query(...),
        candidate: str = Query(...),
        stage: str = Query(...),
        document: str = Query(...),
    ) -> Response:
        pdf = guarded(lambda: found.view(folder, candidate, stage, document))
        headers = {"Content-Disposition": "inline", "Cache-Control": "no-store"}
        return Response(pdf, media_type="application/pdf", headers=headers)

    @router.put("/candidates/rating")
    def rate(body: RatingRequest, folder: str = Query(...)) -> dict[str, Any]:
        return guarded(lambda: found.rate(folder, body.candidate, body.score, body.note))

    @router.put("/candidates/choice")
    def choose(body: ChoiceRequest, folder: str = Query(...)) -> dict[str, Any]:
        return guarded(lambda: found.choose(folder, body.candidate, body.margin, body.reason))

    @router.put("/outcome")
    def outcome(body: OutcomeRequest, folder: str = Query(...)) -> dict[str, Any]:
        return guarded(lambda: found.outcome(folder, body.outcome))

    @router.get("")
    def overview() -> dict:
        return {"missing": service.missing(), "items": service.list()}

    @router.post("")
    def start(body: StartRequest) -> dict:
        return service.start(body.posting, body.manual)

    @router.get("/sheet")
    def sheet(folder: str = Query(...)) -> dict:
        return service.project_sheet(folder)

    @router.put("/sheet")
    def set_sheet(body: SheetRequest, folder: str = Query(...)) -> dict:
        return service.set_project_sheet(folder, body.sheet)

    @router.get("/address")
    def address(folder: str = Query(...)) -> dict:
        return service.address(folder)

    @router.put("/address")
    def set_address(body: AddressRequest, folder: str = Query(...)) -> dict:
        return service.set_address(folder, body.address)

    return router
