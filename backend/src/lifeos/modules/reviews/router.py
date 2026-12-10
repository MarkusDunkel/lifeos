"""API of the review page: packages, their documents, the rendered view and feedback."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from lifeos.modules.reviews.package import PackageError
from lifeos.modules.reviews.service import ReviewService, ViewError
from lifeos.modules.workspaces.feedback import Region, Scope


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


class EditText(DocRef):
    field: str  # the block's ``field`` from the package
    text: str
    note: str | None = None  # why (optional)
    base: str | None = None  # ``input_sha256`` of the document the page showed


class DeleteItem(RoundRef):
    id: str


def build_router(service: ReviewService) -> APIRouter:
    router = APIRouter(prefix="/api/reviews", tags=["reviews"])

    def guarded(call):
        try:
            return call()
        except PackageError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("")
    def packages() -> list[dict]:
        return service.list()

    @router.get("/package")
    def package(path: str = Query(...)) -> dict:
        return guarded(lambda: service.package(path))

    @router.get("/view")
    def view(path: str = Query(...), doc: int = Query(...)) -> Response:
        try:
            pdf = guarded(lambda: service.view(path, doc))
        except ViewError as exc:
            raise HTTPException(422, str(exc)) from exc
        headers = {"Content-Disposition": "inline", "Cache-Control": "no-store"}
        return Response(pdf, media_type="application/pdf", headers=headers)

    @router.get("/round")
    def get_round(path: str = Query(...), doc: int = Query(...), round: str = Query(...)) -> dict:
        return guarded(lambda: service.round(path, doc, round))

    @router.post("/rounds")
    def start(body: DocRef) -> dict:
        return guarded(lambda: service.start(body.path, body.doc))

    @router.post("/rounds/items")
    def add_item(body: AddItem) -> dict:
        return guarded(lambda: service.add_item(
            body.path, body.doc, body.round, start_line=body.start_line,
            end_line=body.end_line, scope=body.scope, feedback=body.feedback, quote=body.quote,
            region=Region(**body.region.model_dump()) if body.region else None,
        ))  # fmt: skip

    @router.put("/rounds/items")
    def update_item(body: UpdateItem) -> dict:
        return guarded(lambda: service.update_item(body.path, body.doc, body.round, body.id,
                                                   body.feedback))  # fmt: skip

    @router.post("/rounds/items/delete")
    def delete_item(body: DeleteItem) -> dict:
        return guarded(lambda: service.delete_item(body.path, body.doc, body.round, body.id))

    @router.put("/edit")
    def edit(body: EditText) -> dict[str, Any]:
        return guarded(lambda: service.edit(body.path, body.doc, body.field, body.text,
                                            note=body.note, base=body.base))  # fmt: skip

    @router.post("/rounds/seal")
    def seal(body: RoundRef) -> dict:
        return guarded(lambda: service.seal(body.path, body.doc, body.round))

    @router.post("/send")
    def send(body: PackageRef) -> dict:
        return guarded(lambda: service.send(body.path))

    @router.post("/rounds/discard")
    def discard(body: RoundRef) -> dict:
        guarded(lambda: service.discard(body.path, body.doc, body.round))
        return {"ok": True}

    return router
