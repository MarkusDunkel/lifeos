"""Applications API: start an application from a posting (or a pasted one), list them."""

from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

from lifeos.modules.applications.service import Applications, ManualPosting


class SheetRequest(BaseModel):
    sheet: str  # a sheet's slug, or "none"


class AddressRequest(BaseModel):
    address: str  # key of a sender address


class StartRequest(BaseModel):
    posting: str | None = None  # key of an imported posting, e.g. "devjobs:<id>"
    manual: ManualPosting | None = None


def build_router(service: Applications) -> APIRouter:
    router = APIRouter(prefix="/api/applications", tags=["applications"])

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
