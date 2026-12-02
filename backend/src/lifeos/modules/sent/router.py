"""Sent applications API: the list, the download as a ZIP, the certificates file."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel

from lifeos.modules.sent.service import MAX_UPLOAD, SentError, SentService


def attachment(name: str) -> str:
    """``Content-Disposition`` for a download with a non-ASCII file name (RFC 5987)."""
    plain = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "'")
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"


class ModeRequest(BaseModel):
    mode: str


def build_router(service: SentService) -> APIRouter:
    router = APIRouter(prefix="/api/sent", tags=["sent"])

    @router.get("")
    def overview() -> dict:
        return service.list()

    @router.get("/download")
    def download(folder: str = Query(...), mode: str | None = Query(None)) -> Response:
        name, data = service.download(folder, mode)
        headers = {"Content-Disposition": attachment(name), "Cache-Control": "no-store"}
        return Response(data, media_type="application/zip", headers=headers)

    @router.put("/mode")
    def set_mode(body: ModeRequest, folder: str = Query(...)) -> dict:
        return service.set_mode(folder, body.mode)

    @router.get("/certificates")
    def certificates() -> Response:
        headers = {"Content-Disposition": "inline", "Cache-Control": "no-store"}
        return Response(service.certificates_pdf(), media_type="application/pdf", headers=headers)

    @router.put("/certificates")
    async def upload(request: Request) -> dict:
        """The body is the PDF itself (``Content-Type: application/pdf``)."""
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_UPLOAD:
            raise SentError("the file is too large", 413)
        return service.set_certificates(await request.body())

    return router
