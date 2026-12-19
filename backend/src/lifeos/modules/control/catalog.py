"""The catalog of every LifeOS process: where it runs, how often it must succeed, and what
flows from which source into which target.

Every flow ends in an **actionable**: a dataset that makes the owner act (a ticket board,
the day plan, job assessments). Actionables are data too: the **second order** row reads
them (and the control room itself) to make new actionables, e.g. the LifeOS manager. The
technical foundation (vault sync, deployer, ticket copy) is monitored too, but drawn apart:
it carries everything and ends in no actionable.

The catalog is generic: what is switched on comes from the settings, so a process that
should run but is not set up shows as such instead of silently missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from lifeos.core.config import Settings

MIN = 60
HOUR = 3600
LEARNING_INTERVAL = 300  # how often the learning agent looks for a sent application
PAIR_LEARNING_INTERVAL = 3600  # how often the pair learning checks whether a run is due
DAY = 86400

SERVER = "server"  # worker job on the server
PC = "pc"  # scheduled task on the PC, reports to the server
MANUAL = "manual"  # runs when someone presses a button
HOST = "host"  # outside Docker on the server (deployer timer)
EXTERNAL = "external"  # a system of its own on the server that reports like a PC task


@dataclass(frozen=True)
class Node:
    """A source, a dataset (what LifeOS keeps) or an actionable (a dataset that makes the
    owner act) in the flow diagram."""

    id: str
    label: str
    kind: str  # source | dataset | actionable
    detail: str = ""
    folder: str | None = None  # knowledge folder, for mirror badges
    group: str | None = None  # drawn inside a box, e.g. everything in the vault
    url: str | None = None  # where to act (actionables)
    local: bool = False  # kept by the owner, not written by a process
    # a dataset made of other nodes (e.g. all boards): takes their worst light
    derived_from: tuple[str, ...] = ()
    ref: str = ""  # the global id, e.g. ``D-8``, see ``REFS``


# the process that writes the explanation at the top of /control
EXPLAINER = "Explain the problems on this page"
WORKFLOW_AGENTS = "@workflow"  # the board agents (`runner: workflow` in agents/)
VAULT = "vault"
# targets that live in the vault: one box in the diagram, one arrow to the vault sync
VAULT_TARGETS = (
    "kb-moodle", "kb-teams-chats", "kb-teams-files", "kb-presentations", "kb-planning",
    "applications", "kb-whatsapp", "kb-learning",
)  # fmt: skip

# The global id of every building block: a letter for its kind and a number. The numbers
# are one count for all kinds, like issue numbers, so "P-46" (or just 46) says what is meant.
# A number is never reused: a block that goes away moves its number to ``RETIRED``; a new
# one takes the next free number.
PREFIX = {"source": "S", "dataset": "D", "actionable": "A", "process": "P"}
REFS: dict[str, int] = {
    # sources
    "moodle": 1, "gmail": 2, "onedrive-pc": 3, "onedrive": 4,
    "google-calendar": 5, "devjobs": 6, "github-boards": 7,
    # datasets
    "kb-moodle": 8, "kb-teams-chats": 9, "kb-teams-files": 10,
    "kb-presentations": 11, "kb-planning": 12, "applications": 13,
    "job-postings": 14, "postings-commute": 15,
    # actionables
    "act-university": 16, "act-day-plan": 17, "act-job-assessments": 18,
    "act-applications": 19, "act-tasks": 20,
    # second order and foundation nodes
    "boards": 21, "control-room": 22, "control-explanation": 23,
    "pull-requests": 24, "app-live": 26, "vault-remote": 27,
    "claude-code-pc": 28, "token-usage": 29,
    # processes
    "moodle-sync": 30, "teams-mail": 31, "teams-files": 32,
    "presentations": 33, "uni-planner": 34, "calendar-sync": 35,
    "calendar-planner": 36, "planner-queue": 37, "job-import": 38,
    "commute": 39, "job-matcher": 40, "start-application": 41,
    "application-writer": 42, "applications-board": 43, "agents": 44,
    "lifeos-manager": 45, "control-report": 46, "git-sync": 47,
    "deployer": 48, "claude-usage": 50, "applications-learning": 63,
    # software factory (own system, only reports its heartbeat)
    "factory-boards": 51, "factory-sites": 52, "software-factory": 53,
    # job boards the server collects itself (the former "market" blocks; 55 was their pool)
    "job-boards": 54, "job-collect": 56, "db-backup": 57,
    # WhatsApp groups: the listener (a container of its own) and the import job
    "whatsapp": 58, "whatsapp-inbox": 59, "kb-whatsapp": 60,
    "whatsapp-listener": 61, "whatsapp-import": 62,
    # referral letters of the employment service: uploaded, read, assessed (never in the pool)
    "ams": 64, "ams-referrals-data": 65, "ams-referrals": 66,
    # talks about technology: the notes and the hub grown from them, and the nightly gardener
    "kb-learning": 67, "talk-gardener": 68,
    # the job learning: what the started applications show (control room v2, J8)
    "job-learning": 69,
    # the pair learning: which pair's candidate the owner chooses
    "pair-learning": 70,
}  # fmt: skip
RETIRED: tuple[int, ...] = (
    25,
    49,
    55,
)  # numbers of blocks that are gone: never hand them out again


def ref_of(block_id: str, kind: str) -> str:
    """The global id (e.g. ``P-46``) of a node (``kind`` = its kind) or a process."""
    number = REFS.get(block_id)
    return f"{PREFIX[kind]}-{number}" if number is not None else ""


@dataclass(frozen=True)
class Process:
    id: str
    label: str
    where: str
    trigger: str  # human readable, e.g. "every 5 min" or "daily 05:00"
    enabled: bool
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    every: int | None = None  # seconds, for interval jobs
    daily_at: str | None = None  # HH:MM local, for daily jobs
    warn_after: int | None = None  # seconds since the last success
    fail_after: int | None = None
    checks: tuple[str, ...] = ()  # preconditions, see :mod:`lifeos.modules.control.checks`
    run_path: str | None = None  # POST endpoint that runs it now
    hint: str = ""  # how to run it by hand
    mirror: bool = False  # its outputs are mirrors: hand edits are overwritten
    foundation: bool = False  # technical foundation: own band below the flow
    # reads actionables or the control room and makes a new actionable: own row below
    second_order: bool = False
    # actionables whose changes by the owner it reacts to (moved tickets, comments): drawn
    # as a dashed loop back from the actionable, not as an input
    reacts_to: tuple[str, ...] = ()
    reaction: str = ""  # what the owner does there, the label of the loop (e.g. "Sent")
    job: str | None = None  # worker job that runs it, when it shares one (default: its id)
    quiet_skips: tuple[str, ...] = ()  # skip messages that are normal, not a warning
    ai: tuple[str, ...] = ()  # agents whose model it calls (``WORKFLOW_AGENTS`` = board agents)
    description: str = ""
    ref: str = ""  # the global id, e.g. ``D-8``, see ``REFS``
    # the process of control room v2 that shows this block now: no light here any more
    moved_to: str = ""


ROOM_APPLICATIONS = "applications"  # the pipeline of control room v2 (``lifeos.modules.room``)
ROOM_JOBS = "jobs"  # the job search's chain in control room v2
MOVED = "moved to Control Room v2"


@dataclass
class Catalog:
    nodes: list[Node] = field(default_factory=list)
    processes: list[Process] = field(default_factory=list)

    def process(self, process_id: str) -> Process | None:
        return next((p for p in self.processes if p.id == process_id), None)

    def node(self, node_id: str) -> Node | None:
        return next((n for n in self.nodes if n.id == node_id), None)


def interval(seconds: int) -> tuple[int, int]:
    """Default deadlines of an interval job: warning after 3, failure after 6 intervals,
    at least 15 and 30 minutes. The worker runs one job at a time, so a round through all
    jobs takes about 5 minutes and 10 to 15 when an AI job runs: a short job ("every 2 min")
    really runs once per round, and a deadline below that turned yellow without a fault."""
    return max(3 * seconds, 15 * MIN), max(6 * seconds, 30 * MIN)


def _every(seconds: int) -> str:
    if seconds % HOUR == 0:
        hours = seconds // HOUR
        return "hourly" if hours == 1 else f"every {hours} h"
    if seconds % MIN == 0:
        minutes = seconds // MIN
        return "every minute" if minutes == 1 else f"every {minutes} min"
    return f"every {seconds} s"


def _job(
    pid: str, label: str, seconds: int, enabled: bool = True, via: str = "", **kw: Any
) -> Process:
    """``via``: a service the job uses as a tool, named in its trigger line instead of
    being drawn as a source (e.g. the routing service of the commute times)."""
    warn, fail = interval(seconds) if seconds > 0 else (None, None)
    kw.setdefault("warn_after", warn)
    kw.setdefault("fail_after", fail)
    trigger = _every(seconds) if seconds > 0 else "off"
    return Process(
        pid, label, SERVER, f"{trigger} · via {via}" if via and seconds > 0 else trigger,
        enabled=seconds > 0 and enabled, every=seconds or None, **kw,
    )  # fmt: skip


def _daily(pid: str, label: str, at: str | None, enabled: bool = True, **kw: Any) -> Process:
    """Daily jobs: yellow 1 h after the slot without success, red after 4 h (the
    scheduler retries hourly, at most three times)."""
    return Process(
        pid, label, SERVER, f"daily {at}" if at else "off",
        enabled=bool(at) and enabled, daily_at=at, warn_after=HOUR, fail_after=4 * HOUR, **kw,
    )  # fmt: skip


def _project_url(ref: str | None) -> str | None:
    if not ref or "/" not in ref:
        return None
    owner, number = ref.split("/", 1)
    return f"https://github.com/users/{owner}/projects/{number}"


def build_catalog(s: Settings) -> Catalog:
    kb = "ready/knowledge"
    teams = s.teams_dir
    tasks_board = next((p for p in s.github_project_list if p != s.applications_project), None)
    nodes = [
        # sources; the order is the diagram's starting order, so sources whose flows end in
        # the same process stand together (the first four all feed the university tickets)
        Node("moodle", "Moodle", "source", "courses, files, announcements"),
        Node("gmail", "Gmail", "source", "Teams messages forwarded by mail"),
        Node("onedrive-pc", "OneDrive on the PC", "source", "synced Teams document libraries"),
        Node("whatsapp", "WhatsApp", "source", "selected groups (read only)"),
        Node("onedrive", "OneDrive", "source", "presentations folder"),
        Node("google-calendar", "Google Calendar", "source", "input calendars (read only)"),
        Node("devjobs", "devjobs.at", "source", "job postings"),
        Node("github-boards", "GitHub boards", "source", "tickets and comments"),
        Node("job-boards", "Further job boards", "source", "collected by the server (extensions)"),
        Node("ams", "Employment service (AMS)", "source", "referral letters, uploaded as PDF"),
        # what LifeOS keeps (vault and state)
        Node("kb-moodle", "Moodle courses", "dataset", f"{kb}/{s.moodle_dir}", s.moodle_dir),
        Node("kb-teams-chats", "Teams chats", "dataset", f"{kb}/{teams}/Chats", f"{teams}/Chats"),
        Node("kb-teams-files", "Teams files", "dataset", f"{kb}/{teams}/…", teams),
        Node("whatsapp-inbox", "WhatsApp messages and files", "dataset", "raw lines, file store"),
        Node(
            "kb-whatsapp",
            "WhatsApp groups",
            "dataset",
            f"{kb}/{s.whatsapp_dir}",
            s.whatsapp_dir,
        ),  # fmt: skip
        Node(
            "kb-presentations",
            "Presentation notes",
            "dataset",
            f"{kb}/{s.presentations_dir}",
            s.presentations_dir,
        ),  # fmt: skip
        Node(
            "kb-planning",
            "Goals, wishes and journal",
            "dataset",
            f"{kb}/{s.planning_dir}",
            s.planning_dir,
            local=True,
        ),  # fmt: skip
        Node("applications", "Application folders", "dataset", "drafts, frozen PDFs, postings"),
        Node("job-postings", "Job postings", "dataset", "the pool: every posting of every source"),
        Node("postings-commute", "Postings with commute", "dataset", "car and bike times added"),
        Node("ams-referrals-data", "AMS referrals", "dataset", "assigned postings, kept apart"),
        Node("kb-learning", "Talks and knowledge hub", "dataset", f"{kb}/Learning"),
        # actionables: what makes the owner act
        Node(
            "act-university",
            "Do the university work",
            "actionable",
            "University board: exams, submissions, deadlines",
            url=_project_url(s.university_project),
        ),  # fmt: skip
        Node(
            "act-day-plan",
            "Follow the day plan",
            "actionable",
            "Google calendar 'LifeOS'",
            url="https://calendar.google.com",
        ),  # fmt: skip
        Node(
            "act-job-assessments",
            "Pick jobs to apply for",
            "actionable",
            "Jobs page: apply / maybe / no",
            url="/jobs",
        ),  # fmt: skip
        Node(
            "act-applications",
            "Review and send applications",
            "actionable",
            "Applications board: CV and letter to review",
            url=_project_url(s.applications_project),
        ),  # fmt: skip
        Node(
            "act-tasks",
            "Approve and review AI work",
            "actionable",
            "LifeOS Tasks board: approve tickets, review results",
            url=_project_url(tasks_board),
        ),  # fmt: skip
        # second order: actionables and the control room as data for new actionables
        Node(
            "boards",
            "All boards",
            "dataset",
            "University, Applications, LifeOS Tasks",
            derived_from=("act-university", "act-applications", "act-tasks"),
        ),  # fmt: skip
        Node("control-room", "Process lights", "dataset", "this page: flows, lights", local=True),
        Node("control-explanation", "Problem explanation", "dataset", "what is wrong, what to do"),
        # technical foundation
        Node("pull-requests", "Pull requests", "source", "released by the assistant"),
        Node("app-live", "Running app", "dataset", "deployed branch"),
        Node("vault-remote", "Vault repository", "dataset", "private GitHub repo"),
        Node("claude-code-pc", "Claude Code on the PC", "source", "session transcripts"),
        Node("token-usage", "Token usage", "dataset", "Burned tokens chart"),
        Node("factory-boards", "Project boards", "source", "tickets of the factory projects"),
        Node("factory-sites", "Project sites", "dataset", "built and deployed by the factory"),
    ]
    nodes = [
        replace(n, group=VAULT if n.id in VAULT_TARGETS else n.group, ref=ref_of(n.id, n.kind))
        for n in nodes
    ]  # fmt: skip
    agents_on = s.agents_interval > 0 and bool(s.github_token)
    releases = agents_on and bool(s.app_repo)
    pc_on = bool(s.control_report_token)
    whatsapp_on = s.whatsapp_interval > 0 or bool(s.whatsapp_groups.strip())
    processes = [
        _daily(
            "moodle-sync",
            "Mirror Moodle courses",
            s.moodle_sync_at,
            inputs=("moodle",),
            outputs=("kb-moodle",),
            checks=("moodle",),
            mirror=True,
            run_path="/api/moodle/sync",
            description="Mirrors the Moodle courses and commits them as `moodle: …`.",
        ),  # fmt: skip
        (_job if s.teams_mail_interval > 0 else _daily)(
            "teams-mail",
            "Import Teams chats from Gmail",
            s.teams_mail_interval or s.teams_mail_sync_at,
            inputs=("gmail",),
            outputs=("kb-teams-chats",),
            checks=("google", "gmail"),
            mirror=True,
            description="Imports the Teams chats from Gmail and commits them as `teams-mail: …`.",
        ),  # fmt: skip
        Process(
            "teams-files",
            "Mirror Teams files from the PC",
            PC,
            "daily 07:00 and at logon",
            enabled=pc_on,
            inputs=("onedrive-pc",),
            outputs=("kb-teams-files",),
            warn_after=26 * HOUR,
            fail_after=3 * DAY,
            mirror=True,
            hint="On the PC: run deploy/teams-files-sync.cmd (or `lifeos teams-files sync "
            "--commit`). The PC must be on.",
            description="Mirrors the synced Teams document libraries on the PC into the vault.",
        ),  # fmt: skip
        Process(
            "whatsapp-listener",
            "Listen to the WhatsApp groups",
            EXTERNAL,
            "always on · heartbeat every 10 min",
            enabled=pc_on and whatsapp_on,
            inputs=("whatsapp",),
            outputs=("whatsapp-inbox",),
            warn_after=30 * MIN,
            fail_after=2 * HOUR,
            hint="On the server: `docker compose logs whatsapp`. Not linked or logged out: "
            "`docker compose stop whatsapp`, `docker compose run --rm whatsapp pair <phone>`, "
            "type the code on the phone, `docker compose up -d whatsapp`. See docs/vault.md.",
            description="A container of its own: a linked WhatsApp device that only reads. It "
            "keeps the messages and files of the groups in LIFEOS_WHATSAPP_GROUPS, never sends "
            "and never marks anything as read.",
        ),  # fmt: skip
        _job(
            "whatsapp-import",
            "Turn WhatsApp messages and files into notes",
            s.whatsapp_interval,
            inputs=("whatsapp-inbox",),
            outputs=("kb-whatsapp",),
            mirror=True,
            quiet_skips=("another WhatsApp import is running",),
            ai=("whatsapp-media",),
            description="Writes one note per group and month and commits them as `whatsapp: …`. "
            "Pictures and scanned PDFs are read by the AI, voice messages by Whisper on the "
            "server, documents by the text extraction; the files stay in the file store.",
        ),  # fmt: skip
        Process(
            "presentations",
            "Turn presentations into notes",
            MANUAL,
            "button",
            enabled=bool(s.ms_client_id and s.onedrive_folder and s.state_dir),
            inputs=("onedrive",),
            outputs=("kb-presentations",),
            checks=("onedrive",),
            warn_after=14 * DAY,
            mirror=True,
            run_path="/api/presentations/sync",
            description="Converts the presentations in OneDrive into notes.",
        ),  # fmt: skip
        _job(
            "uni-planner",
            "Turn course material into university tickets",
            s.uni_planner_interval,
            enabled=bool(s.github_token and s.university_project),
            inputs=("kb-moodle", "kb-teams-chats", "kb-teams-files", "kb-whatsapp"),
            outputs=("act-university",),
            checks=("github",),
            warn_after=3 * HOUR,
            fail_after=26 * HOUR,
            quiet_skips=("nothing new",),
            ai=("uni-planner",),
            reacts_to=("act-university",),
            reaction="comments",
            description="The AI turns new Moodle, Teams and WhatsApp material into tickets on the "
            "University board and keeps them current (never deletes, closes).",
        ),  # fmt: skip
        _job(
            "calendar-sync",
            "Copy appointments into the LifeOS calendar",
            s.calendar_sync_interval,
            inputs=("google-calendar",),
            outputs=("act-day-plan",),
            checks=("google",),
            description="Reads the input calendars and mirrors them into the calendar 'LifeOS'.",
        ),  # fmt: skip
        _daily(
            "calendar-planner",
            "Plan the coming days",
            s.planner_at,
            inputs=("google-calendar", "kb-planning"),
            outputs=("act-day-plan",),
            checks=("google",),
            ai=("calendar-planner",),
            description="The AI plans the coming days and writes its blocks to Google.",
        ),  # fmt: skip
        _job(
            "planner-queue",
            "Re-plan after changes",
            60 if s.calendar_sync_interval > 0 else 0,
            inputs=("google-calendar", "kb-planning"),
            outputs=("act-day-plan",),
            quiet_skips=("nothing queued",),
            ai=("calendar-planner",),
            description="Re-plans within a minute after wishes or changed appointments.",
        ),  # fmt: skip
        Process(
            "job-import",
            "Fetch job postings from devjobs.at",
            PC,
            "hourly and at logon",
            enabled=pc_on,
            inputs=("devjobs",),
            outputs=("job-postings",),
            # the PC is off at night; like the other PC tasks, warn only after a whole day
            warn_after=26 * HOUR,
            fail_after=2 * DAY,
            hint="On the PC: the task 'Job search import' runs hourly; "
            "`lifeos jobsearch import` starts it by hand. The PC must be on.",
            moved_to=ROOM_JOBS,
            description="Fetches devjobs.at from home (blocked for servers) and sends the "
            "postings to the server.",
        ),  # fmt: skip
        _job(
            "job-collect",
            "Collect and prefilter job postings",
            s.jobs_collect_interval,
            inputs=("job-boards",),
            outputs=("job-postings",),
            via="OpenStreetMap Nominatim",
            quiet_skips=("nothing new",),
            moved_to=ROOM_JOBS,
            description="Fetches the postings of the boards the server collects itself (a time "
            "budget per round), prepares the postings of all sources as each source needs and "
            "scores them against the job profiles.",
        ),  # fmt: skip
        _job(
            "commute",
            "Add driving times to postings",
            600 if s.ors_api_key else 0,
            inputs=("job-postings",),
            outputs=("postings-commute",),
            via="OpenRouteService",
            quiet_skips=("nothing to fetch",),
            moved_to=ROOM_JOBS,
            description="Fetches the minutes by car from the homes to the postings; the "
            "living scenarios are decided by them.",
        ),  # fmt: skip
        _job(
            "job-matcher",
            "Rate postings against the job profiles",
            600 if agents_on else 0,
            inputs=("postings-commute",),
            outputs=("act-job-assessments",),
            quiet_skips=("nothing to assess",),
            ai=("job-matcher",),
            moved_to=ROOM_JOBS,
            description="The AI stages, places split by the living scenarios: a prescreen of "
            "the best prefiltered postings, the assessment and the daily suggestions on the Jobs "
            "page.",
        ),  # fmt: skip
        _job(
            "ams-referrals",
            "Read and assess AMS referrals",
            60 if agents_on else 0,
            inputs=("ams",),
            outputs=("ams-referrals-data",),
            quiet_skips=("no referral waits",),
            ai=("ams-reader", "job-matcher"),
            description="Reads the referral letters of the employment service you upload on "
            "the Jobs page (tab AMS) and assesses their postings like recommended ones. They "
            "never enter the pool, and nothing is learned from them: you have to apply.",
        ),  # fmt: skip
        # the application cycle: you apply → the writer drafts → you review and send
        Process(
            "start-application",
            "Start an application",
            MANUAL,
            "'Apply' on the Jobs page",
            enabled=bool(s.github_token and s.applications_project),
            inputs=("job-postings", "ams-referrals-data"),
            outputs=("applications",),
            reacts_to=("act-job-assessments",),
            reaction="Apply",
            run_path=None,
            moved_to=ROOM_APPLICATIONS,
            hint="On the Jobs page: 'Apply' at a posting.",
            description="Opens the ticket in New on the applications board and the folder in "
            "Career/Applications with a snapshot of the posting.",
        ),  # fmt: skip
        _job(
            "application-writer",
            "Write CV and cover letter",
            s.agents_interval if agents_on else 0,
            job="agents",
            inputs=("applications",),
            outputs=("act-applications",),
            reacts_to=("act-applications",),
            reaction="Active",
            checks=("github",),
            ai=("application-writer",),
            # the writer moves when the circle takes over its tickets
            moved_to=ROOM_APPLICATIONS if s.application_circle else "",
            description="Takes applications you move to Active: researches, writes CV and "
            "cover letter into the folder and moves the ticket to In Review.",
        ),  # fmt: skip
        _job(
            "applications-board",
            "Archive sent applications",
            s.applications_interval,
            enabled=bool(s.github_token and s.applications_project),
            outputs=("applications",),
            checks=("github",),
            reacts_to=("act-applications",),
            reaction="Sent",
            moved_to=ROOM_APPLICATIONS,
            description="Reacts to Sent: moves the application to Sent, freezes the PDFs and "
            "hands it to the learning agent; forgets applications whose ticket was deleted.",
        ),  # fmt: skip
        _job(
            "applications-learning",
            "Learn from sent applications",
            LEARNING_INTERVAL if s.applications_interval > 0 else 0,
            enabled=bool(s.applications_project),
            inputs=("applications",),
            outputs=("applications",),
            moved_to=ROOM_APPLICATIONS,
            description="After an application was sent: an agent compares first draft, the "
            "owner's comments and the sent documents and reworks the knowledge folder of the "
            "applications. One application per round.",
        ),  # fmt: skip
        _job(
            "job-learning",
            "Learn from started applications",
            LEARNING_INTERVAL if s.applications_interval > 0 else 0,
            enabled=bool(s.applications_project),
            inputs=("applications",),
            outputs=("applications",),
            moved_to=ROOM_JOBS,
            description="After an application to a posting of the pool was started: compares "
            "the choice with the other suggestions of its living scenario and rewrites the "
            "section of the wishes that holds what the choices show. One application per round.",
        ),  # fmt: skip
        _job(
            "pair-learning",
            "Improve the pair that loses",
            PAIR_LEARNING_INTERVAL if s.applications_interval > 0 else 0,
            enabled=bool(s.applications_project),
            inputs=("applications",),
            outputs=("applications",),
            moved_to=ROOM_APPLICATIONS,
            description="Every application is written by two pairs (writer and editor) and the "
            "owner chooses one candidate. Counts his choices and, when one pair clearly loses, "
            "lets an agent make one change to it. Runs at most once a week.",
        ),  # fmt: skip
        _daily(
            "talk-gardener",
            "Grow the knowledge hub from talks",
            s.talk_gardener_at,
            inputs=("kb-learning",),
            outputs=("kb-learning",),
            quiet_skips=("no new talk notes",),
            description="Works the notes of the day's talks (connector LifeOS Talk) into the "
            "knowledge hub: one note per topic, tied to the skills of the job profiles, with "
            "neighbouring topics to go on with. Reports per profile what the talks show "
            "(Progress.md); your own levels and the profiles stay untouched.",
        ),  # fmt: skip
        _job(
            "agents",
            "Work on approved LifeOS tasks",
            s.agents_interval if agents_on else 0,
            outputs=("act-tasks",),
            reacts_to=("act-tasks",),
            reaction="Todo, KI: comments",
            checks=("github",),
            ai=(WORKFLOW_AGENTS,),
            description="Mirrors the board contracts and lets the agents (assistant, profile "
            "designer) take the tickets you approve.",
        ),  # fmt: skip
        # second order
        _job(
            "lifeos-manager",
            "Keep LifeOS running",
            s.manager_interval if s.github_token else 0,
            inputs=("boards", "control-room", "control-explanation"),
            outputs=("act-tasks",),
            reacts_to=("act-tasks",),
            reaction="comments",
            checks=("github",),
            quiet_skips=("nothing new", "waiting"),
            ai=("lifeos-manager",),
            second_order=True,
            warn_after=max(3 * s.manager_interval, 6 * HOUR),
            fail_after=max(6 * s.manager_interval, 26 * HOUR),
            description="The AI looks after the whole system. The watch (code) checks for new "
            "blocks, worse lights and your comments on its tickets; then a repair run follows "
            "(at most every 15 min): lift blocks whose cause is gone, fix faults, open a "
            "ticket for what needs you. Once a day, in the morning, an ideas run adds "
            "improvement proposals.",
        ),  # fmt: skip
        # technical foundation
        _job(
            "git-sync",
            "Sync the vault with GitHub",
            s.git_sync_interval,
            inputs=VAULT_TARGETS,
            outputs=("vault-remote",),
            run_path="/api/vault-sync/run",
            foundation=True,
            description="Commits, pulls and pushes the vault every few minutes.",
        ),  # fmt: skip
        _daily(
            "db-backup",
            "Back up the job database",
            s.jobs_backup_at or None,
            inputs=("job-postings",),
            foundation=True,
            description="Copies lifeos.db (postings, assessments, trace) to .lifeos/backup/ "
            "and keeps the last seven copies.",
        ),  # fmt: skip
        Process(
            "deployer",
            "Test and deploy released changes",
            HOST,
            "every few seconds",
            enabled=releases,
            inputs=("pull-requests",),
            outputs=("app-live",),
            warn_after=5 * MIN,
            fail_after=15 * MIN,
            foundation=True,
            hint="On the server: `systemctl status lifeos-deployer.timer`.",
            description="Tests and deploys the pull requests the assistant releases.",
        ),  # fmt: skip
        Process(
            "claude-usage",
            "Report Claude Code token usage",
            PC,
            "every 15 min and at logon",
            enabled=pc_on,
            inputs=("claude-code-pc",),
            outputs=("token-usage",),
            foundation=True,
            warn_after=26 * HOUR,
            fail_after=4 * DAY,
            hint="On the PC: `lifeos claude-usage install-autostart --env-file <env>` registers "
            "the task; `lifeos claude-usage report` sends now. The PC must be on.",
            description="Sends the tokens of your Claude Code sessions for the Burned tokens "
            "chart (numbers, model and project folder only).",
        ),  # fmt: skip
        Process(
            "software-factory",
            "Software factory: agents build the projects",
            EXTERNAL,
            "heartbeat every 10 min",
            enabled=pc_on and s.factory_report,
            inputs=("factory-boards",),
            outputs=("factory-sites",),
            foundation=True,
            warn_after=30 * MIN,
            fail_after=2 * HOUR,
            hint="On the server: `systemctl status factory-watchdog.timer`; details per project in "
            "`/srv/<project>/agent/state/watchdog.json`.",
            description="A separate system on the server: autonomous agents work the tickets of "
            "software projects, deploy them and look after themselves. LifeOS only shows the "
            "heartbeat of its watchdog: green = every project runs, red = a project has a "
            "problem (the message names it).",
        ),  # fmt: skip
        _job(
            "control-report",
            EXPLAINER,
            s.control_report_interval,
            inputs=("control-room",),
            outputs=("control-explanation",),
            second_order=True,
            warn_after=30 * MIN,
            fail_after=2 * HOUR,
            quiet_skips=("all green", "unchanged", "no agents/control-room.md", "daily limit"),
            ai=("control-room",),
            description="The AI explains the current problems at the top of this page; the "
            "LifeOS manager reads the explanation. The model is called only when the yellow "
            "and red lights change (or once a day while they persist), at most daily_limit "
            "times a day.",
        ),  # fmt: skip
    ]
    processes = [replace(p, ref=ref_of(p.id, "process")) for p in processes]
    return Catalog(nodes, processes)
