"""Project sheets API: list, PDFs (working copy or a version), publish, fork, default."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, cast

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, BeforeValidator, Field

from lifeos.modules.sheets.service import Sheets


class PublishRequest(BaseModel):
    note: str = Field(default="", max_length=300)


class ForkRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    slug: str = Field(default="", max_length=60)


def _text(value: object) -> str:
    """``sheet.yaml`` is edited by hand too: an unquoted date arrives as a date, not as text."""
    return "" if value is None else str(value)


def _origin(value: object) -> object:
    """``forked_from`` counts only as a mapping that names a sheet."""
    if not isinstance(value, dict):
        return None
    origin = cast("dict[str, object]", value)
    if not origin.get("slug"):
        return None
    version = origin.get("version")
    return {"slug": str(origin["slug"]), "version": version if isinstance(version, int) else None}


Text = Annotated[str, BeforeValidator(_text)]


class SheetUseOut(BaseModel):
    """A sent application that went out with a version of a sheet."""

    name: str
    company: Text
    sent: Text


class SheetVersionOut(BaseModel):
    """A published version of a sheet (an entry of ``versions`` in ``sheet.yaml``)."""

    n: int
    date: Text = ""
    note: Text | None = None
    sha: Text = ""
    used_by: list[SheetUseOut]


class SheetOriginOut(BaseModel):
    slug: str
    version: int | None


class SheetOut(BaseModel):
    """A project sheet as the API returns it (built from the service's dict)."""

    slug: str
    title: str
    focus: str
    default: bool
    forked_from: Annotated[SheetOriginOut | None, BeforeValidator(_origin)]
    versions: list[SheetVersionOut]
    latest: int | None
    changed: bool  # the working copy differs from the last version
    source_sha: str
    review: str  # the sheet's review package


def build_router(
    service: Sheets, used_by: Callable[[], dict[tuple[str, int], list[dict[str, Any]]]]
) -> APIRouter:
    """``used_by``: the sent applications per (sheet, version)."""
    router = APIRouter(prefix="/api/sheets", tags=["sheets"])

    def with_use(sheet: dict[str, Any]) -> SheetOut:
        use = used_by()
        versions = [
            {**version, "used_by": use.get((sheet["slug"], version["n"]), [])}
            for version in sheet["versions"]
        ]
        return SheetOut.model_validate({**sheet, "versions": versions})

    @router.get("")
    def sheets() -> list[SheetOut]:
        return [with_use(s) for s in service.list()]

    @router.get("/{slug}")
    def sheet(slug: str) -> SheetOut:
        return with_use(service.get(slug))

    @router.get(
        "/{slug}/pdf",
        response_class=Response,
        responses={200: {"content": {"application/pdf": {}}}},
    )
    def pdf(
        slug: str, version: int | None = Query(default=None, ge=1), download: bool = False
    ) -> Response:
        data = service.current_pdf(slug) if version is None else service.version_pdf(slug, version)
        name = f"{slug}-v{version}.pdf" if version else f"{slug}-draft.pdf"
        kind = "attachment" if download else "inline"
        headers = {"Content-Disposition": f'{kind}; filename="{name}"', "Cache-Control": "no-store"}
        return Response(data, media_type="application/pdf", headers=headers)

    @router.post("/{slug}/versions")
    def publish(slug: str, body: PublishRequest) -> SheetOut:
        return with_use(service.publish(slug, body.note))

    @router.post("/{slug}/fork")
    def fork(slug: str, body: ForkRequest) -> SheetOut:
        return with_use(service.fork(slug, body.title, body.slug))

    @router.post("/{slug}/default")
    def default(slug: str) -> SheetOut:
        return with_use(service.set_default(slug))

    return router
