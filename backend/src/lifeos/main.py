"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from lifeos import __version__
from lifeos.agents import billing
from lifeos.agents.admin import AgentAdmin
from lifeos.agents.router import build_router as agents_router
from lifeos.agents.workflows import billing_plan
from lifeos.connectors.github.client import GitHubClient, GitHubError
from lifeos.connectors.google.auth import GoogleError
from lifeos.connectors.google.setup import build_calendar
from lifeos.connectors.moodle.client import MoodleError
from lifeos.connectors.moodle.setup import build_moodle
from lifeos.connectors.onedrive.auth import MicrosoftAuth, OneDriveError
from lifeos.connectors.onedrive.client import GraphClient
from lifeos.connectors.onedrive.sync import PresentationsSync
from lifeos.connectors.whatsapp.router import build_router as whatsapp_router
from lifeos.core import auth, tokens
from lifeos.core.config import Settings, get_settings
from lifeos.core.db import Database
from lifeos.core.files import FileStore
from lifeos.core.git_sync import background_committer, git_sync_for
from lifeos.core.vault import RevisionConflict, Vault, VaultPathError
from lifeos.mcp_server.http import mount_mcp
from lifeos.mcp_server.server import build_mcp
from lifeos.mcp_server.talk import build_talk_mcp
from lifeos.modules.ams.router import build_router as ams_router
from lifeos.modules.ams.service import AmsError, AmsService
from lifeos.modules.applications.candidates import Candidates
from lifeos.modules.applications.router import build_router as applications_router
from lifeos.modules.applications.service import ApplicationError, Applications
from lifeos.modules.calendar.router import build_router as calendar_router
from lifeos.modules.career.commute import Commutes
from lifeos.modules.career.matcher import Matcher
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.router import CareerService
from lifeos.modules.career.router import build_router as career_router
from lifeos.modules.control.router import build_router as control_router
from lifeos.modules.control.service import Control
from lifeos.modules.jobsearch.decisions import Decisions
from lifeos.modules.jobsearch.geo import Geocoder
from lifeos.modules.jobsearch.router import build_router as jobsearch_router
from lifeos.modules.jobsearch.source import job_sources
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.knowledge.index import KnowledgeIndex
from lifeos.modules.knowledge.router import build_router as knowledge_router
from lifeos.modules.knowledge.service import KnowledgeService
from lifeos.modules.moodle.router import build_router as moodle_router
from lifeos.modules.notes.router import build_router as notes_router
from lifeos.modules.notes.store import NotesStore
from lifeos.modules.planning.router import build_router as planning_router
from lifeos.modules.planning.setup import build_planner
from lifeos.modules.presentations.router import build_router as presentations_router
from lifeos.modules.reviews.router import build_router as reviews_router
from lifeos.modules.reviews.service import ReviewService
from lifeos.modules.room.applications import ApplicationRoom
from lifeos.modules.room.definitions import Definitions
from lifeos.modules.room.router import build_router as room_router
from lifeos.modules.room.service import Room, RoomError
from lifeos.modules.room.store import RoomStore
from lifeos.modules.sent.router import build_router as sent_router
from lifeos.modules.sent.service import SentError, SentService, used_sheets
from lifeos.modules.sheets.router import build_router as sheets_router
from lifeos.modules.sheets.service import SheetError, Sheets
from lifeos.modules.study.router import build_router as study_router
from lifeos.modules.study.service import StudyService
from lifeos.modules.talk.lookup import TalkService
from lifeos.modules.talk.store import TalkStore
from lifeos.modules.vault_sync.router import build_router as vault_sync_router
from lifeos.modules.workspaces.router import build_router as workspaces_router
from lifeos.modules.workspaces.service import FeedbackError, WorkspaceService


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    vault = Vault.open(settings.vault_root)
    git = git_sync_for(settings)
    study = StudyService(vault, settings.timezone, committer=background_committer(git))
    mcp = None
    if settings.mcp_path_token:
        from lifeos.connectors.teamsmail.setup import gmail_factory

        def mail():  # looked up per call: works as soon as Google is (re)connected
            factory = gmail_factory(settings)
            return factory() if factory else None

        mcp = build_mcp(study, mail)
    talk_mcp = None
    if settings.talk_path_token:
        talks = TalkStore(vault, settings.timezone, committer=background_committer(git))
        talk_mcp = build_talk_mcp(TalkService(vault, talks), study)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        # Study sessions live in this process: end idle ones (with their commit) regularly.
        closer = asyncio.create_task(_close_idle_sessions(study))
        # Deadlines of the control room are checked here, not in the worker: a long agent
        # run blocks the worker for many minutes, and a missed deadline must turn red anyway.
        sweeper = asyncio.create_task(_sweep_room(room_holder))
        try:
            async with contextlib.AsyncExitStack() as stack:
                for server in (mcp, talk_mcp):
                    if server is not None:
                        await stack.enter_async_context(server.session_manager.run())
                yield
        finally:
            closer.cancel()
            sweeper.cancel()

    # model calls the web app makes were started by the owner (a click, a chat message)
    tokens.configure(settings.state_dir, "web", tokens.SEMI)
    billing.configure(settings.state_dir, billing_plan(settings))
    room_holder: list[ApplicationRoom] = []  # filled below; the lifespan reads it
    app = FastAPI(title="LifeOS", version=__version__, lifespan=lifespan)
    app.add_middleware(auth.AuthMiddleware, settings=settings)

    @app.exception_handler(VaultPathError)
    async def _bad_path(_: Request, exc: VaultPathError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(FileNotFoundError)
    async def _not_found(_: Request, exc: FileNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": f"not found: {exc}"}, status_code=404)

    @app.exception_handler(RevisionConflict)
    async def _conflict(_: Request, exc: RevisionConflict) -> JSONResponse:
        return JSONResponse(
            {"detail": "file changed on disk", "currentRevision": exc.current}, status_code=409
        )

    @app.exception_handler(FeedbackError)
    async def _feedback(_: Request, exc: FeedbackError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(GitHubError)
    async def _github(_: Request, exc: GitHubError) -> JSONResponse:
        return JSONResponse({"detail": f"GitHub: {exc}"}, status_code=502)

    @app.exception_handler(OneDriveError)
    async def _onedrive(_: Request, exc: OneDriveError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(SheetError)
    async def _sheet(_: Request, exc: SheetError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(SentError)
    async def _sent(_: Request, exc: SentError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(AmsError)
    async def _ams(_: Request, exc: AmsError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(ApplicationError)
    async def _application(_: Request, exc: ApplicationError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(RoomError)
    async def _room(_: Request, exc: RoomError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(MoodleError)
    async def _moodle(_: Request, exc: MoodleError) -> JSONResponse:
        return JSONResponse({"detail": f"Moodle: {exc}"}, status_code=exc.status)

    @app.exception_handler(GoogleError)
    async def _google(_: Request, exc: GoogleError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    app.include_router(auth.build_router(settings))

    knowledge = KnowledgeService(vault)
    app.include_router(knowledge_router(knowledge, KnowledgeIndex(knowledge.root)))
    app.include_router(notes_router(NotesStore(vault)))
    app.include_router(workspaces_router(WorkspaceService(vault)))
    token = settings.github_token
    files = FileStore.open(settings.files_dir)
    reviews = ReviewService(
        vault,
        files=files,
        github=(lambda: GitHubClient(token)) if token else None,
        committer=background_committer(git),
        public_url=settings.public_url,
    )
    app.include_router(reviews_router(reviews))
    app.include_router(whatsapp_router(files))

    app.include_router(_presentations(settings, vault))
    app.include_router(_moodle_router(settings, vault))
    jobs_file = settings.state_dir / "jobs.json" if settings.state_dir else None
    app.include_router(vault_sync_router(git, settings.git_sync_interval, jobs_file))
    control = Control(settings, vault, jobs_file, cache_seconds=15)
    app.include_router(control_router(control))
    app.include_router(study_router(study))
    jobs = JobStore(vault)
    sources = job_sources(settings)
    # the web process never calls the geocoder: only places already looked up are used
    fit = FitIndex(
        vault, jobs, sources, Geocoder(jobs, enabled=False), drive_times=bool(settings.ors_api_key)
    )
    matcher = Matcher(vault, jobs, fit, settings.timezone)
    decisions = Decisions(vault, committer=background_committer(git))
    app.include_router(jobsearch_router(jobs, settings.timezone, fit, matcher, Commutes(vault),
                                        decisions, sources))  # fmt: skip
    sheets = Sheets(vault, files, committer=background_committer(git), timezone=settings.timezone)
    applications = Applications(
        vault,
        jobs,
        (lambda: GitHubClient(token)) if token else None,
        settings.applications_repo or next(iter(settings.github_repo_list), None),
        settings.applications_project,
        committer=background_committer(git),
        timezone=settings.timezone,
        files=files,
        sheets=sheets,
    )
    tickets_repo = settings.applications_repo or next(iter(settings.github_repo_list), None)

    def comment_on(number: int, body: str) -> None:
        if token and tickets_repo:
            gh = GitHubClient(token)
            gh.add_comment(str(gh.issue(tickets_repo, number)["id"]), body)

    app.include_router(applications_router(applications, Candidates(
        vault, committer=background_committer(git), timezone=settings.timezone,
        on_choice=comment_on)))  # fmt: skip
    app.include_router(ams_router(AmsService(
        vault, files, applications, committer=background_committer(git),
        timezone=settings.timezone,
    )))  # fmt: skip
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=settings.application_circle,
                definitions=Definitions(vault))  # fmt: skip
    room_holder.append(ApplicationRoom(room, vault, files, applications))
    room.waiting["suggestions"] = jobs.open_suggestions  # what waits on the Jobs page
    app.include_router(room_router(room))
    app.include_router(sheets_router(sheets, lambda: used_sheets(vault)))
    app.include_router(sent_router(SentService(vault, files, committer=background_committer(git))))
    app.include_router(career_router(CareerService(
        vault, committer=background_committer(git), jobs=jobs, matcher=matcher,
        decisions=decisions, reviews=reviews,
    )))  # fmt: skip
    calendar, google, google_missing = build_calendar(settings, vault)
    app.include_router(calendar_router(calendar, google, google_missing, settings.public_url))
    planner = build_planner(settings, vault, calendar, study.overview)
    app.include_router(planning_router(planner, committer=background_committer(git)))
    admin = AgentAdmin(
        vault, committer=background_committer(git), quotas=control.agent_quotas,
        timezone=settings.timezone,
    )  # fmt: skip
    app.include_router(agents_router(admin))

    if mcp is not None and settings.mcp_path_token:
        mount_mcp(app, mcp, settings.mcp_path_token)
    if talk_mcp is not None and settings.talk_path_token:
        mount_mcp(app, talk_mcp, settings.talk_path_token, prefix="talk")

    if settings.static_dir:
        _mount_spa(app, settings.static_dir)
    return app


async def _close_idle_sessions(study: StudyService, every: float = 60) -> None:
    while True:
        await asyncio.sleep(every)
        try:
            await asyncio.to_thread(study.close_idle)
        except Exception:  # keep the loop alive; the next round retries
            logging.getLogger("lifeos.study").exception("closing idle sessions failed")


async def _sweep_room(holder: list[ApplicationRoom], every: float = 60) -> None:
    while True:
        await asyncio.sleep(every)
        try:
            for rooms in holder:
                await asyncio.to_thread(rooms.sweep)
        except Exception:  # keep the loop alive; the next round retries
            logging.getLogger("lifeos.room").exception("checking deadlines failed")


def _presentations(settings: Settings, vault: Vault):
    missing = [
        name
        for name, value in (
            ("LIFEOS_MS_CLIENT_ID", settings.ms_client_id),
            ("LIFEOS_STATE_DIR", settings.state_dir),
            ("LIFEOS_ONEDRIVE_FOLDER", settings.onedrive_folder),
        )
        if not value
    ]
    auth = None
    if settings.ms_client_id and settings.state_dir:
        auth = MicrosoftAuth(settings.ms_client_id, settings.state_dir)
    factory = (lambda: GraphClient(auth.access_token)) if auth and not missing else None
    sync = PresentationsSync(vault, factory, settings.onedrive_folder, settings.presentations_dir)
    return presentations_router(sync, auth, missing)


def _moodle_router(settings: Settings, vault: Vault):
    sync, missing = build_moodle(settings, vault)
    return moodle_router(sync, missing)


def _mount_spa(app: FastAPI, static_dir: Path) -> None:
    """Serve the built frontend; unknown non-API paths fall back to index.html
    so client-side routes survive a page reload."""
    index_html = static_dir / "index.html"
    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise_404 = JSONResponse({"detail": "not found"}, status_code=404)
            return raise_404  # type: ignore[return-value]
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(static_dir.resolve()):
            return FileResponse(candidate)
        return FileResponse(index_html)
