"""The worker's jobs. Each one returns a :class:`JobResult` and never raises on purpose."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo

from lifeos.connectors.moodle.client import MoodleError
from lifeos.connectors.moodle.setup import build_moodle
from lifeos.connectors.moodle.sync import MoodleSync, SyncReport
from lifeos.core.config import Settings
from lifeos.core.git_sync import GitError, GitSync, file_list
from lifeos.core.vault import KNOWLEDGE, Vault
from lifeos.modules.control.catalog import LEARNING_INTERVAL, PAIR_LEARNING_INTERVAL
from lifeos.modules.study.bank import STUDY_DIR
from lifeos.modules.study.progress import PROGRESS_FILE
from lifeos.modules.study.service import plural
from lifeos.worker.scheduler import Daily, Every, Job, JobResult, parse_time

log = logging.getLogger("lifeos.worker")


def commit_study_leftovers(git: GitSync) -> list[str]:
    """Commit progress logs of study sessions that were never ended, as ``study: …``.

    Normally ``end_session`` commits them; this keeps them out of ``auto-sync`` commits.
    """
    root = git.root / KNOWLEDGE / STUDY_DIR
    committed: list[str] = []
    if not root.is_dir():
        return committed
    for log_file in sorted(root.glob(f"*/{PROGRESS_FILE}")):
        rel = log_file.relative_to(git.root).as_posix()
        added = git.added_lines(rel)
        if not added:
            continue
        subject = log_file.parent.name
        message = f"study: {subject} – {plural(added, 'answer')} (session not ended)\n"
        committed += git.commit_paths([rel], message)
    return committed


def git_sync_job(git: GitSync) -> Callable[[], JobResult]:
    def run() -> JobResult:
        try:
            commit_study_leftovers(git)
        except GitError as exc:
            return JobResult("error", f"study commit failed: {exc}")
        result = git.run()
        return JobResult(result.status, result.message)

    return run


def moodle_commit_message(report: SyncReport, files: list[str]) -> str:
    """``moodle: 3 new, 2 updated`` plus courses and files, for a readable vault history."""
    counts = [
        f"{len(items)} {label}"
        for items, label in (
            (report.created, "new"),
            (report.updated, "updated"),
            (report.renamed, "renamed"),
            (report.deleted, "removed"),
        )
        if items
    ]
    subject = "moodle: " + (", ".join(counts) if counts else "course overviews updated")
    body: list[str] = []
    courses = sorted(
        {path.split("/")[1] for path in report.created + report.updated if path.count("/") >= 2}
    )
    if courses:
        body.append("Courses: " + ", ".join(courses))
    for items, label in (
        (report.created, "New"),
        (report.updated, "Updated"),
        (report.renamed, "Renamed"),
        (report.deleted, "Removed"),
        (report.errors, "Errors"),
    ):
        if items:
            body.append(f"{label}:\n{file_list(items)}")
    if not counts:
        body.append(f"Files:\n{file_list(files)}")
    return subject + "\n\n" + "\n\n".join(body) + "\n"


def moodle_job(moodle: MoodleSync, missing: list[str], git: GitSync) -> Callable[[], JobResult]:
    """Sync Moodle, commit the mirror as ``moodle: …`` and push right away."""
    folder = f"{KNOWLEDGE}/{moodle.target_dir}"

    def run() -> JobResult:
        if missing:
            return JobResult("skipped", f"Moodle is not set up: {', '.join(missing)}")
        try:
            report = moodle.sync()
        except MoodleError as exc:
            return JobResult("error", f"Moodle: {exc}")

        summary = (
            f"{len(report.created)} new, {len(report.updated)} updated, "
            f"{len(report.deleted)} removed, {report.unchanged} unchanged"
        )
        try:
            committed = git.commit_paths(
                [folder], lambda files: moodle_commit_message(report, files)
            )
        except GitError as exc:
            return JobResult("error", f"{summary}; commit failed: {exc}")
        pushed = ""
        if committed:
            sync = git.run()
            pushed = f"; committed {len(committed)} file(s), git sync {sync.status}"
        if report.errors:
            return JobResult("error", f"{summary}{pushed}; {len(report.errors)} error(s)")
        return JobResult("ok", summary + pushed)

    return run


def teams_mail_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Import the Teams messages from Gmail, commit them as ``teams-mail: …`` and push."""
    from lifeos.connectors.google.auth import GoogleError
    from lifeos.connectors.teamsmail.setup import build_teams_mail

    def run() -> JobResult:
        importer = build_teams_mail(settings, Vault.open(settings.vault_root))
        try:
            report = importer.run()
        except (GoogleError, RuntimeError) as exc:
            return JobResult("error", f"Teams mail: {exc}")
        summary = report.summary()
        pushed = ""
        try:
            committed = git.commit_paths(
                [importer.target_dir],
                lambda files: f"teams-mail: {summary}\n\n{file_list(files)}",
            )
        except GitError as exc:
            return JobResult("error", f"{summary}; commit failed: {exc}")
        if committed:
            pushed = f"; git sync {git.run().status}"
        if report.errors:
            return JobResult("error", f"{summary}{pushed}; {len(report.errors)} error(s)")
        return JobResult("ok", summary + pushed)

    return run


