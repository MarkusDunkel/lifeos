from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from lifeos.modules.workspaces.feedback import Scope
from lifeos.modules.workspaces.service import WorkspaceService


class RoundRef(BaseModel):
    name: str
    round: str


class AddItem(RoundRef):
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    scope: Literal["blocks", "rendered-text"]
    feedback: str
    quote: str | None = None  # rendered text; for "blocks" the server takes the source lines


class UpdateItem(RoundRef):
    id: str
    feedback: str


class DeleteItem(RoundRef):
    id: str


class StartRound(BaseModel):
    name: str


class RoundInfoOut(BaseModel):
    """One feedback round in the list of a document."""

    model_config = ConfigDict(from_attributes=True)

    round: str
    state: str  # "draft" | "sealed"; text, so a hand-edited file cannot fail the list
    items: int
    created_at: str
    sealed_at: str | None
    stale: bool
    editable: bool


class ReportInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    name: str
    title: str
    modified: str
    archived: bool
    changelog: str | None
    rounds: list[RoundInfoOut]


class ReportListOut(BaseModel):
    open: list[ReportInfoOut]
    archived: list[ReportInfoOut]


class ReportDocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    content: str
    sha256: str
    archived: bool
    changelog: str | None
    rounds: list[RoundInfoOut]


class RegionOut(BaseModel):
    """An area of the rendered view: page (1-based) and a rectangle in percent of the page."""

    page: int
    x: float
    y: float
    w: float
    h: float


class FeedbackItemOut(BaseModel):
    id: str
    start_line: int
    end_line: int
    scope: Scope
    quote: str
    feedback: str
    target: str
    region: RegionOut | None  # only for "rendered-region"


class RoundOut(BaseModel):
    """A feedback round with its items (workspace reports and review packages share it)."""

    round: str
    source: str
    source_sha256: str
    state: str  # "draft" | "sealed"
    created_at: str
    next_id: str
    sealed_at: str | None
    items: list[FeedbackItemOut]
    extra: dict[str, Any]  # other frontmatter keys of the round file, kept as they are
    stale: bool
    editable: bool


class SealedOut(RoundOut):
    feedbackFile: str
    prompt: str


class DiscardedOut(BaseModel):
    discarded: str


def build_router(service: WorkspaceService) -> APIRouter:
    router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])

    @router.get("")
    def list_reports() -> ReportListOut:
        return ReportListOut.model_validate(service.list())

    @router.get("/file")
    def read(path: str = Query(...)) -> ReportDocOut:
        return ReportDocOut.model_validate(service.read(path))

    @router.get("/round")
    def get_round(name: str = Query(...), round: str = Query(...)) -> RoundOut:
        return RoundOut.model_validate(service.round(name, round))

    @router.post("/rounds")
    def start(body: StartRound) -> RoundOut:
        return RoundOut.model_validate(service.start(body.name))

    @router.post("/rounds/items")
    def add_item(body: AddItem) -> RoundOut:
        return RoundOut.model_validate(
            service.add_item(
                body.name,
                body.round,
                start_line=body.start_line,
                end_line=body.end_line,
                scope=body.scope,
                feedback=body.feedback,
                quote=body.quote,
            )
        )

    @router.put("/rounds/items")
    def update_item(body: UpdateItem) -> RoundOut:
        return RoundOut.model_validate(
            service.update_item(body.name, body.round, body.id, body.feedback)
        )

    @router.post("/rounds/items/delete")
    def delete_item(body: DeleteItem) -> RoundOut:
        return RoundOut.model_validate(service.delete_item(body.name, body.round, body.id))

    @router.post("/rounds/seal")
    def seal(body: RoundRef) -> SealedOut:
        return SealedOut.model_validate(service.seal(body.name, body.round))

    @router.post("/rounds/discard")
    def discard(body: RoundRef) -> DiscardedOut:
        service.discard(body.name, body.round)
        return DiscardedOut(discarded=body.round)

    return router
