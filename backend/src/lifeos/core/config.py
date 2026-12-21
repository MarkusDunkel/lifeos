"""Runtime configuration, read from environment variables prefixed with ``LIFEOS_``.

Nothing personal or machine-specific lives in the code: paths, secrets and the
password hash all come from the deployment's ``.env`` file.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LIFEOS_", extra="ignore")

    vault_root: Path = Field(description="Absolute path to the vault directory.")
    session_secret: str = Field(min_length=32, description="Secret used to sign session cookies.")
    password_hash: str | None = Field(
        default=None, description="Argon2 hash of the login password (see `lifeos hash-password`)."
    )
    auth_disabled: bool = Field(
        default=False, description="Disable login entirely. Only for local development."
    )
    session_max_age_days: int = 30
    cookie_secure: bool = Field(
        default=False, description="Set the Secure flag on cookies (enable behind HTTPS)."
    )
    static_dir: Path | None = Field(
        default=None, description="Directory with the built frontend; served as SPA if set."
    )
    ors_api_key: str | None = Field(
        default=None,
        description="OpenRouteService API key: commute times (car, bike) from the homes to the "
        "postings, fetched by the worker job `commute`.",
    )
    github_token: str | None = Field(
        default=None,
        description="GitHub token (scopes: repo, project) for the boards and their agents.",
    )
    github_repos: str = Field(
        default="", description="Comma-separated repositories to mirror, e.g. `me/board,me/app`."
    )
    github_projects: str = Field(
        default="",
        description=(
            "Comma-separated Projects v2 boards as `owner/number` whose fields the ticket "
            "mirror shows, e.g. `me/3,me/4`. The first is the primary project (what a flat "
            "`project:` in a ticket file refers to). The applications board is always added."
        ),
    )
    github_project: str | None = Field(
        default=None, description="Deprecated single board; used when github_projects is empty."
    )
    files_root: Path | None = Field(
        default=None,
        description="Directory outside the vault for binary files that must not reach git "
        "(certificates, PDFs of sent applications, project sheet versions); default: a "
        "folder `files` beside the vault.",
    )
    state_dir: Path | None = Field(
        default=None,
        description="Directory outside the vault for connector tokens (e.g. `deploy/state`).",
    )
    ms_client_id: str | None = Field(
        default=None, description="Microsoft Entra app (personal accounts) for OneDrive."
    )
    onedrive_folder: str | None = Field(
        default=None, description="OneDrive folder whose presentations are mirrored."
    )
    presentations_dir: str = Field(
        default="Presentations",
        description="Folder in the knowledge hub that receives the presentation mirrors.",
    )

    moodle_url: str | None = Field(
        default=None, description="Moodle site, e.g. `https://moodle.example.edu`."
    )
    moodle_dir: str = Field(
        default="Moodle",
        description="Folder in the knowledge hub that receives the course mirrors.",
    )

    timezone: str = Field(
        default="UTC", description="Time zone for due dates, e.g. `Europe/Vienna`."
    )

    moodle_sync_at: str | None = Field(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description=(
            "Daily time (HH:MM, in LIFEOS_TIMEZONE) at which `lifeos worker` syncs Moodle and "
            "commits the result as `moodle: …`. Unset disables the daily job."
        ),
    )

    mcp_path_token: str | None = Field(
        default=None,
        min_length=32,
        description=(
            "Enables the MCP server at /mcp/<token>/ (study tools for ChatGPT and other "
            "assistants). Random, at least 32 characters (`lifeos secret`). Unset = MCP off."
        ),
    )

    talk_path_token: str | None = Field(
        default=None,
        min_length=32,
        description=(
            "Enables the talk MCP server at /talk/<token>/ (free talks about technology: "
            "look up the knowledge hub, keep notes). A connector of its own beside the study "
            "server. Random, at least 32 characters (`lifeos secret`). Unset = off."
        ),
    )
    talk_gardener_at: str | None = Field(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description=(
            "Daily time (HH:MM, in LIFEOS_TIMEZONE) at which `lifeos worker` lets the talk "
            "gardener work the day's talk notes into the knowledge hub and the progress of "
            "the job profiles. Unset disables the job."
        ),
    )

    git_sync_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between automatic vault syncs with its git remote (commit, pull --rebase, "
            "push) run by `lifeos worker`. 0 disables the sync, e.g. on a laptop clone."
        ),
    )

    jobsearch_import_token: str | None = Field(
        default=None,
        min_length=32,
        description=(
            "Bearer token for /api/jobsearch/import/* (the job importer on the PC). "
            "Random, at least 32 characters (`lifeos secret`). Unset = import disabled."
        ),
    )
    control_report_token: str | None = Field(
        default=None,
        min_length=32,
        description=(
            "Bearer token for /api/control/report/* (the PC tasks report their runs to the "
            "control room). Random, at least 32 characters (`lifeos secret`). Unset = the PC "
            "processes show as not set up."
        ),
    )
    factory_report: bool = Field(
        default=False,
        description="Show the software factory (a separate system on the server) in the control "
        "room; its watchdog reports a heartbeat with LIFEOS_CONTROL_REPORT_TOKEN.",
    )
    university_project: str | None = Field(
        default=None,
        description="Projects v2 board for university tasks as `owner/number` "
        "(boards/university.md in the vault). The study planner keeps it up to date.",
    )
    uni_planner_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between checks of the study planner in `lifeos worker` "
            "(agents/uni-planner.md): new Moodle and Teams material → tickets on the "
            "University board. It calls the model only when there is something new. 0 = off."
        ),
    )
    manager_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between runs of the LifeOS manager in `lifeos worker` "
            "(agents/lifeos-manager.md): reads the boards and the control room, fixes what it "
            "can, opens tickets in LifeOS Tasks for the rest. Each check is code only; the "
            "model runs for new events (repair, cooldown in the agent file) and once a day "
            "(ideas, `ideas_at`). 0 = off."
        ),
    )
    control_report_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between checks of the AI supervisor in `lifeos worker` "
            "(agents/control-room.md): it explains yellow and red processes in the control "
            "room, calling the model only when the problems change. 0 = off."
        ),
    )
    jobsearch_evaluate_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between job evaluation runs of `lifeos worker` (pre-filter and rating of "
            "newly imported postings). 0 disables the job."
        ),
    )

    extensions: str = Field(
        default="",
        description=(
            "Comma-separated extensions to load, each `module:callable` (the callable gets the "
            "settings and returns a `lifeos.core.extensions.Extension`), e.g. private job "
            "sources. The module must be importable (PYTHONPATH)."
        ),
    )
    jobs_collect_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between rounds of the worker job `job-collect`: list the job sources "
            "the server collects itself (extensions), fetch new postings (a time budget per "
            "round), prepare them (the steps each source asks for) and score them with the "
            "prefilter. 0 = off."
        ),
    )
    jobs_fetch_budget: int = Field(
        default=180, ge=10, description="Seconds a `job-collect` round may spend fetching."
    )
    jobs_backup_at: str = Field(
        default="",
        description=(
            "Time of day (HH:MM, LIFEOS_TIMEZONE) of the nightly copy of `lifeos.db` to "
            "`.lifeos/backup/` (the last 7 are kept), e.g. `03:30`. Empty = off."
        ),
    )
    applications_project: str | None = Field(
        default=None,
        description=(
            "Projects v2 board for job applications as `owner/number` "
            "(`lifeos applications setup-board` creates it)."
        ),
    )
    applications_repo: str | None = Field(
        default=None,
        description="Private repository for application issues; default: first of github_repos.",
    )
    applications_interval: int = Field(
        default=0,
        ge=0,
        description="Seconds between board checks of `lifeos worker` for applications; 0 = off.",
    )
    daily_picks_at: str | None = Field(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description=(
            "Daily time (HH:MM, in LIFEOS_TIMEZONE) at which `lifeos worker` moves the "
            "applications waiting in New to Active and then picks the next postings to apply to "
            "(block `daily-picks` of the control room). Unset disables the job."
        ),
    )
    application_circle: bool = Field(
        default=False,
        description=(
            "Tickets that arrive in Active go to the application circle (research, strategy, "
            "CV, letter and a manager; shown in control room v2) instead of the application "
            "writer. Off: the writer works as before."
        ),
    )

    agents_interval: int = Field(
        default=0,
        ge=0,
        description=(
            "Seconds between rounds of the AI teammates in `lifeos worker`: mirror the board "
            "contracts (`boards/` in the vault) to GitHub, then let agents (`agents/`) take "
            "tickets in their columns. 0 = off. Needs LIFEOS_GITHUB_TOKEN."
        ),
    )

    agents_eur_per_usd: float = Field(
        default=0.9,
        gt=0,
        description="Exchange rate for the cost shown in agent reports (API prices are in USD).",
    )

    api_credit_usd: float = Field(
        default=0.0,
        ge=0,
        description=(
            "Monthly API credits that come with the owner's Claude plan (USD). With them and "
            "ANTHROPIC_API_KEY (a key of the Console organization the plan is linked to), "
            "agents with `billing: subscription` also use the API: when the subscription is "
            "at its limit, when it is busier than LIFEOS_API_RELIEF_AT, and to use the "
            "credits up before they refresh. 0 = subscription only."
        ),
    )
    api_credit_day: int = Field(
        default=1,
        ge=1,
        le=31,
        description="Day of the month the plan is paid and its API credits refresh.",
    )
    api_relief_at: float = Field(
        default=0.8,
        gt=0,
        le=1,
        description=(
            "Share of any subscription usage window (5 hours, week, per model) above which "
            "agents move to the API credits, so the owner's own sessions keep room."
        ),
    )

    claude_command: str = Field(
        default="claude",
        description=(
            "Command that starts Claude Code, for agents with `billing: subscription` (they "
            "run `claude -p` with CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`)."
        ),
    )

    public_url: str = Field(
        default="",
        description="Where LifeOS is reachable (e.g. https://lifeos.example.org); agents link "
        "their reports to it, e.g. to the review page of what they made.",
    )

    app_repo: str = Field(
        default="",
        description=(
            "owner/name of this app's GitHub repository. With it, pull requests the assistant "
            "opens for a ticket are tested, merged into LIFEOS_DEPLOY_BRANCH and deployed by "
            "the host deployer (ops/deployer.sh) when the ticket goes to review."
        ),
    )

    deploy_branch: str = Field(
        default="main",
        description="The branch the server runs; the assistant's pull requests are merged into it.",
    )

    claude_timeout: int = Field(
        default=900,
        gt=0,
        description="Seconds one Claude Code call of an agent may take before it is stopped.",
    )

    google_client_id: str | None = Field(
        default=None,
        description="Google OAuth client (type Web) for the calendars. Redirect URI: "
        "<LIFEOS_PUBLIC_URL or this host>/api/calendar/google/callback.",
    )
    google_client_secret: str | None = Field(default=None, description="Its client secret.")
    planning_dir: str = Field(
        default="Planning",
        description="Folder in the knowledge hub for calendars, goals, plans and the journal.",
    )
    teams_dir: str = Field(
        default="Teams",
        description="Folder in the knowledge hub for Teams messages (and the PC's Teams files).",
    )
    teams_mail_sync_at: str | None = Field(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Daily time (HH:MM, LIFEOS_TIMEZONE) at which `lifeos worker` imports the "
        "Teams messages from Gmail (read-only) and commits them as `teams-mail: …`.",
    )
    teams_mail_interval: int = Field(
        default=0,
        ge=0,
        description="Seconds between Teams mail imports of `lifeos worker`; overrides "
        "LIFEOS_TEAMS_MAIL_SYNC_AT when > 0. 0 = use the daily time.",
    )
    whatsapp_dir: str = Field(
        default="WhatsApp",
        description="Folder in the knowledge hub for the messages of WhatsApp groups.",
    )
    whatsapp_groups: str = Field(
        default="",
        description="Comma-separated JIDs of the WhatsApp groups the listener keeps "
        "(`…@g.us`; `whatsapp groups` in the listener container lists them). Nothing else "
        "of the account is stored.",
    )
    whatsapp_interval: int = Field(
        default=0,
        ge=0,
        description="Seconds between WhatsApp imports of `lifeos worker` (listener events → "
        "notes, media → text), committed as `whatsapp: …`. 0 = off.",
    )
    whatsapp_media_seconds: int = Field(
        default=240,
        ge=0,
        description="Seconds one import may spend on reading pictures, documents and voice "
        "messages; the rest follows in the next runs, so other jobs are not held up.",
    )
    whatsapp_whisper_model: str = Field(
        default="large-v3-turbo",
        description="faster-whisper model for voice messages (runs on the CPU; needs the "
        "optional dependency `voice`). Smaller and faster: `small`. Empty = off.",
    )
    calendar_sync_interval: int = Field(
        default=0,
        ge=0,
        description="Seconds between calendar syncs of `lifeos worker` (inputs → mirror in the "
        "LifeOS target calendar). 0 = off.",
    )

    planner_at: str | None = Field(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Daily time (HH:MM, LIFEOS_TIMEZONE) at which the AI day planner re-plans "
        "the coming days (agents/calendar-planner.md). Wishes and 'plan again' are handled "
        "within a minute whenever the calendar sync is on. Unset = no daily run.",
    )

    @property
    def github_project_list(self) -> list[str]:
        refs = [r.strip() for r in self.github_projects.split(",") if r.strip()]
        if not refs and self.github_project:
            refs = [self.github_project]
        if self.applications_project:
            refs.append(self.applications_project)
        return list(dict.fromkeys(refs))

    @property
    def files_dir(self) -> Path:
        """The file store: ``files_root`` or a folder ``files`` beside the vault."""
        return self.files_root or self.vault_root.parent / "files"

    @property
    def github_repo_list(self) -> list[str]:
        return [r.strip() for r in self.github_repos.split(",") if r.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