def whatsapp_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Turn new WhatsApp messages into notes, read their media, commit as ``whatsapp: …``."""
    from lifeos.connectors.whatsapp.setup import build_whatsapp
    from lifeos.connectors.whatsapp.sync import Busy

    def run() -> JobResult:
        importer = build_whatsapp(settings, Vault.open(settings.vault_root))
        if importer.events_dir is None or not importer.events_dir.is_dir():
            return JobResult("skipped", "no listener events yet (is the listener linked?)")
        try:
            report = importer.run(budget=settings.whatsapp_media_seconds)
        except Busy as exc:
            return JobResult("skipped", str(exc))
        except Exception as exc:
            return JobResult("error", f"WhatsApp: {type(exc).__name__}: {exc}")
        summary = report.summary()
        pushed = ""
        try:
            committed = git.commit_paths(
                [importer.target_dir],
                lambda files: f"whatsapp: {summary}\n\n{file_list(files)}",
            )
        except GitError as exc:
            return JobResult("error", f"{summary}; commit failed: {exc}")
        if committed:
            pushed = f"; git sync {git.run().status}"
        if report.errors:
            return JobResult("error", f"{summary}{pushed}; {report.errors[0]}")
        return JobResult("ok", summary + pushed)

    return run


def applications_board_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Poll the applications board and run the handler of each column change once;
    release the postings of applications whose ticket was deleted; read the owner's comments
    on what waits in New."""
    from dataclasses import replace

    from lifeos.agents.config import load_config
    from lifeos.agents.workflows import llm_settings
    from lifeos.connectors.github.client import GitHubClient, GitHubError
    from lifeos.core.db import Database
    from lifeos.core.files import FileStore
    from lifeos.core.git_sync import background_committer
    from lifeos.modules.applications.board import (
        ACTIVE,
        INVITED_COLUMNS,
        REJECTED,
        SENT,
        BoardError,
        BoardItem,
        BoardWatcher,
        split_project,
    )
    from lifeos.modules.applications.service import BOARD_STATE_FILE, Applications
    from lifeos.modules.applications.sorting import MODEL as SORTING_MODEL
    from lifeos.modules.applications.sorting import Sorting
    from lifeos.modules.career.matcher import AGENT as MATCHER
    from lifeos.modules.career.matcher import default_llm_for
    from lifeos.modules.jobsearch.store import JobStore
    from lifeos.modules.room.applications import ApplicationRoom, owner_comments
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.room.service import Room
    from lifeos.modules.room.store import RoomStore
    from lifeos.modules.sheets.service import Sheets

    vault = Vault.open(settings.vault_root)
    files = FileStore.open(settings.files_dir)
    applications = Applications(
        vault,
        JobStore(vault),
        (lambda: GitHubClient(settings.github_token)) if settings.github_token else None,
        settings.applications_repo or next(iter(settings.github_repo_list), None),
        settings.applications_project,
        committer=background_committer(git),
        timezone=settings.timezone,
        files=files,
        sheets=Sheets(vault, files, timezone=settings.timezone),
    )
    # the control room: the handlers below leave their contracts (C2, C4) there
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=settings.application_circle,
                definitions=Definitions(vault))  # fmt: skip
    rooms = ApplicationRoom(room, vault, files, applications, repairs=False)

    def small_model() -> Any:
        """The model that reads the owner's comments, on the job matcher's billing."""
        agent = load_config(vault).agents.get(MATCHER)
        if agent is None:
            raise LookupError(f"no agent {MATCHER!r}: its billing is used to read comments")
        return default_llm_for(llm_settings(settings))(replace(agent, model=SORTING_MODEL))

    def run() -> JobResult:
        if not settings.github_token or not settings.applications_project:
            return JobResult("skipped", "LIFEOS_GITHUB_TOKEN / LIFEOS_APPLICATIONS_PROJECT not set")
        try:
            gh = GitHubClient(settings.github_token)
            owner, number = split_project(settings.applications_project)
            watcher = BoardWatcher(
                gh, gh.project(owner, number), vault.resolve(BOARD_STATE_FILE),
                # Sent: freeze the PDFs of what went out; Active: the order for the circle
                # an interview column says the application did its job, Rejected that it
                # did not: the pair learning reads that
                handlers={SENT: rooms.sent, ACTIVE: rooms.active, REJECTED: rooms.rejected}
                | dict.fromkeys(INVITED_COLUMNS, rooms.invited),
            )  # fmt: skip

            def order(item: BoardItem) -> list[dict[str, Any]]:
                return owner_comments(gh.issue_comments(item.issue_id))

            rooms.comments = order
            events = watcher.poll()
            events += applications.reconcile({item.item_id for item in watcher.items})
            events += Sorting(vault, applications, small_model, order).run(watcher.items)
            rooms.observe(watcher.items)
            events += room.run_repairs()
            events += _room_manager(settings, vault, room, gh).run()
        except (GitHubError, BoardError) as exc:
            return JobResult("error", f"applications board: {exc}")
        return JobResult("ok", "; ".join(events) if events else "no changes")

    return run


