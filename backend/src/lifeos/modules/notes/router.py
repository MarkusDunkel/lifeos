from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Path
from pydantic import BaseModel, BeforeValidator, ConfigDict

from lifeos.core.vault import NOTES
from lifeos.modules.notes.schema import SCHEMA_FILE, Kind, build_schema, load_overrides
from lifeos.modules.notes.store import NotesStore, Scalar

NOTE_ID = Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class CreateRequest(BaseModel):
    cells: dict[str, Any]


class UpdateRequest(BaseModel):
    cells: dict[str, Any]
    revision: str


class DeleteRequest(BaseModel):
    revision: str


def _scalar(value: object) -> object:
    """Cells are scalars; a hand-edited line with a nested value is shown as its JSON text."""
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return json.dumps(value, ensure_ascii=False)


class NoteOut(BaseModel):
    """One note as the API returns it (built from the store's `Note`)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    file: str
    order: float | None
    cells: dict[str, Annotated[Scalar, BeforeValidator(_scalar)]]
    revision: str


class FieldOut(BaseModel):
    """One column of the notes grid (built from the schema's `Field`)."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    kind: Kind
    options: list[str]
    readonly: bool
    hidden: bool


class NotesList(BaseModel):
    fields: list[FieldOut]
    notes: list[NoteOut]


class NoteDeleted(BaseModel):
    deleted: str


def build_router(store: NotesStore) -> APIRouter:
    router = APIRouter(prefix="/api/notes", tags=["notes"])

    @router.get("")
    def list_notes() -> NotesList:
        notes = store.list()
        overrides = load_overrides(store.vault.resolve(SCHEMA_FILE, zone=NOTES))
        return NotesList(
            fields=[FieldOut.model_validate(f) for f in build_schema(notes, overrides)],
            notes=[NoteOut.model_validate(n) for n in notes],
        )

    @router.post("")
    def create(body: CreateRequest) -> NoteOut:
        return NoteOut.model_validate(store.create(body.cells))

    @router.put("/{note_id}")
    def update(body: UpdateRequest, note_id: str = NOTE_ID) -> NoteOut:
        return NoteOut.model_validate(store.update(note_id, body.cells, body.revision))

    @router.post("/{note_id}/delete")
    def delete(body: DeleteRequest, note_id: str = NOTE_ID) -> NoteDeleted:
        store.delete(note_id, body.revision)
        return NoteDeleted(deleted=note_id)

    return router
