"""Referrals of the employment service: upload, list, start the application."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from lifeos.modules.ams.service import MAX_UPLOAD, AmsError, AmsService


class ReportedRequest(BaseModel):
    reported: bool


def build_router(service: AmsService) -> APIRouter:
    router = APIRouter(prefix="/api/ams", tags=["ams"])

    @router.get("/referrals")
    def referrals() -> dict[str, Any]:
        return service.list()

    @router.put("/referrals")
    async def upload(request: Request) -> dict[str, Any]:
        """The body is the PDF itself (``Content-Type: application/pdf``)."""
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_UPLOAD:
            raise AmsError("the file is too large", 413)
        return service.upload(await request.body())

    @router.get("/referrals/{rid}/pdf")
    def pdf(rid: str) -> Response:
        headers = {"Content-Disposition": "inline", "Cache-Control": "no-store"}
        return Response(service.pdf(rid), media_type="application/pdf", headers=headers)

    @router.post("/referrals/{rid}/apply")
    def apply(rid: str) -> dict[str, Any]:
        return service.apply(rid)

    @router.put("/referrals/{rid}/reported")
    def reported(rid: str, body: ReportedRequest) -> dict[str, Any]:
        return service.set_reported(rid, body.reported)

    @router.post("/referrals/{rid}/retry")
    def retry(rid: str) -> dict[str, Any]:
        return service.retry(rid)

    @router.delete("/referrals/{rid}", status_code=204)
    def delete(rid: str) -> Response:
        service.delete(rid)
        return Response(status_code=204)

    return router