def applications_learning_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """The learning agent of the application process: one sent application per round, as long
    as one waits (contract C5 of the control room)."""
    from lifeos.agents.assistant_work import default_claude
    from lifeos.agents.workflows import llm_settings
    from lifeos.connectors.github.client import GitHubClient
    from lifeos.core.db import Database
    from lifeos.modules.applications.learning import Learning
    from lifeos.modules.applications.service import Applications
    from lifeos.modules.jobsearch.store import JobStore
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.room.service import Room
    from lifeos.modules.room.store import RoomStore

    vault = Vault.open(settings.vault_root)
    applications = Applications(vault, JobStore(vault), None, None, None,
                                timezone=settings.timezone)  # fmt: skip
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=settings.application_circle,
                definitions=Definitions(vault))  # fmt: skip
    model = llm_settings(settings)

    def commit(paths: list[str], message: str) -> None:
        if git.commit_paths(paths, message):
            git.run()

    def comment(issue_id: str, body: str) -> None:
        if settings.github_token:
            GitHubClient(settings.github_token).add_comment(issue_id, body)

    learning = Learning(vault, room, applications, lambda seconds: default_claude(model, seconds),
                        commit=commit, comment=comment)  # fmt: skip

    def run() -> JobResult:
        events = learning.run_due()
        failed = [e for e in events if " failed: " in e]
        if failed:
            return JobResult("error", "; ".join(events))
        return JobResult("ok", "; ".join(events) if events else "nothing waits to be learned from")

    return run


def pair_learning_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """The pair learning: counts which pair's candidate the owner chooses and, when one pair
    clearly loses, lets an agent make one change to it. It decides itself when a run is due."""
    from lifeos.agents.assistant_work import default_claude
    from lifeos.agents.workflows import llm_settings
    from lifeos.modules.applications.pairlearning import PairLearning
    from lifeos.modules.room.definitions import Definitions

    vault = Vault.open(settings.vault_root)
    model = llm_settings(settings)

    def commit(paths: list[str], message: str) -> None:
        if git.commit_paths(paths, message):
            git.run()

    learning = PairLearning(
        vault, Definitions(vault), lambda seconds: default_claude(model, seconds), commit=commit
    )

    def run() -> JobResult:
        events = learning.run_due()
        if any(" failed: " in e for e in events):
            return JobResult("error", "; ".join(events))
        return JobResult("ok", "; ".join(events) if events else "no run is due")

    return run


