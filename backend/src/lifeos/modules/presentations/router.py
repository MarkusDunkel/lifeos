from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from lifeos.connectors.onedrive.auth import MicrosoftAuth, OneDriveError
from lifeos.connectors.onedrive.sync import PresentationsSync


class PresentationsSyncReportOut(BaseModel):
    """What a sync did. Reports stored by older versions may miss fields, hence the defaults."""

    model_config = ConfigDict(from_attributes=True)

    created: list[str] = []
    updated: list[str] = []
    renamed: list[str] = []
    deleted: list[str] = []
    unchanged: int = 0
    errors: list[str] = []
    synced_at: str = ""


class PresentationsStatusOut(BaseModel):
    configured: bool
    missing: list[str]
    connected: bool
    folder: str | None
    target: str
    presentations: int
    account: str | None
    last: PresentationsSyncReportOut | None


class DeviceCodeOut(BaseModel):
    """A started sign-in: the user enters ``user_code`` at ``verification_uri``."""

    user_code: str
    verification_uri: str
    interval: int
    expires_in: int


class ConnectPollOut(BaseModel):
    status: Literal["pending", "connected", "expired", "denied"]


class PresentationsDisconnectOut(BaseModel):
    status: Literal["disconnected"]


def build_router(
    sync: PresentationsSync, auth: MicrosoftAuth | None, missing: list[str]
) -> APIRouter:
    """``missing`` lists the settings still needed before OneDrive can be used."""
    router = APIRouter(prefix="/api/presentations", tags=["presentations"])

    def _auth() -> MicrosoftAuth:
        if auth is None:
            raise OneDriveError(f"OneDrive is not set up: set {', '.join(missing)}", 400)
        return auth

    @router.get("/status")
    def status() -> PresentationsStatusOut:
        return PresentationsStatusOut.model_validate(
            {
                "configured": not missing,
                "missing": missing,
                "connected": auth is not None and auth.connected,
                **sync.status(),
            }
        )

    @router.post("/connect")
    def connect() -> DeviceCodeOut:
        return DeviceCodeOut.model_validate(_auth().start())

    @router.post("/connect/poll")
    def poll() -> ConnectPollOut:
        return ConnectPollOut.model_validate({"status": _auth().poll()})

    @router.post("/disconnect")
    def disconnect() -> PresentationsDisconnectOut:
        _auth().disconnect()
        return PresentationsDisconnectOut(status="disconnected")

    @router.post("/sync")
    def run_sync() -> PresentationsSyncReportOut:
        return PresentationsSyncReportOut.model_validate(sync.sync())

    return router
