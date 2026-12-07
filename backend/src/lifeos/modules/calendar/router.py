"""Calendars: Google sign-in, choice of input calendars, mirror sync."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict

from lifeos.connectors.google.auth import GoogleAuth, GoogleError
from lifeos.connectors.google.sync import CalendarSync

CALLBACK = "/api/calendar/google/callback"
RETURN_TO = "/plan"


class CalendarInput(BaseModel):
    id: str
    label: str = ""


class InputsBody(BaseModel):
    inputs: list[CalendarInput]


def _text(value: object) -> object:
    """Hand-edited front matter and stored events can hold numbers or dates where text is meant."""
    return value if value is None or isinstance(value, str) else str(value)


Text = Annotated[str, BeforeValidator(_text)]


class CalendarInputOut(BaseModel):
    id: str
    label: str


class ThreadTextsOut(BaseModel):
    """Wording of the day threads (``thread:`` in Calendars.md, else the defaults)."""

    title: str
    separator: str
    hint: str


class CalendarConfigOut(BaseModel):
    target: Text | None
    inputs: list[CalendarInputOut]
    thread: ThreadTextsOut


class CalendarSyncReportOut(BaseModel):
    """What a sync did. Reports stored by older versions may miss fields, hence the defaults."""

    model_config = ConfigDict(from_attributes=True)

    at: str = ""
    inputs: int = 0
    events: int = 0
    created: int = 0
    updated: int = 0
    deleted: int = 0
    manual: int = 0
    errors: list[str] = []


class CalendarStatusOut(CalendarConfigOut):
    configured: bool
    missing: list[str]
    connected: bool
    account: str | None
    last: CalendarSyncReportOut | None


class GoogleConnectOut(BaseModel):
    url: str


class GoogleDisconnectOut(BaseModel):
    status: Literal["disconnected"]


class GoogleCalendarOut(BaseModel):
    id: str
    name: str
    primary: bool
    color: str | None
    input: bool
    label: str | None
    target: bool


class CalendarEventOut(BaseModel):
    """One collected event. Stores written by older versions may miss fields, hence the defaults."""

    key: str = ""
    id: str = ""
    calendar_id: str = ""
    calendar: str = ""
    title: str = ""
    start: Text = ""
    end: Text = ""
    all_day: bool = False
    busy: bool = True
    location: str = ""
    description: str = ""
    kind: str = ""
    lifeos_id: str = ""
    hash: str = ""


class CalendarThreadOut(BaseModel):
    date: str
    id: str = ""
    owner: str = ""
    planner: str = ""


class CalendarWindowOut(BaseModel):
    start: str
    end: str


class CalendarStoreOut(BaseModel):
    """The local copy of the last sync; before the first sync everything is empty."""

    synced_at: str | None = None
    window: CalendarWindowOut | None = None
    target: Text | None = None
    events: list[CalendarEventOut] = []
    manual: list[CalendarEventOut] = []
    plans: list[CalendarEventOut] = []
    threads: list[CalendarThreadOut] = []


def build_router(
    sync: CalendarSync, auth: GoogleAuth | None, missing: list[str], public_url: str = ""
) -> APIRouter:
    """``missing`` lists the settings still needed before Google can be used."""
    router = APIRouter(prefix="/api/calendar", tags=["calendar"])

    def _auth() -> GoogleAuth:
        if auth is None:
            raise GoogleError(f"Google Calendar is not set up: set {', '.join(missing)}", 400)
        return auth

    def _redirect_uri(request: Request) -> str:
        base = public_url.rstrip("/") or str(request.base_url).rstrip("/")
        return base + CALLBACK

    @router.get("/status")
    def status() -> CalendarStatusOut:
        return CalendarStatusOut.model_validate(
            {
                "configured": not missing,
                "missing": missing,
                "connected": auth is not None and auth.connected,
                "account": auth.account() if auth else None,
                **sync.config(),
                "last": sync.last_report(),
            }
        )

    @router.post("/google/connect")
    def connect(request: Request) -> GoogleConnectOut:
        return GoogleConnectOut(url=_auth().authorize_url(_redirect_uri(request)))

    @router.get(CALLBACK.removeprefix("/api/calendar"), include_in_schema=False)
    def callback(code: str = "", state: str = "", error: str = "") -> RedirectResponse:
        query: dict[str, str] = {"tab": "calendars"}
        if error:
            query["google"] = f"error: {error}"
        else:
            try:
                _auth().complete(code, state)
                query["google"] = "connected"
                sync.sync()  # create the target right away
            except GoogleError as exc:
                query["google"] = f"error: {exc}"
        return RedirectResponse(f"{RETURN_TO}?{urlencode(query)}", status_code=303)

    @router.post("/google/disconnect")
    def disconnect() -> GoogleDisconnectOut:
        _auth().disconnect()
        return GoogleDisconnectOut(status="disconnected")

    @router.get("/calendars")
    def calendars() -> list[GoogleCalendarOut]:
        _auth()
        return [GoogleCalendarOut.model_validate(c) for c in sync.calendars()]

    @router.put("/inputs")
    def set_inputs(body: InputsBody) -> CalendarConfigOut:
        return CalendarConfigOut.model_validate(
            sync.set_inputs([i.model_dump() for i in body.inputs])
        )

    @router.post("/sync")
    def run_sync() -> CalendarSyncReportOut:
        _auth()
        return CalendarSyncReportOut.model_validate(sync.sync())

    @router.get("/events")
    def events() -> CalendarStoreOut:
        return CalendarStoreOut.model_validate(sync.store())

    return router