def daily_picks_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """The daily picks: move what waits in New to Active, then start the next applications
    (block ``daily-picks`` of the control room)."""
    from lifeos.agents.workflows import llm_settings
    from lifeos.connectors.github.client import GitHubClient
    from lifeos.core.db import Database
    from lifeos.core.files import FileStore
    from lifeos.core.git_sync import background_committer
    from lifeos.modules.applications.service import Applications
    from lifeos.modules.career.dailypicks import DailyPicks
    from lifeos.modules.career.matcher import Matcher, default_llm_for
    from lifeos.modules.career.prefilter import FitIndex
    from lifeos.modules.jobsearch.store import JobStore
    from lifeos.modules.room.applications import ApplicationRoom
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.room.service import Room
    from lifeos.modules.room.store import RoomStore

    vault = Vault.open(settings.vault_root)
    store = JobStore(vault)
    files = FileStore.open(settings.files_dir)
    applications = Applications(
        vault,
        store,
        (lambda: GitHubClient(settings.github_token or "")) if settings.github_token else None,
        settings.applications_repo or next(iter(settings.github_repo_list), None),
        settings.applications_project,
        committer=background_committer(git),
        timezone=settings.timezone,
        files=files,
    )
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=settings.application_circle,
                definitions=Definitions(vault))  # fmt: skip
    ApplicationRoom(room, vault, files, applications, repairs=False)  # a pick leaves C1 and J7
    matcher = Matcher(vault, store, FitIndex(vault, store), settings.timezone)
    model = llm_settings(settings)
    picks = DailyPicks(vault, store, matcher, applications, default_llm_for(model), model)
    check = _jobs_room(vault, store, matcher)

    def run() -> JobResult:
        if applications.missing():
            return JobResult("skipped", f"not set up: {', '.join(applications.missing())}")
        try:
            events = picks.run()
        except Exception as exc:  # tried again in an hour; the run goes on where it stopped
            log.exception("daily picks failed")
            return JobResult("error", f"daily picks: {type(exc).__name__}: {exc}")
        check()
        return JobResult("ok", "; ".join(events) or "nothing to move and nothing to pick")

    return run


def talk_gardener_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """The talk gardener: works the notes of the day's talks into the knowledge hub and
    reports the progress on the job profiles (block ``talk-gardener`` of the control room)."""
    from lifeos.agents.assistant_work import default_claude
    from lifeos.agents.workflows import llm_settings
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.talk.gardener import Gardener
    from lifeos.modules.talk.store import TalkStore

    vault = Vault.open(settings.vault_root)
    model = llm_settings(settings)

    def commit(paths: list[str], message: str) -> None:
        if git.commit_paths(paths, message):
            git.run()

    gardener = Gardener(vault, TalkStore(vault, settings.timezone), Definitions(vault),
                        lambda seconds: default_claude(model, seconds), commit=commit)  # fmt: skip

    def run() -> JobResult:
        message = gardener.run()
        quiet = message.startswith(("no new talk notes", "waiting:", "off:"))
        return JobResult("skipped" if quiet else "ok", message)

    return run


def _room_manager(settings: Settings, vault: Vault, room: Any, gh: Any) -> Any:
    """The room manager with its way to the inbox board: one ticket per red contract."""
    from lifeos.agents.config import load_config
    from lifeos.agents.inbox import create_board_ticket
    from lifeos.modules.room.manager import AUTHOR, RoomManager

    repo = next(iter(settings.github_repo_list), None)

    def open_ticket(title: str, body: str) -> dict[str, Any] | None:
        return create_board_ticket(gh, load_config(vault), repo, title, body, author=AUTHOR)

    def is_open(number: int) -> bool:
        return bool(repo and number) and gh.issue(repo, number).get("state") == "OPEN"

    return RoomManager(room, open_ticket, is_open, settings.public_url)


def agents_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Mirror the board contracts to GitHub and let the AI teammates take their tickets."""
    from lifeos.agents.service import run_round
    from lifeos.agents.workflows import build_llm_factory, build_release, build_workflows
    from lifeos.connectors.github.client import GitHubClient
    from lifeos.core.db import Database
    from lifeos.modules.room.applications import circle_repairs
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.room.service import Room
    from lifeos.modules.room.store import RoomStore

    vault = Vault.open(settings.vault_root)
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=settings.application_circle,
                definitions=Definitions(vault))  # fmt: skip
    if settings.applications_project:
        circle_repairs(room, lambda: GitHubClient(settings.github_token or ""),
                       settings.applications_project)  # fmt: skip

    def run() -> JobResult:
        if not settings.github_token:
            return JobResult("skipped", "LIFEOS_GITHUB_TOKEN not set")
        gh = GitHubClient(settings.github_token)
        repo = next(iter(settings.github_repo_list), None)
        queue, app = build_release(settings)
        # repairs of the application circle asked for in the control room: they free the
        # ticket, and the round below takes it
        repaired = room.run_repairs() if settings.applications_project else []
        events, failed = run_round(
            gh, vault, build_workflows(settings), repo, git=git, timezone=settings.timezone,
            llm_factory=build_llm_factory(settings), eur_per_usd=settings.agents_eur_per_usd,
            queue=queue, app=app,
        )  # fmt: skip
        events = [*repaired, *events]
        message = "; ".join(events) if events else "no changes"
        return JobResult("error" if failed else "ok", message)

    return run


def _jobs_room(vault: Vault, store: Any, matcher: Any) -> Callable[[], list[str]]:
    """Check the job search's contracts of the day in control room v2 (J1 to J6); returns
    the contracts that are red, for the job's message."""
    from lifeos.core.db import Database
    from lifeos.modules.career.jobroom import JobsRoom
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.room.service import Room
    from lifeos.modules.room.store import RoomStore

    room = Room(RoomStore(Database.for_vault(vault)), definitions=Definitions(vault))
    jobs_room = JobsRoom(room, store, matcher)

    def check() -> list[str]:
        try:
            states = jobs_room.check()
        except Exception as exc:  # the job's own work is done; the room catches up next round
            log.exception("control room: the job search's contracts were not checked")
            return [f"control room: {type(exc).__name__}: {exc}"]
        return [f"{s.contract} red: {s.reason}" for s in states if s.status == "red"]

    return check


