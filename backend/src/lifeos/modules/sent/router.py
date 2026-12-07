"""Sent applications API: the list, the download as a ZIP, the certificates file."""

from __future__ import annotations

from typing import Annotated, Any, Literal, cast
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, BeforeValidator

from lifeos.modules.sent.service import MAX_UPLOAD, SentError, SentService


def attachment(name: str) -> str:
    """``Content-Disposition`` for a download with a non-ASCII file name (RFC 5987)."""
    plain = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "'")
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"


class ModeRequest(BaseModel):
    mode: str


def _text(value: object) -> str:
    """``sent.yaml`` is edited by hand too: an unquoted date or number arrives as text."""
    return "" if value is None else str(value)


def _sheet(value: object) -> object:
    """The sheet that went out, or ``None`` when the record does not name one fully."""
    if not isinstance(value, dict):
        return None
    data = cast(dict[str, Any], value)
    slug, version = data.get("slug"), data.get("version")
    if not slug or not isinstance(version, int) or isinstance(version, bool):
        return None
    return {"slug": str(slug), "version": version}


Text = Annotated[str, BeforeValidator(_text)]
Mode = Literal["bundle", "single", "separate"]
Part = Literal["letter", "cv", "sheet", "certificates"]


class CertificatesOut(BaseModel):
    """The certificates file every application gets; the numbers are null while none is stored."""

    present: bool
    pages: int | None
    bytes: int | None
    sha: str | None
    modified: int | None  # seconds since the epoch


class SentSheetOut(BaseModel):
    slug: str
    version: int


class SentItemOut(BaseModel):
    """One sent application (a ``sent.yaml``) and what its download holds."""

    folder: str
    name: str
    sent: Text
    company: Text
    position: Text
    place: Text
    contact: Text
    salutation: Text
    language: Text
    ticket: Text
    posting_url: Text
    sheet: Annotated[SentSheetOut | None, BeforeValidator(_sheet)]
    parts: list[Part]  # the documents that are in the file store
    mode: Mode  # how this application's download is split
    certificates_current: bool  # none were kept when it was sent: today's file is added


class SentOverviewOut(BaseModel):
    items: list[SentItemOut]
    certificates: CertificatesOut
    modes: list[Mode]


class SentModeOut(BaseModel):
    folder: str
    mode: Mode


def _certificates(data: dict[str, Any]) -> CertificatesOut:
    empty = {"pages": None, "bytes": None, "sha": None, "modified": None}
    return CertificatesOut.model_validate({**empty, **data})


BINARY = {"type": "string", "format": "binary"}


def _file(media_type: str) -> dict[int | str, dict[str, Any]]:
    """The contract entry of a route that answers with a file."""
    return {200: {"description": "The file", "content": {media_type: {"schema": BINARY}}}}


PDF_BODY = {"requestBody": {"required": True, "content": {"application/pdf": {"schema": BINARY}}}}


def build_router(service: SentService) -> APIRouter:
    router = APIRouter(prefix="/api/sent", tags=["sent"])

    @router.get("")
    def overview() -> SentOverviewOut:
        data = service.list()
        return SentOverviewOut(
            items=[SentItemOut.model_validate(item) for item in data["items"]],
            certificates=_certificates(data["certificates"]),
            modes=data["modes"],
        )

    @router.get("/download", response_class=Response, responses=_file("application/zip"))
    def download(folder: str = Query(...), mode: str | None = Query(None)) -> Response:
        name, data = service.download(folder, mode)
        headers = {"Content-Disposition": attachment(name), "Cache-Control": "no-store"}
        return Response(data, media_type="application/zip", headers=headers)

    @router.put("/mode")
    def set_mode(body: ModeRequest, folder: str = Query(...)) -> SentModeOut:
        return SentModeOut.model_validate(service.set_mode(folder, body.mode))

    @router.get("/certificates", response_class=Response, responses=_file("application/pdf"))
    def certificates() -> Response:
        headers = {"Content-Disposition": "inline", "Cache-Control": "no-store"}
        return Response(service.certificates_pdf(), media_type="application/pdf", headers=headers)

    @router.put("/certificates", openapi_extra=PDF_BODY)
    async def upload(request: Request) -> CertificatesOut:
        """The body is the PDF itself (``Content-Type: application/pdf``)."""
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_UPLOAD:
            raise SentError("the file is too large", 413)
        return _certificates(service.set_certificates(await request.body()))

    return router
