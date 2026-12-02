"""The media files of WhatsApp messages, linked from the notes (signed-in owner only)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from lifeos.connectors.whatsapp.sync import FILES_DIR
from lifeos.core.files import FileStore
from lifeos.core.vault import VaultPathError


def build_router(files: FileStore) -> APIRouter:
    router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

    @router.get("/file/{path:path}")
    def file(path: str) -> FileResponse:
        try:
            target = files.resolve(f"{FILES_DIR}/{path}")
        except VaultPathError as exc:
            raise HTTPException(404, "no such file") from exc
        if not target.is_file() or target.name.startswith("."):
            raise HTTPException(404, "no such file")
        return FileResponse(target)

    return router