def job_matcher_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """The AI stages of the job pipeline (settings and prompts in the blocks of the job search
    in control room v2, the rest in ``agents/job-matcher.md``): prescreen, assess queued
    postings and the best of each living scenario, fill the day's suggestions, and check the
    contracts of the day."""
    from lifeos.agents.config import load_config
    from lifeos.agents.workflows import llm_settings
    from lifeos.modules.career.matcher import AGENT, Matcher, default_llm_for
    from lifeos.modules.career.prefilter import FitIndex
    from lifeos.modules.jobsearch.geo import Geocoder
    from lifeos.modules.jobsearch.source import job_sources
    from lifeos.modules.jobsearch.store import JobStore

    vault = Vault.open(settings.vault_root)
    store = JobStore(vault)
    fit = FitIndex(
        vault,
        store,
        job_sources(settings),
        Geocoder(store, enabled=False),
        drive_times=bool(settings.ors_api_key),
    )
    matcher = Matcher(vault, store, fit, settings.timezone)
    model = llm_settings(settings)
    check = _jobs_room(vault, store, matcher)

    def run() -> JobResult:
        cfg = load_config(vault)
        agent = cfg.agents.get(AGENT)
        if agent is None:
            return JobResult("skipped", f"no agents/{AGENT}.md in the vault")
        events = matcher.run(default_llm_for(model), model)
        failed = any(" failed" in e for e in events)
        events += check()
        return JobResult("error" if failed else "ok", "; ".join(events) or "nothing to assess")

    return run


