from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from lifeos.modules.knowledge.index import KnowledgeIndex
from lifeos.modules.knowledge.service import KnowledgeService


class SaveRequest(BaseModel):
    path: str
    content: str
    revision: str | None = None  # None = create new file


class DeleteRequest(BaseModel):
    path: str
    revision: str


class TreeNodeOut(BaseModel):
    """A folder or file of the knowledge tree; folders carry their children."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    path: str
    kind: Literal["dir", "file"]
    children: list[TreeNodeOut]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    content: str
    revision: str


class DocumentSaved(BaseModel):
    path: str
    revision: str


class DocumentDeleted(BaseModel):
    deleted: str


class SearchHitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    title: str
    snippet: str


class BacklinkOut(BaseModel):
    path: str
    title: str


def build_router(service: KnowledgeService, index: KnowledgeIndex) -> APIRouter:
    router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

    @router.get("/tree")
    def tree() -> TreeNodeOut:
        return TreeNodeOut.model_validate(service.tree())

    @router.get("/file")
    def read(path: str = Query(...)) -> DocumentOut:
        return DocumentOut.model_validate(service.read(path))

    @router.put("/file")
    def save(body: SaveRequest) -> DocumentSaved:
        revision = service.write(body.path, body.content, body.revision)
        return DocumentSaved(path=body.path, revision=revision)

    @router.post("/delete")
    def delete(body: DeleteRequest) -> DocumentDeleted:
        service.delete(body.path, body.revision)
        return DocumentDeleted(deleted=body.path)

    @router.get("/asset", response_class=FileResponse)
    def asset(path: str = Query(...)) -> FileResponse:
        return FileResponse(service.asset(path))

    @router.get("/search")
    def search(q: str = Query(..., min_length=1)) -> list[SearchHitOut]:
        return [SearchHitOut.model_validate(hit) for hit in index.search(q)]

    @router.get("/backlinks")
    def backlinks(path: str = Query(...)) -> list[BacklinkOut]:
        return [BacklinkOut(path=p, title=t) for p, t in index.backlinks(path)]

    return router
