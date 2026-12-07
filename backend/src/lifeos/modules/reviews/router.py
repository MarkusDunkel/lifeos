"""API of the review page: packages, their documents, the rendered view and feedback."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict

from lifeos.modules.reviews.package import PackageError
from lifeos.modules.reviews.service import ReviewService, ViewError
from lifeos.modules.workspaces.feedback import Region, Scope
from lifeos.modules.workspaces.router import RoundInfoOut, RoundOut, SealedOut


class PackageRef(BaseModel):
    path: str


class DocRef(PackageRef):
    doc: int


class RoundRef(DocRef):
    round: str


class RegionIn(BaseModel):
    page: int
    x: float
    y: float
    w: float
    h: float


class AddItem(RoundRef):
    start_line: int = 0  # unused for "rendered-region"
    end_line: int = 0
    scope: Scope
    feedback: str
    quote: str | None = None  # rendered text, or the text found in the region
    region: RegionIn | None = None  # "rendered-region": an area of the PDF view


class UpdateItem(RoundRef):
    id: str
    feedback: str


class DeleteItem(RoundRef):
    id: str


class PackageInfoOut(BaseModel):
    """One package in the list. A broken ``review.yaml`` is listed with ``error`` set."""

    # the service leaves keys out; the answer always carries them (null) and the contract says so
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    path: str
    title: str
    ticket: str | None = None  # "owner/repo#12"
    frozen: str | None = None  # date the package was frozen (e.g. an application sent)
    documents: int
    modified: str
    error: str | None = None


class ReviewDocumentOut(BaseModel):
    index: int
    label: str
    source: str  # vault path of the commented file
    exists: bool
    content: str
    sha256: str
    view: Literal["markdown", "pdf", "pdf-generated", "none"]
    rounds: list[RoundInfoOut]


class ReviewPackageOut(BaseModel):
    path: str
    title: str
    ticket: str | None
    frozen: str | None
    documents: list[ReviewDocumentOut]


class SentRoundOut(BaseModel):
    label: str
    source: str
    round: str


class SendResultOut(BaseModel):
    """What "Send feedback" posted: the ticket, its link and the sealed rounds."""

    ticket: str
    url: str | None
    comments: int
    rounds: list[SentRoundOut]


class OkOut(BaseModel):
    ok: bool


def build_router(service: ReviewService) -> APIRouter:
    router = APIRouter(prefix="/api/reviews", tags=["reviews"])

    def guarded[T](call: Callable[[], T]) -> T:
        try:
            return call()
        except PackageError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("")
    def packages() -> list[PackageInfoOut]:
        return [PackageInfoOut.model_validate(p) for p in service.list()]

    @router.get("/package")
    def package(path: str = Query(...)) -> ReviewPackageOut:
        return ReviewPackageOut.model_validate(guarded(lambda: service.package(path)))

    @router.get("/view")
    def view(path: str = Query(...), doc: int = Query(...)) -> Response:
        try:
            pdf = guarded(lambda: service.view(path, doc))
        except ViewError as exc:
            raise HTTPException(422, str(exc)) from exc
        headers = {"Content-Disposition": "inline", "Cache-Control": "no-store"}
        return Response(pdf, media_type="application/pdf", headers=headers)

    @router.get("/round")
    def get_round(
        path: str = Query(...), doc: int = Query(...), round: str = Query(...)
    ) -> RoundOut:
        return RoundOut.model_validate(guarded(lambda: service.round(path, doc, round)))

    @router.post("/rounds")
    def start(body: DocRef) -> RoundOut:
        return RoundOut.model_validate(guarded(lambda: service.start(body.path, body.doc)))

    @router.post("/rounds/items")
    def add_item(body: AddItem) -> RoundOut:
        return RoundOut.model_validate(guarded(lambda: service.add_item(
            body.path, body.doc, body.round, start_line=body.start_line,
            end_line=body.end_line, scope=body.scope, feedback=body.feedback, quote=body.quote,
            region=Region(**body.region.model_dump()) if body.region else None,
        )))  # fmt: skip

    @router.put("/rounds/items")
    def update_item(body: UpdateItem) -> RoundOut:
        return RoundOut.model_validate(guarded(lambda: service.update_item(
            body.path, body.doc, body.round, body.id, body.feedback,
        )))  # fmt: skip

    @router.post("/rounds/items/delete")
    def delete_item(body: DeleteItem) -> RoundOut:
        return RoundOut.model_validate(
            guarded(lambda: service.delete_item(body.path, body.doc, body.round, body.id))
        )

    @router.post("/rounds/seal")
    def seal(body: RoundRef) -> SealedOut:
        return SealedOut.model_validate(
            guarded(lambda: service.seal(body.path, body.doc, body.round))
        )

    @router.post("/send")
    def send(body: PackageRef) -> SendResultOut:
        return SendResultOut.model_validate(guarded(lambda: service.send(body.path)))

    @router.post("/rounds/discard")
    def discard(body: RoundRef) -> OkOut:
        guarded(lambda: service.discard(body.path, body.doc, body.round))
        return OkOut(ok=True)

    return router