def ams_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Referral letters of the employment service the owner uploaded: read them
    (``agents/ams-reader.md``) and assess their postings like recommended ones. Nothing of it
    enters the job pool (see :mod:`lifeos.modules.ams.service`)."""
    from lifeos.agents.config import load_config
    from lifeos.agents.workflows import llm_settings
    from lifeos.core.files import FileStore
    from lifeos.modules.ams.service import AGENT, SOURCE, AmsReader
    from lifeos.modules.career.matcher import Matcher, default_llm_for
    from lifeos.modules.career.prefilter import FitIndex
    from lifeos.modules.jobsearch.geo import Geocoder
    from lifeos.modules.jobsearch.source import PushedSource
    from lifeos.modules.jobsearch.store import JobStore

    vault = Vault.open(settings.vault_root)
    store = JobStore(vault)
    # a fit index of its own: it knows the source and looks places up, but writes no posting.
    # Driving minutes are estimated (the commute job only fetches those of the pool).
    source = PushedSource(SOURCE, "AMS", steps=("geocode", "skills_from_text"))
    fit = FitIndex(vault, store, [source], Geocoder(store), drive_times=False)
    model = llm_settings(settings)

    def commit(paths: list[str], message: str) -> None:
        if git.commit_paths(paths, message):
            git.run()

    reader = AmsReader(vault, FileStore.open(settings.files_dir),
                       Matcher(vault, store, fit, settings.timezone), fit, commit=commit,
                       timezone=settings.timezone)  # fmt: skip

    def run() -> JobResult:
        if not reader.due():
            return JobResult("skipped", "no referral waits")
        if AGENT not in load_config(vault).agents:
            return JobResult("skipped", f"no agents/{AGENT}.md in the vault")
        events = reader.run(default_llm_for(model), model)
        failed = any(" failed" in e for e in events)
        return JobResult("error" if failed else "ok", "; ".join(events) or "nothing to do")

    return run


def commute_job(settings: Settings) -> Callable[[], JobResult]:
    """Fetch the driving times the prefilter is waiting for (homes → posting locations)."""
    from lifeos.modules.career.commute import Commutes, OrsClient, waiting
    from lifeos.modules.jobsearch.store import JobStore

    vault = Vault.open(settings.vault_root)
    store = JobStore(vault)
    commutes = Commutes(vault)

    def run() -> JobResult:
        if not settings.ors_api_key:
            return JobResult("skipped", "LIFEOS_ORS_API_KEY not set")
        fits = waiting(store)
        if not fits:
            return JobResult("skipped", "nothing to fetch")
        client = OrsClient(settings.ors_api_key)
        done = commutes.fill(client, fits)
        status = "error" if done["failed"] else "ok"
        message = ", ".join(f"{v} {k}" for k, v in done.items())
        if client.last_error:
            message += f" ({client.last_error})"
        return JobResult(status, message)

    return run


def job_collect_job(settings: Settings) -> Callable[[], JobResult]:
    """List and fetch the postings of the sources the server collects itself, then prepare
    and score the postings of all sources (see :mod:`lifeos.modules.jobsearch.collect`)."""
    from lifeos.modules.career.prefilter import FitIndex
    from lifeos.modules.jobsearch.collect import Collector
    from lifeos.modules.jobsearch.geo import Geocoder
    from lifeos.modules.jobsearch.source import job_sources
    from lifeos.modules.jobsearch.store import JobStore

    vault = Vault.open(settings.vault_root)
    store = JobStore(vault)

    def run() -> JobResult:
        from lifeos.modules.career.matcher import Matcher

        sources = job_sources(settings)
        geocoder = Geocoder(store)
        fit = FitIndex(vault, store, sources, geocoder, drive_times=bool(settings.ors_api_key))
        collector = Collector(store, fit, geocoder)
        events = collector.run(sources, settings.jobs_fetch_budget)
        failed = any(" failed:" in e or " blocked:" in e for e in events)
        # J1 and J2 are about collecting and scoring: check them after each round too
        events += _jobs_room(vault, store, Matcher(vault, store, fit, settings.timezone))()
        return JobResult("error" if failed else "ok", "; ".join(events) or "nothing new")

    return run


def db_backup_job(settings: Settings) -> Callable[[], JobResult]:
    """Copy ``lifeos.db`` to ``.lifeos/backup/`` (SQLite's online backup; the last 7 kept)."""
    import sqlite3
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from lifeos.core.db import DB_FILE
    from lifeos.core.vault import STATE

    vault = Vault.open(settings.vault_root)
    keep = 7

    def run() -> JobResult:
        source = vault.resolve(DB_FILE)
        if not source.is_file():
            return JobResult("skipped", "no database yet")
        folder = vault.resolve(f"{STATE}/backup")
        folder.mkdir(parents=True, exist_ok=True)
        day = datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
        target = folder / f"lifeos-{day}.db"
        tmp = target.with_suffix(".tmp")
        src = sqlite3.connect(source)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        tmp.replace(target)
        old = sorted(folder.glob("lifeos-*.db"))[:-keep]
        for path in old:
            path.unlink()
        size = target.stat().st_size / 1_000_000
        return JobResult("ok", f"{target.name} ({size:.0f} MB), {len(old)} old removed")

    return run


def calendar_job(settings: Settings) -> Callable[[], JobResult]:
    """Fetch the input calendars, mirror them into the LifeOS target calendar and queue a
    re-plan when appointments in the planning horizon changed."""
    from lifeos.connectors.google.setup import build_calendar
    from lifeos.modules.planning.planner import OWNER_CHANGED
    from lifeos.modules.planning.setup import build_planner

    vault = Vault.open(settings.vault_root)
    sync, auth, missing = build_calendar(settings, vault)
    planner = build_planner(settings, vault, sync)

    def run() -> JobResult:
        if missing:
            return JobResult("skipped", f"Google Calendar is not set up: {', '.join(missing)}")
        if auth is None or not auth.connected:
            return JobResult("skipped", "not connected to Google")
        report = sync.sync()
        summary = (
            f"{report.events} events from {report.inputs} calendar(s); mirrors "
            f"+{report.created} ~{report.updated} -{report.deleted}"
        )
        if report.errors:
            return JobResult("error", summary + "; " + "; ".join(report.errors))
        store = sync.store()
        adopted = planner.plans.reconcile(
            store.get("plans", []), store.get("window", {}), store.get("synced_at") or ""
        )
        if adopted:
            summary += f"; adopted {len(adopted)} change(s) made in Google"
        if any(c.startswith(("moved by you", "removed by you")) for c in adopted):
            planner.enqueue(OWNER_CHANGED)  # re-plan around it once the owner is done moving
        if planner.notice_calendar():
            summary += "; re-plan queued"
        return JobResult("ok", summary)

    return run


def planner_job(settings: Settings, git: GitSync, *, queue_only: bool) -> Callable[[], JobResult]:
    """Run the AI day planner: daily (``queue_only=False``) or for queued requests (wishes,
    "plan again", changed goals or appointments). Rule proposals become inbox tickets."""
    from lifeos.agents.config import load_config
    from lifeos.agents.inbox import assistant_option, create_inbox_ticket
    from lifeos.agents.workflows import llm_settings
    from lifeos.connectors.github.client import GitHubClient, GitHubError
    from lifeos.connectors.google.setup import build_calendar
    from lifeos.modules.planning.planner import AGENT, default_llm_for
    from lifeos.modules.planning.setup import build_planner

    vault = Vault.open(settings.vault_root)
    sync, auth, missing = build_calendar(settings, vault)
    planner = build_planner(settings, vault, sync)
    model = llm_settings(settings)
    if queue_only:  # built once when the worker starts: pick up a run a restart cut off
        planner.recover()

    def run() -> JobResult:
        if missing or auth is None or not auth.connected:
            return JobResult("skipped", "Google Calendar is not connected")
        reason = planner.due_from_queue() if queue_only else "daily"
        if reason is None:
            return JobResult("skipped", "nothing queued")
        outcome = planner.run(default_llm_for(model), model, reason)
        message = outcome.message
        if outcome.proposals and settings.github_token:
            cfg = load_config(vault)
            lines = [f"- **{p['rule']}** – {p['why']}" for p in outcome.proposals]
            body = (
                "The day planner noticed patterns and proposes rules for the goals file:\n\n"
                + "\n".join(lines)
                + "\n\nApprove (move to Todo) to add them, or close the ticket."
            )
            try:
                url = create_inbox_ticket(
                    GitHubClient(settings.github_token), cfg,
                    next(iter(settings.github_repo_list), None),
                    "Planungsregeln: " + "; ".join(p["rule"] for p in outcome.proposals)[:80],
                    body, author=AGENT, responsible=assistant_option(cfg),
                )  # fmt: skip
                if url:
                    message += f"; proposal {url}"
            except GitHubError as exc:
                message += f"; proposal failed: {exc}"
        try:
            git.commit_paths(
                [f"{KNOWLEDGE}/{settings.planning_dir}"], f"agent({AGENT}): {reason}\n"
            )
        except GitError as exc:
            message += f"; commit failed: {exc}"
        return JobResult(outcome.status, message)

    return run


def uni_planner_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Keep the University board up to date from new Moodle and Teams material."""
    from lifeos.agents.workflows import build_llm_factory
    from lifeos.connectors.github.client import GitHubClient
    from lifeos.modules.tasks.planner import UniPlanner

    token = settings.github_token
    planner = UniPlanner(
        Vault.open(settings.vault_root),
        (lambda: GitHubClient(token)) if token else None,
        next(iter(settings.github_repo_list), None),
        settings.university_project,
        settings.timezone,
    )
    llm_for = build_llm_factory(settings)

    def run() -> JobResult:
        status, message = planner.run(llm_for)
        return JobResult(status, message)

    return run


def control_report_job(settings: Settings) -> Callable[[], JobResult]:
    """Let the AI supervisor explain the yellow and red processes of the control room."""
    from lifeos.agents.workflows import build_llm_factory
    from lifeos.modules.control.service import Control
    from lifeos.modules.control.supervisor import Supervisor

    jobs_file = settings.state_dir / "jobs.json" if settings.state_dir else None
    control = Control(settings, Vault.open(settings.vault_root), jobs_file)
    supervisor = Supervisor(control, build_llm_factory(settings))

    def run() -> JobResult:
        status, message = supervisor.run()
        return JobResult(status, message)

    return run


def manager_job(settings: Settings, git: GitSync) -> Callable[[], JobResult]:
    """Let the LifeOS manager look after the boards and the control room."""

    from lifeos.agents.releases import Releases
    from lifeos.agents.workflows import build_release, llm_settings
    from lifeos.connectors.github.client import GitHubClient
    from lifeos.modules.control.service import Control
    from lifeos.modules.manager.service import Manager

    vault = Vault.open(settings.vault_root)
    jobs_file = settings.state_dir / "jobs.json" if settings.state_dir else None
    control = Control(settings, vault, jobs_file)
    token = settings.github_token
    projects = [*settings.github_project_list, settings.applications_project or "",
                settings.university_project or ""]  # fmt: skip

    def commit(paths: list[str], message: str) -> None:
        try:
            git.commit_paths(paths, message)
        except GitError as exc:
            log.warning("manager: commit failed: %s", exc)

    queue, app = build_release(settings)

    def releases(gh: Any, cfg: Any) -> Releases:
        return Releases(gh, vault, cfg, git, queue, app)

    manager = Manager(
        vault, control.status, (lambda: GitHubClient(token)) if token else None, projects,
        next(iter(settings.github_repo_list), None), control.requests.request, commit,
        settings=llm_settings(settings), timezone=settings.timezone,
        releases=releases if queue and app else None, app_repo=settings.app_repo,
        branch=settings.deploy_branch,
    )  # fmt: skip

    def run() -> JobResult:
        status, message = manager.run()
        return JobResult(status, message)

    return run


def build_jobs(settings: Settings, git: GitSync) -> list[Job]:
    jobs: list[Job] = []
    if settings.moodle_sync_at:
        moodle, missing = build_moodle(settings, Vault.open(settings.vault_root))
        jobs.append(
            Job(
                "moodle-sync",
                Daily(parse_time(settings.moodle_sync_at), ZoneInfo(settings.timezone)),
                moodle_job(moodle, missing, git),
            )
        )
    if settings.teams_mail_interval > 0:
        jobs.append(
            Job("teams-mail", Every(settings.teams_mail_interval), teams_mail_job(settings, git))
        )
    elif settings.teams_mail_sync_at:
        jobs.append(
            Job(
                "teams-mail",
                Daily(parse_time(settings.teams_mail_sync_at), ZoneInfo(settings.timezone)),
                teams_mail_job(settings, git),
            )
        )
    if settings.whatsapp_interval > 0:
        jobs.append(
            Job("whatsapp-import", Every(settings.whatsapp_interval), whatsapp_job(settings, git))
        )
    if settings.applications_interval > 0:
        jobs.append(
            Job(
                "applications-board",
                Every(settings.applications_interval),
                applications_board_job(settings, git),
            )
        )
        jobs.append(
            Job("applications-learning", Every(LEARNING_INTERVAL),
                applications_learning_job(settings, git))
        )  # fmt: skip
        if settings.daily_picks_at:
            at = Daily(parse_time(settings.daily_picks_at), ZoneInfo(settings.timezone))
            jobs.append(Job("daily-picks", at, daily_picks_job(settings, git)))
        jobs.append(
            Job("pair-learning", Every(PAIR_LEARNING_INTERVAL), pair_learning_job(settings, git))
        )
    if settings.talk_gardener_at:
        jobs.append(
            Job(
                "talk-gardener",
                Daily(parse_time(settings.talk_gardener_at), ZoneInfo(settings.timezone)),
                talk_gardener_job(settings, git),
            )
        )
    if settings.agents_interval > 0:
        jobs.append(Job("agents", Every(settings.agents_interval), agents_job(settings, git)))
        jobs.append(Job("job-matcher", Every(600), job_matcher_job(settings, git)))
        jobs.append(Job("ams-referrals", Every(60), ams_job(settings, git)))
    if settings.ors_api_key:
        jobs.append(Job("commute", Every(600), commute_job(settings)))
    if settings.jobs_collect_interval > 0:
        every = Every(settings.jobs_collect_interval)
        jobs.append(Job("job-collect", every, job_collect_job(settings)))
    if settings.jobs_backup_at:
        when = Daily(parse_time(settings.jobs_backup_at), ZoneInfo(settings.timezone))
        jobs.append(Job("db-backup", when, db_backup_job(settings)))
    if settings.calendar_sync_interval > 0:
        jobs.append(
            Job("calendar-sync", Every(settings.calendar_sync_interval), calendar_job(settings))
        )
    if settings.calendar_sync_interval > 0:
        jobs.append(Job("planner-queue", Every(60), planner_job(settings, git, queue_only=True)))
    if settings.planner_at:
        jobs.append(
            Job(
                "calendar-planner",
                Daily(parse_time(settings.planner_at), ZoneInfo(settings.timezone)),
                planner_job(settings, git, queue_only=False),
            )
        )
    if settings.git_sync_interval > 0:
        jobs.append(Job("git-sync", Every(settings.git_sync_interval), git_sync_job(git)))
    if settings.uni_planner_interval > 0:
        jobs.append(
            Job("uni-planner", Every(settings.uni_planner_interval), uni_planner_job(settings, git))
        )
    if settings.manager_interval > 0 and settings.github_token:
        jobs.append(
            Job("lifeos-manager", Every(settings.manager_interval), manager_job(settings, git))
        )
    if settings.control_report_interval > 0:
        jobs.append(
            Job(
                "control-report",
                Every(settings.control_report_interval),
                control_report_job(settings),
            )
        )
    return jobs
