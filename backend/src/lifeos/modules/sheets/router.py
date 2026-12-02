"""Project sheets API: list, PDFs (working copy or a version), publish, fork, default."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from lifeos.modules.sheets.service import Sheets


class PublishRequest(BaseModel):
    note: str = Field(default="", max_length=300)


class ForkRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    slug: str = Field(default="", max_length=60)


def build_router(
    service: Sheets, used_by: Callable[[], dict[tuple[str, int], list[dict[str, Any]]]]
) -> APIRouter:
    """``used_by``: the sent applications per (sheet, version)."""
    router = APIRouter(prefix="/api/sheets", tags=["sheets"])

    def with_use(sheet: dict[str, Any]) -> dict[str, Any]:
        use = used_by()
        for version in sheet["versions"]:
            version["used_by"] = use.get((sheet["slug"], version["n"]), [])
        return sheet

    @router.get("")
    def sheets() -> list[dict]:
        return [with_use(s) for s in service.list()]

    @router.get("/{slug}")
    def sheet(slug: str) -> dict:
        return with_use(service.get(slug))

    @router.get("/{slug}/pdf")
    def pdf(
        slug: str, version: int | None = Query(default=None, ge=1), download: bool = False
    ) -> Response:
        data = service.current_pdf(slug) if version is None else service.version_pdf(slug, version)
        name = f"{slug}-v{version}.pdf" if version else f"{slug}-draft.pdf"
        kind = "attachment" if download else "inline"
        headers = {"Content-Disposition": f'{kind}; filename="{name}"', "Cache-Control": "no-store"}
        return Response(data, media_type="application/pdf", headers=headers)

    @router.post("/{slug}/versions")
    def publish(slug: str, body: PublishRequest) -> dict:
        return with_use(service.publish(slug, body.note))

    @router.post("/{slug}/fork")
    def fork(slug: str, body: ForkRequest) -> dict:
        return with_use(service.fork(slug, body.title, body.slug))

    @router.post("/{slug}/default")
    def default(slug: str) -> dict:
        return with_use(service.set_default(slug))

    return router
