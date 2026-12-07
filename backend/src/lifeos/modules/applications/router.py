"""Applications API: start an application from a posting (or a pasted one), list them."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Query
from pydantic import BaseModel, BeforeValidator

from lifeos.modules.applications.service import Applications, ManualPosting


class SheetRequest(BaseModel):
    sheet: str  # a sheet's slug, or "none"


class AddressRequest(BaseModel):
    address: str  # key of a sender address


class StartRequest(BaseModel):
    posting: str | None = None  # key of an imported posting, e.g. "devjobs:<id>"
    manual: ManualPosting | None = None


def _sent_sheet(value: object) -> object:
    """``sent.yaml`` names the sheet that went out as ``{slug, version}``; anything else is none."""
    if not isinstance(value, dict):
        return None
    sheet = cast("dict[str, object]", value)
    if not sheet.get("slug") or not isinstance(sheet.get("version"), int):
        return None
    return {"slug": str(sheet["slug"]), "version": sheet["version"]}


class SentSheetOut(BaseModel):
    slug: str
    version: int


class SentDocumentsOut(BaseModel):
    """What went out with a sent application, as far as the sheet is concerned."""

    sheet: Annotated[SentSheetOut | None, BeforeValidator(_sent_sheet)]


class ApplicationSheetOut(BaseModel):
    """Which project sheet goes out with an application."""

    folder: str
    sheet: str  # a slug or "none"
    options: list[str]
    sent: SentDocumentsOut | None  # set once the application was sent


class AddressOptionOut(BaseModel):
    key: str
    label: str
    street: str
    city: str


class ApplicationAddressOut(BaseModel):
    """Which sender address the documents of an application carry."""

    folder: str
    address: str  # key of the chosen address, "" when none are set up
    options: list[AddressOptionOut]
    sent: bool


class ApplicationStartedOut(BaseModel):
    """The ticket and the vault folder of a newly started application."""

    issue: int
    url: str
    folder: str


def build_router(service: Applications) -> APIRouter:
    router = APIRouter(prefix="/api/applications", tags=["applications"])

    @router.get("")
    def overview() -> dict:
        return {"missing": service.missing(), "items": service.list()}

    @router.post("")
    def start(body: StartRequest) -> ApplicationStartedOut:
        return ApplicationStartedOut.model_validate(service.start(body.posting, body.manual))

    @router.get("/sheet")
    def sheet(folder: str = Query(...)) -> ApplicationSheetOut:
        return ApplicationSheetOut.model_validate(service.project_sheet(folder))

    @router.put("/sheet")
    def set_sheet(body: SheetRequest, folder: str = Query(...)) -> ApplicationSheetOut:
        return ApplicationSheetOut.model_validate(service.set_project_sheet(folder, body.sheet))

    @router.get("/address")
    def address(folder: str = Query(...)) -> ApplicationAddressOut:
        return ApplicationAddressOut.model_validate(service.address(folder))

    @router.put("/address")
    def set_address(body: AddressRequest, folder: str = Query(...)) -> ApplicationAddressOut:
        return ApplicationAddressOut.model_validate(service.set_address(folder, body.address))

    return router
