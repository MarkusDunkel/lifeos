from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from lifeos.connectors.moodle.client import MoodleError
from lifeos.connectors.moodle.sync import MoodleAccess, MoodleSync


class ConnectRequest(BaseModel):
    username: str | None = None
    password: str | None = None
    token: str | None = None


class SelectRequest(BaseModel):
    ids: list[int]


class MoodleAccountOut(BaseModel):
    """The connected Moodle account. The access token never leaves the server."""

    url: str | None
    site: str | None
    user: str | None
    userid: int | None


class MoodleSyncReportOut(BaseModel):
    """What a sync did. Reports stored by older versions miss newer fields, hence the defaults."""

    model_config = ConfigDict(from_attributes=True)

    created: list[str] = []
    updated: list[str] = []
    renamed: list[str] = []
    deleted: list[str] = []
    unchanged: int = 0
    skipped: list[str] = []
    errors: list[str] = []
    courses: int = 0
    tasks: int = 0
    synced_at: str = ""


class MoodleStatusOut(MoodleAccountOut):
    configured: bool
    missing: list[str]
    connected: bool
    folder: str
    files: int
    selected: list[int] | None
    last: MoodleSyncReportOut | None


class MoodleCourseOut(BaseModel):
    id: int
    name: str
    shortname: str
    url: str
    in_progress: bool
    selected: bool


class MoodleDisconnectOut(BaseModel):
    status: Literal["disconnected"]


class MoodleSelectionOut(BaseModel):
    selected: list[int]


def _account(info: dict[str, Any], url: str | None) -> dict[str, Any]:
    """Every field of the account, also when nobody is connected (then ``info`` is empty)."""
    return {
        "url": url,
        "site": info.get("site"),
        "user": info.get("user"),
        "userid": info.get("userid"),
    }


def build_router(sync: MoodleSync, missing: list[str]) -> APIRouter:
    """``missing`` lists the settings still needed before Moodle can be used."""
    router = APIRouter(prefix="/api/moodle", tags=["moodle"])

    def _access() -> MoodleAccess:
        if sync.access is None:
            raise MoodleError(f"Moodle is not set up: set {', '.join(missing)}", 400)
        return sync.access

    @router.get("/status")
    def status() -> MoodleStatusOut:
        access = sync.access
        return MoodleStatusOut.model_validate(
            {
                "configured": not missing,
                "missing": missing,
                "connected": access is not None and access.connected,
                **_account(access.info() if access else {}, access.base_url if access else None),
                **sync.status(),
            }
        )

    @router.post("/connect")
    def connect(body: ConnectRequest) -> MoodleAccountOut:
        # The password is passed through to Moodle once and never stored or logged.
        access = _access()
        info = access.connect(body.username, body.password, body.token)
        return MoodleAccountOut.model_validate(_account(info, access.base_url))

    @router.post("/disconnect")
    def disconnect() -> MoodleDisconnectOut:
        _access().disconnect()
        return MoodleDisconnectOut(status="disconnected")

    @router.get("/courses")
    def courses() -> list[MoodleCourseOut]:
        return [MoodleCourseOut.model_validate(c) for c in sync.courses()]

    @router.put("/courses")
    def select(body: SelectRequest) -> MoodleSelectionOut:
        sync.select(body.ids)
        return MoodleSelectionOut(selected=body.ids)

    @router.post("/sync")
    def run_sync() -> MoodleSyncReportOut:
        return MoodleSyncReportOut.model_validate(sync.sync())

    return router
