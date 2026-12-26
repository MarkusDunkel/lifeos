# Architecture

## Four tiers of data sensitivity

| Folder | Contents | Versioning | Leaves the machine? |
|---|---|---|---|
| `app/` | Code only, generic agent templates, docs | git, public GitHub | yes (public) |
| `vault/` | All personal content | git; pushed **only** to its own private sync repository (a pre-push hook rejects every other target) | only to that private repository |
| `files/` | Binary files that must never reach git: certificates, the PDFs of sent applications, published project sheet versions (`LIFEOS_FILES_ROOT`) | none | no |
| `deploy/` | `.env` (session secret, password hash, API keys), `state/` (connector tokens), `ssh/` (vault deploy key), compose overrides | none | no |

The app never contains personal data, paths or tokens — everything specific comes from
`deploy/.env`. CI runs gitleaks to catch accidental secrets.

GitHub Issues are a deliberate exception: ticket content lives in a *private* GitHub
repository so the board can be used from anywhere and agents can be assigned work.
Highly sensitive material belongs in notes or the knowledge hub, not in issues.

PowerPoint files live in the user's OneDrive (so they open in PowerPoint for the web);
the vault only mirrors their text. LifeOS reads OneDrive and never writes to it.
Moodle course materials follow the same rule: Moodle keeps the files, the vault their text.

Google Calendar is the second deliberate write exception: LifeOS reads the chosen input
calendars and writes only into the calendar "LifeOS" it created itself. The OAuth scope
`calendar.app.created` makes Google enforce this; all other calendars are read-only
(`calendar.events.readonly`). See "Planning" below.

## Runtime

```
Browser / PWA ──HTTPS── web (FastAPI + static React build) ──┐
                                                              ├── /vault (bind mount)
                        worker (jobs, schedules, agents) ─────┘
```

- **web** serves the API under `/api` and the single-page app for every other path, so
  client-side routes survive reloads.
- **worker** (`lifeos worker`, compose profile `worker`) runs scheduled jobs from the same
  image (see below). Planned: more connector syncs and Claude agents.
- **SQLite**: the knowledge search index lives in memory and is rebuilt from the files.
  The one database on disk is `.lifeos/lifeos.db` (`lifeos.core.db`) for bulk machine data
  that files cannot carry well, so far the pool of job postings with its assessments. Each module owns tables with
  its prefix and brings its schema as numbered steps (`schema_versions`); WAL mode lets web
  and worker share it. Unlike a cache it is **not reproducible** (offline postings cannot be
  fetched again); the worker job `db-backup` copies it nightly to `.lifeos/backup/`
  (`LIFEOS_JOBS_BACKUP_AT`, seven copies kept).
- **Extensions** (`lifeos.core.extensions`): code outside this public repository, listed in
  `LIFEOS_EXTENSIONS` as `module:callable` and mounted read-only at `/private`
  (`LIFEOS_PRIVATE`, default `../private`; the deployer pulls its checkout on every deploy).
  An extension can add job sources. A broken one is logged and skipped.

## Vault sync

The hosted app and a laptop work on separate clones of the vault. A private git
repository is the hub between them and doubles as off-site backup:

```
server: web + worker ── vault clone ──auto──▶ private vault repo ◀──pull/push── laptop clone
```

- The worker runs `GitSync` every `LIFEOS_GIT_SYNC_INTERVAL` seconds: commit everything,
  `git fetch`, rebase onto the remote if it moved, push. Status goes to
  `state/git-sync.json`; `GET /api/vault-sync/status` reads it, `POST /api/vault-sync/run`
  syncs now. `lifeos git-sync` does one run from the shell.
- Conflicts stay rare because every file has a single writer (the user or the app). If a
  rebase conflicts anyway, it is aborted, nothing is pushed and the status stays
  `conflict` until a human resolves it on the server.
- On the laptop the interval stays 0; the user pulls before and pushes after working.
- The pre-push hook (`init-vault`) blocks every push unless the URL is allowed explicitly:
  `git config --add lifeos.allowedPushUrl <url>`.

### Commit messages

Writers that know what they changed commit their own paths right away
(`GitSync.commit_paths`), so the vault history shows who changed what:

| Prefix | Writer |
|---|---|
| `moodle:` | daily Moodle job, e.g. `moodle: 3 new, 2 updated` with courses and files in the body |
| `study:` | end of a study session, e.g. `study: Spanish – 15 answers, 12 correct`; unfinished sessions are committed by the sync job as `study: … (session not ended)` |
| `application:` | applications: new ticket folder, abandoned applications |
| `agent(<name>):` | a run of an AI teammate: its run log and outputs, e.g. `agent(application-writer): #12 done – Company`, body `Refs owner/repo#12` |
| `lifeos: auto-sync` | the periodic sync, collecting everything else (e.g. edits in the web app) |

Future writers (OneDrive, tickets, study progress, agents) follow the same pattern.
`git log --grep "^moodle:"` lists only the Moodle updates.

### Worker jobs

| Job | Schedule | Setting |
|---|---|---|
| `moodle-sync` | daily at a local time; missed runs are caught up, failures retried hourly (max. 3 per day) | `LIFEOS_MOODLE_SYNC_AT=05:00`, `LIFEOS_TIMEZONE` |
| `applications-board` | every N seconds: close/reopen on outcome columns, roll back deleted tickets | `LIFEOS_APPLICATIONS_INTERVAL` |
| `agents` | every N seconds: mirror board contracts, AI teammates take their tickets | `LIFEOS_AGENTS_INTERVAL` |
| `calendar-sync` | every N seconds: input calendars → mirrors in "LifeOS", queue a re-plan when appointments in the horizon changed | `LIFEOS_CALENDAR_SYNC_INTERVAL` |
| `planner-queue` | every minute (with the calendar sync): run the day planner for queued wishes, "plan again", changed goals or appointments | `LIFEOS_CALENDAR_SYNC_INTERVAL` |
| `calendar-planner` | daily at a local time: re-plan the next 7 days | `LIFEOS_PLANNER_AT=17:30` |
| `pair-learning` | hourly check; a run at most once a week and only after new choices of the owner (block `pair-learning`) | with `LIFEOS_APPLICATIONS_INTERVAL` |
| `git-sync` | every N seconds | `LIFEOS_GIT_SYNC_INTERVAL` |
| `control-report` | every N seconds: the AI supervisor explains yellow and red processes (calls the model only when the problems change) | `LIFEOS_CONTROL_REPORT_INTERVAL` |
| `lifeos-manager` | every N seconds: the watch of the LifeOS manager (code only); a repair run for unexplained lights and other events (cooldown), a daily ideas run | `LIFEOS_MANAGER_INTERVAL=120` |

The last run of every job (plus its last 20 runs) is kept in `state/jobs.json`
(`GET /api/jobs/status`) and saved after each job, so a restart – also in the middle of a
tick – neither repeats nor forgets a daily job. The worker runs one job at a time and writes
a heartbeat to `state/worker.json` (`{at, running: {job, since}}`), renewed every 30 s while
a job runs.

### Control room

`/control` shows every process that feeds LifeOS – worker jobs, the PC tasks, manual syncs
and the host deployer – as a flow diagram (sources → processes → datasets → actionables) and a table.
The catalog (`modules/control/catalog.py`) knows each process's place, trigger and
deadlines; the traffic lights are fixed rules evaluated on request (`GET
/api/control/status`): red for a failed run, a missing precondition (e.g. the Google token
lacks the Gmail permission) or a last success older than the deadline; yellow when late or
skipped. Interval jobs warn after 3 and fail after 6 intervals (at least 5/15 min), daily
jobs warn 1 h and fail 4 h after their slot. A stopped worker (no heartbeat for 10 min) turns
every worker job red. A long run does not: the job shows as running, and a job that was fine
when that run began is yellow ("waiting: the worker is busy with …") instead of overdue.

The status has to load when something else is broken: state files are read tolerantly, and a
part that cannot be read (agent settings, actionable inputs, manager notes) becomes a yellow
system check instead of an error. Numbers in an agent's front matter (`daily_limit`, …) are
checked when the file is read; a file with a bad one is reported on the agents page and left
out. The web app keeps a status for 15 s.

- PC tasks (`jobsearch autorun`, `teams-files sync`) report each run to
  `POST /api/control/report/<process>` with `LIFEOS_CONTROL_REPORT_TOKEN` (stored in
  `state/pc-jobs.json`); without the token they show as not set up.
- PC tasks update their own copy of the app first (`lifeos.core.self_update`, for
  `teams-files sync`, `jobsearch autorun`, `claude-usage report`): `git fetch` of
  `LIFEOS_DEPLOY_BRANCH` from their env file (default `main`) and a fast-forward, only when
  the checkout is on that branch without uncommitted changes or local commits; `uv sync
  --frozen --extra pc --inexact` first when `pyproject.toml`/`uv.lock` changed (on failure back to the old
  commit). After an update the task restarts itself on the new code. Otherwise it runs
  unchanged. Each report carries the commit and the update result; the control room shows
  it next to the server's commit (from the deployer heartbeat) and turns a task yellow when
  its update was skipped or failed. `LIFEOS_PC_SELF_UPDATE=false` switches it off.
- The details of a block open in a panel and are part of the address
  (`/control?sel=p:<process>`, `c:<system check>` or a node id), so other pages link to them.
- "Run now" on a worker job writes `state/job-requests.json`; the worker runs it at its next
  tick (after the job it is running). The status reports the open requests per process.
  Manual syncs call their own endpoints.
- The host deployer writes `state/deploy/heartbeat.json` on every run (time and the
  commit the server runs).
- The AI supervisor (`agents/control-room.md` in the vault: `model`, `billing`,
  `daily_limit`, `language`) only explains; it writes `state/control-report.json` and
  creates no tickets or notifications.
- Knowledge folders written by a mirror process carry a marker in the tree and a notice
  above each note: hand edits there are overwritten by the next sync.
- Every flow ends in an **actionable** (catalog node kind `actionable`: University board,
  day plan, job assessments, applications board, LifeOS Tasks). Its light is the light of
  the process making it, at least yellow when a process further upstream is late or failing
  (`modules/control/trust.py`). The panel lists what it is based on: when each input was
  last updated and how much new material its maker has not considered yet.
- Actionables are datasets too. Processes with `second_order=True` read them (and the
  control room itself) and make new actionables; they are drawn in a row below the main
  flow that starts in column 2 (under the vault box) and ends in the actionable column. A
  dataset with `derived_from` (e.g. `boards`, made of the board actionables) takes the worst
  light of its parts.
- Processes with `foundation=True` (vault sync, deployer, ticket copy) are drawn in a band
  below the flow: monitored like the rest, but they end in no actionable.
- **Burned tokens** (second tab below the flow, `GET /api/control/tokens?range=24h|7d|30d`):
  stacked bars of the tokens processed (input, cache reads and writes, output) in three modes.
  - `auto`: runs on the server on its own. These are scheduled worker jobs, including board
    agents that react to tickets.
  - `semi`: needs the owner. This covers "Run now", anything the web app starts, planner
    re-plans after a wish or changed goals, and PC tasks.
  - `interactive`: Claude Code sessions on the PC.

  Every model call (`AnthropicLlm` and `ClaudeCode.call`) appends one line to
  `state/tokens.jsonl` (`core/tokens.py`). Process and mode come from a context variable: the
  scheduler sets it per job, the web app defaults to `semi`, and the board agents add their
  name as detail. The PC task `claude-usage` (`lifeos claude-usage report`, registered with
  `install-autostart --env-file …`, every 15 min) reads `~/.claude/projects/**/*.jsonl` and
  counts each message id once. It only reads files that changed since its last run, and posts
  hourly totals per transcript to `POST /api/control/report/claude-usage/tokens` (report
  token). The server stores them in `state/tokens-interactive.json`, where a resent bucket
  replaces the old one. Only numbers, the model and the project's folder name leave the PC.
  LifeOS's own headless calls (`--no-session-persistence`, `lifeos-claude-*` working dirs)
  are not counted twice.

### LifeOS manager

`lifeos-manager` (`modules/manager/service.py`, agent file `agents/lifeos-manager.md`, needs
`billing: subscription`) looks after the whole system. It has a goal instead of a list of
cases: every yellow or red light in the control room is fixed, or explained by the manager
(verified cause plus a time by which it is green again), or covered by an open ticket for the
owner. The code builds the picture: the control room status, every item of every board
(`LIFEOS_GITHUB_PROJECTS`, applications, University) with fields and recent comments, the
manager's own earlier tickets and its earlier explanations. Two beats decide whether the
model runs:

- The **watch** (every check, code only) looks for work: a light that is yellow or red
  without a valid explanation (none yet, its time is up, it is worse than explained, or the
  ticket that covered it was closed), a ticket that became `AI = blocked`, a pull request
  that went live for an unfinished ticket (`.lifeos/agents/releases.json`; the run checks
  its follow-ups), an owner's comment on one of the manager's tickets. Any of these starts a
  **repair run**, at most one model run per `repair_cooldown_minutes` (agent file, default
  15); it may not create proposals.
- The **ideas run**, once a day from `ideas_at` (agent file, default 07:00 local time),
  looks at everything and may add proposals.

State in `.lifeos/agents/lifeos-manager.json` (`watch.explained`, `watch.attempts`); the
control room shows each explanation next to its process. Every run on a light that stays
yellow or red counts as an attempt; on the third (`MAX_ATTEMPTS`) the manager is told to open
a `needs_you` ticket, and the code opens one itself if it does not. A `needs_you` ticket lists
the processes it covers; while it is open they count as explained (for a day, then looked at
again), and closing it starts the attempts anew.

Before Claude Code runs, the code copies `.lifeos/agents/*.json` to
`.lifeos/backups/lifeos-manager/<time>/` (the last 20) and writes the run marker
`.lifeos/agents/runs-lifeos-manager.json`, so the host deployer does not restart the worker
under it. Claude Code runs with every tool directly in the vault (`access: full`), keeps its
cases in `agents/lifeos-manager/notes.md` and may fix vault files and state itself. It answers
with `explanations` and actions the code checks and applies: `unblock` (clears
`AI = blocked`), `run_now` (a worker job, via `state/job-requests.json`), `comments`,
`create_tickets` in the inbox (`needs_you` → Responsible = owner; `proposal` → the assistant,
capped by `max_open_proposals`), and `pull_requests` against the deploy branch: for each the
code adds a receipt ticket directly in the review column of the inbox board and hands it to
the release pipeline (`Releases.record`): tests, merge, deployment, rollback when the
deployment fails, undo when the owner moves the receipt to the discard column. It never
moves, closes or deletes tickets and skips tickets with `AI = running`. Changed files, the
run log `agents/lifeos-manager/runs.md` and the step log are committed as
`agent(lifeos-manager): …`.

### Study planner

`uni-planner` (`LIFEOS_UNI_PLANNER_INTERVAL`, agent file `agents/uni-planner.md`, board
`LIFEOS_UNIVERSITY_PROJECT`) reads new Moodle mirrors and facts, Teams messages and Teams
files (incrementally, by note revision, up to a character budget per run) plus every ticket
of the University board with the owner's comments, and lets the model create, change, close
or comment tickets (`modules/tasks/planner.py`). It never deletes. New tickets go to `New`;
each change gets a comment with its reason; comments of the owner are binding corrections.
It only calls the model when something is new, at most `daily_limit` times a day.
The model also sets a `Start` date per task (by kind and size, learning from an
`experience` list of earlier outcomes); the code, without a model call, moves a Todo ticket
to In Progress when its start is reached, and does not move it forward again after the
owner moved it back (the next run sets a new start). Tickets past their due date and
tickets without a start trigger a run once a day. Exam tickets (test, Klausur, Prüfung,
exam, quiz in the title) whose start is reached or that are due within four weeks are
checked against the hand-written question banks (`knowledge/Studium/**/* - Prüfen.md`):
the model gets the banks and the Moodle mirror paths, adds a hint with sources when none
fits and links the bank once it exists. It never writes a bank itself. A ticket triggers
this check again only when it enters the window or the set of banks changes. Moodle syncs from the web app and the
worker exclude each other through a file lock. Only one machine should sync Moodle (the
server): the mirror's state (`.lifeos/moodle/state.json`) is not versioned.

Server setup: create a deploy key with write access for the private repository only, put
it at `deploy/ssh/id_ed25519` with GitHub's host key in `deploy/ssh/known_hosts`, use an
SSH remote URL (`git@github.com:<owner>/<repo>.git`), set `LIFEOS_GIT_SYNC_INTERVAL` in
`deploy/.env` and start with `COMPOSE_PROFILES=worker docker compose up -d`.

## Job search

Job postings come from devjobs.at. It blocks data-centre IPs, so the **importer runs on
the user's PC** (`lifeos jobsearch import`) and sends postings to the server:

1. Fetch `robots.txt` (stop if posting pages are disallowed) and `sitemap-job.xml`, which
   lists every active posting. Search pages (`/jobs/search?`) are never requested.
2. `POST /api/jobsearch/import/diff` with all ids: the server answers with the unknown ones
   and marks known postings that left the sitemap as gone.
3. Fetch only the unknown posting pages (`/job/<id>`), at least one second or twice the
   response time apart, and parse their JSON-LD `JobPosting`. devjobs.at's Cloudflare
   challenges non-browser clients, so requests go through a real Edge window (Playwright,
   off-screen, persistent profile under `%LOCALAPPDATA%\LifeOS\jobsearch\browser-profile`;
   headless Edge is stopped by the challenge). Without the `pc` extra it falls back to
   `curl`. If devjobs.at still refuses, the import stops and reports it.
4. `POST /import/postings` in batches, then `POST /import/finish` with the run's stats.

The import routes accept `Authorization: Bearer <LIFEOS_JOBSEARCH_IMPORT_TOKEN>` (and only
they do); the PC reads `LIFEOS_JOBSEARCH_SERVER_URL` and the same token. The server keeps
the postings in the pool (see below). An interrupted import
continues on the next run because the server knows what it already has. Network trouble
and a restarting server (502–504) are retried with growing pauses; a refusal is not.

**Duplicates.** Company and title are normalised (legal forms, gender suffixes such as
`(m/w/d)` or `:in`, punctuation). A new posting that matches an active one in a shared city
gets `duplicateOf` (the leading active posting of the job: one of the curated board
devjobs.at first, `SOURCE_PRIORITY`, then the earliest); one that matches only offline
postings gets `repostOf`. When the leading posting of a job goes offline, its next
duplicate takes over. Postings offline for a year (365 days) are deleted at the end of an import.

**Daily run on the PC.** `lifeos jobsearch install-autostart --env-file <deploy/.env>`
registers a Windows scheduled task (logon, wake from sleep, hourly; current user, no admin,
`pythonw` without console) that runs `lifeos jobsearch autorun`. The autorun stays quiet
if another run is active, the user snoozed it, the server is unreachable or today's import
is complete; otherwise it asks with a notification (Import now / In 1 hour / Not today;
`win11toast` from the optional `pc` extra, a message box as fallback) and reports the
result. If devjobs.at refuses the importer it stops for the day. Log and state live in
`%LOCALAPPDATA%\LifeOS\jobsearch`. `uninstall-autostart` removes the task.

## Job pipeline: sources, one pool, the AI stages

Every job board is a **source** (`modules/jobsearch/source.py`) and feeds the same pool; a
source only differs in how it is collected and in the preparation its postings need:

- `collect`: `pc` – an importer pushes the postings (devjobs.at, above) – or `server` – the
  worker lists and fetches them itself (`JobSource.listing()` → ids with last change,
  `fetch(id)` → posting and facts such as job level, home office, agency). Server sources
  come from extensions (`Extension.job_sources`); the app itself stays source-neutral,
- `steps`: preparation steps by name – `geocode` (coordinates for place names, OpenStreetMap
  Nominatim, each place once, cached in `job_geo`) and `skills_from_text` (the skill list
  from the text, with a vocabulary of the skill lists other sources publish plus the
  profiles' terms).

**Sources are never compared with each other.** They publish postings of different
maturity, so their scores are not calibrated against each other: the source label stays on
a posting to the very end (catalogue, assessment, suggestion, dashboard). They are not
rationed either: the places of the AI stages are split by living scenario, and a criterion of
the control room shows how many suggestions each board brings (contract J6). The only logic across
sources is duplicate detection (the preferred board leads).

**The pool** (`modules/jobsearch/store.py`, tables `job_…` in `lifeos.db`): one row per
posting with its life (`first_seen`, `gone_at`; kept for a year after going offline), the
posting as JSON, the source's facts, duplicate links, the prefilter result, the score of the
reading and the application ticket. Beside it `job_assessments`, `job_trace` (what the AI
stages decided, with the version of the inputs), `job_suggestions`, `job_runs`, `job_findings`
and `job_metrics`. `lifeos jobsearch migrate` once moves the files of earlier versions
(`.lifeos/jobsearch/index.json`, `postings/`, `assessments/`) into it.

**Stages**, the same for every posting:

1. **collect** – pushed by an importer or fetched by the worker job `job-collect` (every
   `LIFEOS_JOBS_COLLECT_INTERVAL` seconds: list every 6 h, fetch the newest unfetched
   postings paced by the source's `min_delay` for at most `LIFEOS_JOBS_FETCH_BUDGET`
   seconds; a refusal stops the source for the round, an empty listing is refused),
2. **prepare and place** – the source's steps, then code works out the living scenario (below). Only
   the place decides here; a keyword fit is kept for sorting the catalogue,
3. **reading** (block `prescreen`) – a cheap model reads the whole text of every posting in a
   living scenario once and scores it; in doubt it scores higher. From `read_mark` on it goes on,
4. **assessment** – everything that passed, without a limit per day; `sample_slots` a day go to
   postings the reading *sorted out*, to see whether it is too strict; "no" only for hard knock-outs,
5. **suggestions** – every "apply" and every "maybe" from `maybe_fit` on (`job_suggestions`). The
   owner may start an application himself,
6. **daily picks** – every night the board of the applications is filled from them (below).

Nothing is rationed per day, source or scenario. A round of the job matcher has a time budget
(`round_minutes`, the reading at most half of it) and makes `parallel` model calls side by side, so
the worker's other jobs get their turn; what is left goes on in the next round. The order is the
score plus the `points` of the living scenario.

**In control room v2** the job search is a chain of its own (`modules/room/defaults/Job
search/`, the vault's `Projects/LifeOS/Control Room/Job search/`): job boards → prefilter →
prescreen → selection → assessment → suggestions, handing over to "Start an application" of
the application chain. Its blocks hold the settings (`read_mark`, `maybe_fit`,
`sample_slots`, `manual_limit`, `round_minutes`, `parallel` in Selection; model, effort and `max_searches` in Assessment) and the prompts of prescreen and
assessment; `agents/job-matcher.md` only fills in what a block leaves empty
(`career/matcher.py: configured`). The contracts J1 to J6 are about **days**
(`subject: day`; the room stores the day as the ticket, `yyyymmdd`): after every round of
`job-collect` and `job-matcher` `career/jobroom.py` checks them – every board brought new
postings, the prefilter keeps up, no posting stays unread, assessments do not
fail and every good posting is suggested. J9 is the
day contract of the daily picks. J7 is
per application: started from a posting of the pool, whether it had been suggested and whether it was picked
automatically. In the page the jobs row ends at "Start an application" of the applications row.
The old `/control` shows these processes as moved.

**Daily picks** (`career/dailypicks.py`, worker job `daily-picks` at `LIFEOS_DAILY_PICKS_AT`,
block `daily-picks`): one run a night looks again at what lies in New when the profiles or wishes
changed, moves the top `write_per_day` tickets to Active (only until `review_places` lie in Active and
In Review), and only then fills New up to `board_places`, so the owner has a day to sort out a pick.
What is left in New competes again with the whole pool; what loses is **parked**
(`Applications.park`): ticket closed, board item archived, posting back in the pool, and the same
ticket returns when it is picked again. Then New is lined up in writing order (`line_up`: his own
applications, the best of each region in `lead_regions`, the rest by score). The order is
remembered; when the owner dragged tickets, his order counts for the next night. `career/selection.py` chooses: the score is
the fit plus the `points` of the scenario; every `region` without a posting in New gets a place for
its best "apply", the rest goes to the best of all; a "maybe" only fills what is left and is only
written when the owner pulls it up. A verdict made under other profiles or wishes (`Matcher.basis`) is assessed
again first. A model only leaves out candidates that are the same job as, or at the same company
as, an application of the owner. What the owner puts in **Declined** never comes back; what lies in
**Not now** for `away_days`, or was deleted that long ago, competes again. He may also say so in a
comment (`applications/sorting.py`, read by a small model in the board job). The state
(`.lifeos/applications/daily-picks.json`) makes a broken run go on where it stopped.

The **Jobs** page has the tabs Suggestions, AMS, Catalogue (every posting of every source),
Map and Dashboard.

## Tickets: one repository, several projects

All tickets are issues in **one** private repository (`LIFEOS_GITHUB_REPOS`). Projects v2
boards group them by purpose (`LIFEOS_GITHUB_PROJECTS`, e.g. "LifeOS Tasks"; the
applications board is added automatically). An issue lives in exactly one repository and
can be on any number of boards; every board has its own fields (e.g. its own `Status`).

Tickets live on GitHub only. The vault holds no copy and the app has no ticket editor:
the owner works on the boards on GitHub, the app and its agents read issue text, fields
and comments through `connectors/github` each time they need them. (An earlier mirror
into `ready/tickets/` with a reviewed write-back was removed: it carried no comments,
which is where most of the conversation happens, and nothing read it anymore.)

**Add directly, never change.** GitHub is the source of truth for tickets. The control over
AI work is the board itself: a ticket an AI creates lands in an inbox column and nothing
happens until the user moves it on. So the rule for every agent – worker or interactive –
is:

| Change | Path to GitHub |
|---|---|
| New ticket in the inbox column (`New` on the inbox board): proposals, notices | direct |
| Comments: start, question, report, reply saying how a comment of the user was read | direct |
| The `AI` field; moving a ticket the agent works on to its working column and to review | direct |
| Tickets the user creates with a button (e.g. **Apply**), mechanical consequences of the user's moves (close/reopen on outcome columns) | direct |
| Titles, texts, labels or fields the user set; closing, deleting; moving beyond review | **never** – the agent comments or proposes instead |
| A batch change the user explicitly asks for in a session | direct, after the user saw the list of changes in that session |

Commits of agents that belong to a ticket end with `Refs <owner>/<repo>#<number>`, which links them in the ticket's timeline.

## Applications

A job application is a ticket on the board "LifeOS Applications"
(`LIFEOS_APPLICATIONS_PROJECT`, created or migrated by `lifeos applications setup-board`):
issues in the board repository with the label `application`, a single-select `Status` with
the columns New, Declined, Not now, Active, In Review, Sent, 1st/2nd/3rd+ Interview, Offer,
Accepted, Rejected, and the fields `Interview round`, `Company`, `Posting`. **Apply** on the
Jobs page (`POST /api/applications`) creates the ticket in New, a folder
`ready/knowledge/Career/Applications/<date> <company> – <title>/` with `Application.md` and a
`Posting.md` snapshot, and marks the posting (commit `application: new – …`). Moving the
ticket to **Active** hands it to the AI teammate named in the board contract (see
*AI teammates on the boards*).
`lifeos applications migrate-vault [--commit]` moves the first, German layout
(`Karriere/…`) to the English one.

Deleting an application's issue on GitHub rolls the application back (worker job
`applications-board`): the posting is released for a new application, and the folder moves
to `Career/Applications/Archive/` with `status: abandoned` and a notice in `Application.md`.
Issues that are only taken off the board are left alone.

Everything about applications lies in one folder, `Career/Applications/` (since 2026-12-10;
`lifeos applications restructure [--commit]` moves an older vault there): `START.md` (the
entry page), `Knowledge/` (who the applicant is, what a good letter and a good CV are, the
lessons from the owner's reviews, approved passages, the quality bar), `Master/` (master CV,
personal data), and the applications themselves in `Drafts/`, `Sent/` and `Archive/`. A new
application starts in `Drafts/`; when its ticket reaches **Sent** the folder moves to `Sent/`
together with the feedback rounds on its documents, and `Comments.md` there holds every
comment of the owner. A sent application is the example for later ones; there are no copies.

Each agent of the application process states in its block file of the control room where it
works in the vault (`access: {always, on_demand, write}`, `modules/room/access.py`). The
statement is shown on the page (block panel, "Vault access"), builds the prompt (`always` is
given in full as `{knowledge}`, the rest named as `{places}`) and limits what an agent with
write tools may change. The writer reads other applications itself with read-only file tools
(`Read`, `Glob`, `Grep`, working directory: the vault). A revision writes the document again
as a whole; lessons that hold beyond one application are appended to `Knowledge/Lessons.md`.

After a green C4 the contract C5 becomes due: the worker job `applications-learning` runs the
learning agent (`modules/applications/learning.py`, block `learning`), which compares first
draft, comments and sent text and reworks `Knowledge/`. Changes outside its `access.write`
are taken back; the run ends with one commit, `Learned.md` in the application's folder and a
comment on the ticket. A green C5 closes the application.

The same learning can be done in a session with the owner before he sends
(`modules/applications/session.py`, CLI `lifeos session show | edit | learned <ticket>`, run on
the server by an interactive Claude on his PC). The block `learning` holds three prompts: `main`
for the agent, `method` for what both ways share (the code puts it into `main`), `session` for
the session. A session changes texts through the review service, so its edits reach
`Comments.md` with the owner's reason, writes `Learned.md` in the agent's form (front matter
`by: session`) and keeps the documents as it left them (`session-letter.md`, `session-cv.md`).
When C5 becomes due and the sent documents are still those, C5 turns green without the agent;
if they changed, the agent learns only from the difference and adds to the report. What only
the owner can answer is collected in `Career/Applications/Open questions.md`. Dashes in the
running text of a letter or a CV profile are a soft check of the writer
(`circle_parts.check_dashes`): asked once, nothing fails on it.

**Where the application goes.** Before its notes, research looks up three facts (prompt `facts`
of its block, `Llm.lookup`: web search with a structured answer): the page of the job on the
company's own site, the postal address and the contact person. `modules/applications/facts.py`
keeps them in `facts.yaml` in the application's folder, each with source, status (`confirmed`,
`uncertain`, `not_found`, `owner`) and note; the code lowers a status that no page of the company
carries. The circle puts address and salutation into every version of the letter; what the
owner changed in the draft by hand stays, unless he commented on it. An application without
the file starts its next run at research. The comment on the ticket holds the links, the
three facts and at most five `heads_up` lines of the writer; the full report is `Notes.md`.
Before the owner chose a candidate the heads-ups are left out; `Candidates.choose` then posts
those of the chosen one (marker `application-choice`, so the window of the owner's comments does
not move). The page **Sent** reads `facts.yaml` too and vouches only for lines that went out
as they were found.

**Two pairs, two candidates.** A pair is a writer and a reviewer that belong together
(`Career/Applications/Pairs/<name>/`: `Pair.md` with `pair`, `version` and the change log,
`Writer.md`, `Editor.md` (the reviewer), the pair's own knowledge;
`modules/applications/pairs.py`). The
stages of a pair are never mixed with those of another. When the vault holds two valid
pairs, the circle runs the research once and then writer and reviewer once per pair
(`circle.py`: the plan in the run's state, one candidate after the other, resumable). The
reviewer gives points and changes nothing; the points go back to the same writer in the
conversation it wrote the letter in (`agents/llm.py` `Conversation`: Claude Code resumes its
session with `--session-id`/`--resume`, the API sends the earlier messages again). The
writer takes or declines each point with one sentence why and returns the letter and the
head of the CV whole; after a restart the conversation is gone and it gets its task and its
own version once more. In the revision the writer may also change the points of CV entries,
and it names what it cut without a point asking (`cut`). The points, answers and cuts are kept
in `candidates/<n>/review.md`. A CV text whose last line holds only one or two words
(`render.lonely_ends`) is a soft check: the writer is asked once to reword it, nothing fails
on it. Which
pair writes candidate 1 (read first, on the left) is drawn by a balanced lot: among every four
comparisons each pair is candidate 1 twice, in random order (`candidates.lots_left`). Each candidate is stored in the application's
folder (`candidates/<n>/draft.json|final.json` and both as text), `choice.yaml` holds the
mapping, the job matcher's fit for the posting (`fit`, so that wins can be read by fit) and
what the owner said (`modules/applications/candidates.py`). The owner reads
them blind on the review page: he marks each writer's draft from 1 to 5 against one question
(not a comparison), then chooses one final version, clearly or closely
(`GET /api/applications/candidates`, `…/candidates/view`, `PUT …/candidates/rating`,
`PUT …/candidates/choice`). The chosen candidate becomes the application's documents; from
there everything works as before. He can change the choice until the application is sent;
his edits stay with their candidate. Before the choice a comment is worked in by both pairs,
after it only by the chosen one. An application is not frozen before a candidate is chosen
(C4 says so). Applications the employment service assigned are written the same way. Without
two valid pairs, and for an application that was started before the pairs, the circle writes
one application as before.

How an application ended is kept in `Application.md` (`outcome`: invited, rejected,
no_answer): from the board (an interview column or later means invited, Rejected means
rejected; a rejection after an invitation stays an invitation), or set on the review page
(`PUT /api/applications/outcome`). Six weeks after sending without a word count as no answer.

The worker job `pair-learning` (`modules/applications/pairlearning.py`, block
`pair-learning`) counts the owner's choices between the versions the pairs have now. It runs
at most every `every_days` days and only after `min_new_votes` new choices. When the two
versions met in at least `min_votes` choices and one pair won less than `weak_share` of them,
an agent with file tools reads the votes, the candidates and that pair's files and makes one
change to it (writer, reviewer or knowledge). The code takes back what it changed outside the
pair's folder, checks that the pair still loads, counts its version up and notes the change
in `Pair.md` and `Pairs/Learning.md`; one commit `agent(pair-learning): …`. The other pair is
never changed. The learning agent (C5) keeps what both pairs share, the knowledge about the
owner, and never changes a pair.

The worker job `applications-board` (`LIFEOS_APPLICATIONS_INTERVAL`) polls the board for the
mechanical consequences of the user's moves (state in `.lifeos/applications/board.json`):
outcome columns close the issue; moving it back reopens it.

Documents are rendered with Typst (`typst` Python package) from `templates/typst/` and the
bundled XCharter font; the master CV (`Career/Applications/Master/cv.yaml`) and personal data
(`Career/Applications/Master/personal.yaml`) live in the vault. The sender address
in both headers is one of `addresses:` in the personal data (the first is the default):
`Application.md` names it (`address: <key>`), set when the application starts from the
posting's living scenario (`address:` of the scenario, `address_in: {state: key}` for
exceptions by the state of the job) and changeable on the review page until it is sent. A draft may only
select master entries and bullets by id and titles from the allowed variants; companies and
periods always come from the master. `check: true` marks master points still to be confirmed,
`origin` where a fact came from. Technical skills can be grouped (`skills.groups`, one line
per group in the PDF). The cover letter must fit one page, the CV two. On the review page the owner
can reword the free texts of a draft in place (`PUT /api/reviews/edit`): the change goes into
`draft.json`, the Markdown beside it is written again, and the open feedback round keeps it as an
`edit` item (before, after, reason) that the writer reads as binding wording and that ends up in
the examples; the PDF is made again when the owner asks for it.

**Sent.** Moving the ticket to *Sent* freezes what went out. The vault holds text only, so the
PDFs go to the **file store** (`core/files.py`, a folder beside the vault that is not a git
repository): `applications/<folder>/` gets the letter and the CV, `certificates/sent/` a copy
of today's certificates under their content hash (the same file is kept once), and the
project sheet is pinned to a version. `sent.yaml` in the application folder records the
facts (company, position, place, contact from the letter's address lines, date, ticket) and
those files. The page **Sent** (`modules/sent`, `/api/sent`) lists every `sent.yaml` and
offers the application as a ZIP with one folder, split into PDFs by the mode chosen for
that application (`download:` in `sent.yaml`, as the company's portal wants it): `bundle` (letter + CV + sheet in one PDF, certificates in a second), `bundle_cv` (like it, the CV as its own PDF), `cv_application` (the CV; letter + sheet + certificates in one PDF), `single`
(everything in one PDF) or `separate` (one PDF each). The certificates are one PDF the owner
uploads on that page (`PUT /api/sent/certificates`, body = the file). Scanned pages are stored
smaller at full resolution (`core/files.compress_scans`), because many portals take 2 MB at most;
the upload itself is kept as `certificates/Zeugnisse.original.pdf`.

**Project sheets** (`modules/sheets`, `/api/sheets`, page *Project sheets*) are one-page
overviews that go out with an application. Each is a folder
`Career/Project-Sheets/<slug>/` with the Typst source `sheet.typ` (the working copy, edited
in sessions or after review comments: the folder is a review package), `sheet.yaml` and the
source of every published version. **Publishing** stores the PDF of the working copy as the
next version in the file store (`project-sheets/<slug>/v<n>.pdf`); a version never changes.
**Forking** starts a new sheet from the working copy of another one. `Application.md` names
the sheet of an application (`project_sheet: <slug>` or `none`, chosen on the review page;
default: the sheet marked `default`); sending publishes a version if the working copy changed
and records it. `lifeos applications migrate-files` moves PDFs frozen before the file store
existed out of the vault and writes the missing `sent.yaml` files.

**Referrals of the employment service** (`modules/ams`, `/api/ams`, tab *AMS* on the Jobs
page). The employment service (AMS) assigns postings the owner has to apply to, as a PDF: a
cover letter, the posting, a form for the company. He uploads it (`PUT /api/ams/referrals`,
body = the file); it is kept in the file store (`ams/<id>.pdf`, `id` = the first 12 hex digits
of its SHA-256). The worker job `ams-referrals` reads it with the model of
`agents/ams-reader.md` and writes the referral into the vault
(`Career/AMS/<letter date> <company> – <title>.md`: order number, letter date, the day to
report back by, the posting as the body), then assesses the posting with the job matcher's
`Matcher.judge`: the same assessment a recommended posting gets, told that the owner applies
in any case. Fit and assessment stay in `.lifeos/ams/<id>.json`. A referral's state follows
from what is there: a PDF without a record is being read, a record without an assessment is
being assessed. **Apply now** starts the application like any other and moves the ticket to
*Active* as its last step, when folder and index exist.

These postings are not the owner's choice, so they are kept apart from what he chose. They
never enter the pool: `JobStore.add` refuses the sources in `ASSIGNED_SOURCES`
(`jobsearch/model.py`), so no recommendation, catalogue entry, decision, wish, profile finding
or dashboard count can come from one. Their applications lie in a tree of their own,
`Career/Applications/AMS/{Drafts,Sent,Archive}` (`is_assigned_folder`, `stage_dirs` in
`applications/profile.py`), outside the paths the writer and the learning agent read as
models, and nothing is learned from them: the writer adds no lessons and does not update the
master CV, unless the owner explicitly asks in a comment to keep its point for good (`keep` on
the writer's reading of that comment; `kept_updates`, `kept_items` in `applications/writer.py`).
The writer's checks run against the master as it will be written, so a draft never relies on
a bullet that is not stored. Contract C5 never becomes due, and the profile designer does not list them. The
writer is told that the posting was assigned and that the application has to be a serious one
at the honest level.

**The owner's comments win.** Every comment of the owner is applied, also against the master
CV or the guide; the reviewer sees the comments too and never asks to undo them. Facts the
owner states in a comment (a period, a new or corrected point, skills, a confirmation) come
back from the writer as `master_updates` (`modules/applications/master.py`): the code applies
them to the master CV *before* the draft is checked and rendered, so the CV uses them in the
same run, and writes `cv.yaml` back with `origin: <ticket> · <comment> · <date>` on every
changed item. An update must cite the number of an owner comment, otherwise it is rejected;
the report lists what was taken over and what not. `set_field` corrects any fact of an entry
(company, place, title, period, degree …).

**Revisions** change content only where a comment asks for it; layout comments may change the
whole document. On every revision the research is checked and completed (with web search),
above all on what the comments ask about. The reviewer gets the previous draft, to see that
uncommented content stayed, and the rendered pages as images (API: image blocks; Claude Code:
PNG files and only the Read tool).

**The draft shapes the CV**: section titles (`sections`), the rows of the last section
(`more_rows`) and the layout (`layout.font_size`, `layout.fill_pages`). The template scales
every vertical gap by `spread`; the renderer bisects the largest spread that keeps the page
count, so the content is spread evenly and the last page is filled.

## AI teammates on the boards

AI agents work on the GitHub boards like team members. The configuration lives in the
vault, the code only executes it:

- `boards/<board>.md` – the **board contract**: columns with owner and description, fields,
  the `ai:` block (`pickup`, `working`, `review` columns, optionally `responsible_field`),
  an optional `inbox:` column and a `## README` section. The worker mirrors it to GitHub
  (status option descriptions, fields, project README and short description) – vault →
  GitHub only. If GitHub was edited by hand and the contract did not change, nothing is
  overwritten: the drift becomes one ticket in the inbox. The contract also names the
  project title and its **views** (`views:` – name, layout, filter, visible fields); views
  are matched by name, created when missing and updated only when their contract entry
  changes, so grouping and sorting set by hand on GitHub survive. The API cannot set
  grouping, sorting or roadmap dates: a view with a `manual:` hint creates one inbox ticket
  with that instruction when it is created.
- `agents/<name>.md` – the **agent definition**: front matter (`title`, `runner`,
  `workflow`, `board`, `model`, `billing`, …) and a human-readable body (summary, workflow, rules with
  origin, review checklist, history, rejected proposals).
- **Whose turn** (`agents/turn.py`): every column has `turn: owner | ai | responsible |
  responsible-ai | none`. After each round the turn is mirrored to the issue itself, because
  project views cannot span projects: the owner's turn = the owner is an assignee, the AI's
  turn = the label `🤖 KI dran`. `AI = blocked` always makes it the owner's turn; closed
  tickets are nobody's. Only assignees and labels set by LifeOS are removed again
  (`.lifeos/agents/turn.json`). Across boards, GitHub's issue dashboard ("Assigned to me",
  a saved search for the label) is the overview.
- `agents/texts.yaml` – the wording of agent comments and run logs (defaults in English).
- `agents/<name>/runs.md` – the run log, appended by every run.

**Taking tickets by state, not by events.** A ticket belongs to an agent when it is open,
sits in the pickup or working column, its `AI` field is empty and – on boards with a
`Responsible` field – that field says `AI: <title>` (on other boards the column names the
agent). A round of the `agents` job (`LIFEOS_AGENTS_INTERVAL`, also `lifeos agents run`):

1. mirror every contract (`lifeos agents sync` does only this),
2. for each such ticket: `AI = running`, move to the working column, start comment (what
   the column means, the numbered workflow steps, link to the agent file at its git
   revision),
3. run the workflow (`agents/workflows.py`, by the definition's `workflow` name),
4. report and move to the review column with `AI` cleared – or, on a question
   (`AgentBlocked`) or an error, comment and set `AI = blocked`; the agent waits until the
   user clears the field,
5. append to the run log and commit `agent(<name>): #N <outcome> – …` with `Refs`.

**The application writer** (`modules/applications/writer.py`, workflow
`application-writer`) is a fixed sequence of model calls with Claude: research the
company with web search (capped by `max_searches`; checked and completed on a revision),
write a `Draft` plus notes as structured output, check it (ids against the master CV and
page limits via Typst, then a separate reviewer call that answers the agent's checklist),
revise at most `max_revisions` times (no further round once `budget_eur` is spent), and
write the PDFs, `draft.json`, research and notes into the application folder. On a
revision it reads the owner's comments since its last run and the previous draft. The
model never acts: board writes, files and commits are done by the code.

**API or subscription.** `billing:` in the agent definition chooses how the model calls
are paid; the workflow is the same:

- `api` (default) – Messages API with prompt caching and server-side refusal fallbacks;
  needs `ANTHROPIC_API_KEY`. Reports show the cost in euro; `budget_eur` caps revisions.
- `subscription` – Claude Code (`claude -p`, `agents/claude_code.py`) on the user's Claude
  plan; needs `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`). Every call runs in an
  empty temporary directory without settings, MCP servers or session files; research may
  only use web search and fetch, writing and reviewing get no tools and a JSON schema. The
  call removes every other `ANTHROPIC_*`/`CLAUDE*` variable and stops as soon as Claude
  Code reports a credential other than the subscription, so it never bills an API key.
  Reports show tokens, the API price of the same calls and the plan's usage, and the
  report warns two weeks before the token expires.
- **Subscription and the plan's API credits** (`agents/billing.py`). With
  `LIFEOS_API_CREDIT_USD` (the monthly credits of the plan) and `ANTHROPIC_API_KEY`, every
  `claude -p` call is routed before it starts: to the API credits when the subscription is
  at its limit, when one of its usage windows is above `LIFEOS_API_RELIEF_AT` (room for the
  owner's own sessions), or when less was spent than an even spread over the credit period
  (`LIFEOS_API_CREDIT_DAY` to the next one) – so the credits are used up before they expire.
  An API call gets the key instead of the subscription token and must report that key. A
  call the subscription refuses at its limit is made again on the API, and an API call
  refused for lack of credits again on the subscription, both only when the refused call
  had not used a tool yet. Spending comes from the token ledger (`usd` of `api` lines since
  the period began); the last usage figures, a reached limit and used-up credits are kept in
  `state/billing.json`. Only when neither way answers is the ticket blocked.
  The image pins the Claude Code version (`CLAUDE_CODE_VERSION` in the Dockerfile).

A ticket left at `running` for 30 minutes (worker restarted mid-run) becomes `blocked`.
Agents write with the user's token, so every agent comment starts with an invisible
marker (`<!-- lifeos-agent: <name> -->`); comments without it are the user's and are the
only instructions an agent follows. State: `.lifeos/agents/` (`boards.json`, `runs-*.json`,
`assistant.json`).

**Comments: feedback and work orders.** One rule for every board, so a new process needs
no rules of its own:

- A comment of the user **without** `KI:` is feedback on the ticket. The responsible agent
  reads it on its next run and reports how it read each comment (for this ticket, or
  general). A general point may come back as a `Proposal` in the `RunResult`; the team
  files it as a ticket in the inbox (`New`), responsible: the assistant.
- A comment **starting with `KI:`** is a work order. The **assistant** (`agents/assistant.py`,
  definition `agents/assistant.md`) answers it within a round on any board: it reads the
  ticket, its recent comments, the agents' summaries and the open inbox tickets, and
  returns a `WorkOrder` (structured output). The code then creates a ticket in the inbox –
  or adds to an open ticket on the same topic – and replies on the original ticket how the
  order was read, where it went and what it means for that ticket. `@KI` is avoided on
  purpose: GitHub would notify an account of that name.

Every new ticket waits in `New` until the user moves it to Todo. Only comments of the
account behind the token count, only those written after the assistant first ran, and
comments are fetched only for issues whose `updatedAt` changed. Without
`agents/assistant.md` no work orders are answered.

**Approved tickets.** A ticket with `Responsible = AI: <assistant>` moved to Todo runs the
`assistant` workflow (`agents/assistant_work.py`, needs `billing: subscription`): Claude
Code works with file tools only (no shell) in a temporary copy of `CLAUDE.md`, `agents/`,
`boards/` and `ready/knowledge/`. The code then applies only allowed changes – agent
definitions and `agents/texts.yaml`, board contracts (only if they still parse), files
below `ready/knowledge/` – and never deletions or files that changed in the vault
meanwhile; everything else is listed in the report. A question blocks the ticket and
applies nothing. The app's code is out of reach on purpose.

With `access: full` in the definition the assistant instead gets every tool (shell, web,
files) without permission prompts and works directly in the vault, inside the worker
container: no root, no Docker, no host – but everything the worker can reach, including
its environment with the user's tokens (a deliberate, temporary choice of the user). The
code finds the changed files with `git status` (files pending before the run are left
alone), commits them and writes a log of every tool call to
`agents/<name>/logs/<date>-<ticket>.md` (values of secret-looking environment variables
redacted). App code changes are asked for as a branch and pull request, never a push to the
main or deployed branch.

### Releasing the assistant's changes – and undoing them

On a board whose contract names a discard column (`ai: {discard: Closed}`), everything an
agent hands over to review is **live**, and moving the ticket to the discard column undoes
it (`agents/releases.py`):

- **Vault changes** are live once the team committed them. The report links the commit.
- **Pull requests** the agent lists (`RunResult.pull_requests`) in `LIFEOS_APP_REPO` against
  `LIFEOS_DEPLOY_BRANCH` are tested, merged and deployed: the worker queues a `test` request,
  merges the pull request (merge commit, `Refs` the ticket) when the tests pass and queues a
  `deploy` request. Each step is reported on the ticket; a failed deployment rolls back to
  the previous version and undoes the merge on the branch.
- What went live is remembered per ticket (`.lifeos/agents/releases.json`, plus an invisible
  `lifeos-release` marker in the report). A ticket in the discard column whose record is
  `live` is undone once: vault commits with `git revert`, merged pull requests with a revert
  commit on the deploy branch that is deployed. A revert that conflicts (a later change built
  on it) is reported instead of half done. Tickets without a record are left alone.
- Every commit names the ticket (`Refs owner/repo#N`: agent commits, merge and revert
  commits; the pull request gets a "Belongs to" comment), so the ticket's timeline lists all
  of them.

**Host deployer.** The worker has no Docker, so `ops/deployer.py` (standard library only)
runs on the host as the user that owns the checkout, every 20 seconds via systemd. It reads
`<state>/deploy/requests/*.json` and writes `results/*.json`. `test` checks the commit out in
a separate clone, refuses a change whose added lines contain one of the host's private
patterns (`LIFEOS_PRIVATE_PATTERNS`, one text per line; the file stays on the host, the result
names only file and pattern number), builds the Dockerfile's `test` stage and runs the suite
in a container without network, volumes or secrets. `deploy` accepts only the deploy branch,
waits while an agent run is in progress (a non-empty `runs-*.json` younger than an hour),
updates the checkout, runs `docker compose build && up -d`, waits for `/api/health` and – when
the worker ran before – for the worker to log its jobs and stay up
(`LIFEOS_WORKER_SECONDS`), and restores the previous commit if either fails. Install:

```bash
cp ops/deployer.env.example /srv/lifeos/deploy/deployer.env   # set LIFEOS_DEPLOY_BRANCH
sed "s/^User=.*/User=$USER/" ops/lifeos-deployer.service | sudo tee /etc/systemd/system/lifeos-deployer.service
sudo cp ops/lifeos-deployer.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now lifeos-deployer.timer
```

The app needs `LIFEOS_APP_REPO` and `LIFEOS_DEPLOY_BRANCH` (same branch as the deployer).

When the tests, the merge or the deployment fail, nothing went live: a ticket still in the
review column goes back to the working column with `AI = blocked` and the failure as the
reason (`Releases._back_to_work`). The LifeOS manager's watch sees the new block; its repair
run checks whether the change caused the failure and lifts the block so the agent tries again.

## Career: job profiles and the target curriculum

Job profiles are living documents in the vault (`Career/Profiles/<slug>/Profile.md`, each a
review package). A profile holds its own skills in a table (first header cell `Skill`) with a
share of core / secondary / edge. `Career/Profiles/Overview.md` belongs to the owner: the
profiles with a weight in percent and a status, and the owner's level 0–3 per skill (with
aliases). `modules/career` parses both and calculates the target curriculum
(`importance = Σ weight × share/3`, `priority = importance × (3 − level)/3`); the career page
shows it live, and a generated block between `<!-- lifeos:curriculum:* -->` markers in the
overview records it.

The **profile designer** (workflow `profile-designer`, an agent on LifeOS Tasks) drafts and
sharpens the profiles: research with web search → structured `DesignerOutput` → code checks
and a reviewer against the agent's checklist → at most `max_revisions` revisions → profile
files with a history line, new overview rows (never changing existing ones) and the
curriculum block. Its inputs are the master CV, the application guide, extra vault paths
from `sources:` in the agent file, past application folders and the skill/title counts of
the postings that touch a profile (`modules/career/market.py`). Sharpening goes through the
profile loop below or the review page: comment, send feedback, move the ticket back to Todo.

**Prefilter** (`modules/career/prefilter.py`): per posting and active profile a fit 0–100 =
60 % skills (the profile's skills found in the posting's skill list and title, or at 0.7 in
the description, weighted core 3 / secondary 2 / edge 1, full at 12 points) + 40 % title
(best word share of a typical title). Salary is deliberately not used. Where: the **living
scenario** of the posting (`modules/career/scenarios.py`, `scenarios:` in
`Career/Applications/Master/personal.yaml`) – within so many minutes by car of a home (`homes:` there), in an
area (state names, optionally only east of a longitude), or fully remote (detected from the
text). Each scenario has `points` (added to the fit when the board is filled), a `region`, the home
office the owner wants to negotiate (`homeoffice_days`; not a condition here) and a few words
on how the owner would live it. A posting gets the first scenario of the file it lies
in, and passes when one holds; the fit decides nothing. While driving minutes that could change the scenario are missing the posting is
`pending` and scored again later; without a routing service the minutes are estimated from
the distance. Results are stored with the posting under a signature of profiles, overview,
homes and scenarios; the worker rescores everything, a request only the postings it shows.

**AI stages** (`modules/career/matcher.py`, agent file `agents/job-matcher.md` with
`runner: job`): worker job `job-matcher` every 10 minutes: read what is new, then
the requests of the owner ("Assess with AI"; `manual_limit` per day), then everything that passed the
reading, good verdicts made under older profiles or wishes, and the samples. Per
posting: research with web search, then a structured `Assessment` (apply / maybe / no, fit
per profile, strengths, gaps, red flags, questions, what the posting says about home office,
and the `requirements` – what the role asks for, with importance). The location note names the
living scenario; home office does not influence the recommendation unless the posting rules
it out and the scenario needs it, and what the scenario needs is added to the questions. The prompts carry the owner's
wishes (`Career/Wishes.md`). A profile's section on the level is a floor: a role clearly below it
(`below_level`) is at most a "maybe". Changed profiles mark an assessment outdated; a good
one is redone when nothing new waits, or when the daily picks come to it.

**Suggestions**: the daily picks or the owner start an application. An
application to a posting that was never suggested gets a diagnosis – at which stage it got
stuck (reach, prefilter, quota, prescreen, assessment). The former yes/no review
(`Career/Jobs/decisions.jsonl`) is kept as history and no longer written. Nothing is learned from
the owner's choices: the measure is his job profiles and his wishes.

**The profile loop** (`modules/career/reality.py`, page `/career/<slug>`): each profile – the
skills with the owner's share – against what postings of that profile ask for, on three
tiers of evidence (the postings the owner applied to himself, plus his yes of the former review as
history; all apply/maybe of the AI; all good-fit postings as a keyword count). Findings per skill: missing, underrated, overrated, never asked for; on fewer
than five postings only hints. Across profiles: the weights against where the yes falls, and
yes postings no profile fits. The owner accepts or dismisses; accepted findings are sent as
one review round to the profile designer. `coverage` (how much of what is asked for the
profile lists) is recorded daily as the loop's learning curve.

**Driving times** (`modules/career/commute.py`): worker job `commute` (every 10 minutes, only
with `LIFEOS_ORS_API_KEY`) fetches the minutes by car from the homes to the locations the
prefilter is waiting for, via the OpenRouteService matrix API, cached per home and rounded
coordinate in `.lifeos/jobsearch/commute.json`. A location is only looked up for a home when
it lies within a generous distance as the crow flies of it. Rows get `commute` (minutes per
home, those of the scenario's home).

**Map** (`GET /api/jobsearch/map`, tab "Map" of the Jobs page, `features/jobsearch/MapView.tsx`
with MapLibre GL and the grey basemap.at tiles, loaded on demand): the reachable postings that
passed the reading (or are further on), each at the location its living scenario holds for.
The colour of a marker is the stage (`decisions.stage_of`: application > the owner's yes > AI
apply > maybe > waiting; no is hidden by default), its ring the points of the scenario;
bundles are coloured by the furthest posting in them. Remote postings have no place and are
listed beside the map. Filters work in the browser; a click opens the posting drawer.

**Dashboard** (`modules/career/dashboard.py`, `GET /api/jobsearch/dashboard`, cached 5 min,
`?refresh=true`): every section is split by source. Funnel (online → reachable → read →
passed → assessed → recommended → your yes → in application, with today's work per
source), learning curve (yes rate of the recommendations per source and week, postings the
owner picked by the stage that lost them, hits of the sample slots, watch list), AI quality
per source (hit rate, prefilter-vs-AI offset with a clickable scatter plot, verdicts per
profile), demand per profile, the living scenarios down the funnel and profile × scenario
(then the top cities out of reach).

## Planning: calendars, goals, the AI day planner, journal

**Calendars** (`connectors/google`, `modules/calendar`): Google sign-in with the web OAuth
flow (token in `state/google-token.json`). The vault file `<planning>/Calendars.md` names the
input calendars and the target. Every sync fetches a rolling window (7 days back, 35 ahead)
of each input and makes the target hold a mirror of each event; mirrors and planned blocks
carry `extendedProperties.private.lifeos_kind` (`mirror` / `plan`). Events in the target
without that marker were added by hand: they are never touched and count as fixed
appointments. The collected events go to `.lifeos/calendar/events.json`.

**Goals** (`modules/planning/goals.py`): `<planning>/Goals.md` with a quota table (first
header cell `Ziel`/`Goal`; amount a number or `auto`, unit hours or sessions per week) and a
rules section (`Regeln`/`Rules`, free text for the planner). `auto` study hours come from the
study readiness (`minutesPerDay` × 7 over subjects with an upcoming exam).

**The day planner** (`modules/planning/planner.py`, agent file `agents/calendar-planner.md`,
`runner: job`, `daily_limit`): the code gathers appointments, free windows (06–23 h), goals
with this week's progress, rules, exams and Moodle deadlines, the last 7 journal days,
skipped blocks, open wishes and the current plan; the model returns the complete plan for
the open part of the 7-day horizon (`PlanResult`, structured output). The code validates
every block (no clash with appointments or running blocks, nothing before now, inside the
horizon), asks once more with the rejections, drops what still fails and writes the
difference to Google (kept ids are patched, new ones inserted, dropped ones deleted). What
the owner changed in Google wins: a moved plan event moves its block, a deleted one marks it
`removed` (`PlanStore.reconcile`). Plan state: `.lifeos/planning/plan.json`; runs:
`.lifeos/planning/runs.jsonl`. Rule proposals of the model become inbox tickets.

*Who decides what.* The model only decides when and how much per goal; its job is balance
(every goal gets its share of the week, cuts go by priority, the summary names what stays
short). It returns no title and no text. The code titles every block with its goal
(`plan.titled`: `Goal`, or `Goal: <the owner's own title>`; a pause is `Pause`) and leaves the
text empty: what exactly to do is the owner's to write. One exception: the goal named by
`university_goal` in the agent file. Its blocks start with the list of university tasks that
run on that day (`planner.task_list`: open tickets of the University board that are in
progress or whose `Start` is reached and whose `Due` is not past, one line each), read from
GitHub at the start of the run (`UniPlanner.open_tasks`; a board that cannot be read leaves
the text empty). The list is refreshed on every run until the owner changes it; then the
block is theirs.

**Evening** (`modules/planning/router.py`, page `/plan`): check off today's blocks
(done / partly / skipped; only checked-off blocks count towards a goal, a past block
nobody checked off is planned again) → `<planning>/Log/<YYYY-MM>.jsonl`;
the journal (mood, energy, optional complaints to tick – the list is `complaints` in the
agent file –, three short texts) →
`<planning>/Journal/<year>/<date>.md`; in tomorrow's blocks the owner writes what they will do
(the part of the title after the goal, and the text = the Google event's notes; an edited block
is the owner's and keeps its text). Tomorrow is drawn to scale (`DayGrid`: each block reaches
from its start to its end, overlapping ones stand side by side); a click opens a block, where
the owner can also change its time or its goal (`PATCH /api/planning/blocks/{id}` with `start`,
`end`, `goal`). Overlaps are not checked. Such a change pins the block, is written to Google
right away, is listed for the next run (`owner_changes` in `plan.json` → `<changes_by_owner>`)
and queues a run that waits for `OWNER_QUIET`, so the planner rebalances the rest of the week. The wishes API (`<planning>/Wishes.jsonl`) still exists but has no UI any more.

**Talking to the planner in the calendar.** Every sync makes sure today and the next seven days
have a *day thread*: an all-day, transparent, reminder-less event in the target
(`lifeos_kind=thread`, wording from `thread:` in `Calendars.md`). The owner writes above the
separator line, the planner answers below it (`CalendarSync.answer_thread` re-reads the event
right before writing, so text typed meanwhile is kept). Notes from yesterday to the end of the
horizon go into the prompt (`<day_notes>`, changed ones marked NEW); a changed note queues a
re-plan right away, and the model's `day_notes` answers are written to the threads of the days
they concern. Descriptions of appointments and all-day events reach the planner too. The plan
page shows each day's thread (Evening: today and tomorrow; Week: every day) and can write the
note (`PUT /api/planning/notes/{day}` with the note it showed as `base`; 409 and nothing written
if the calendar holds another text by now). A note saved in the app does *not* queue a run: it
updates `notes_signature`, so the sync does not take it for a phone note, and stays NEW until
"plan again" (`pendingNotes` in the status).

**Owner changes in Google.** The calendar sync reconciles after each run: a plan event moved by
hand moves its block and *pins* it (its time is fixed, it is planned around like a running
block); a deleted one marks the block removed; a changed title or description makes the block
the owner's. Moves and deletions queue a re-plan that waits until nothing changed for five
minutes, so moving several blocks gives one run. Each block carries `touched`, the time LifeOS
last changed it; a sync older than that is not applied to it.

## Backend layout (`backend/src/lifeos`)

| Module | Responsibility |
|---|---|
| `core/vault.py` | Path guard (no `..`, no absolute paths, no symlinks, per-module zones), atomic writes, optimistic locking via content revisions (HTTP 409 on conflict) |
| `core/files.py` | The file store: binary files beside the vault, outside git, with the same path guard |
| `core/auth.py` | Single-user login, argon2 password hash, signed HttpOnly session cookie |
| `core/vault_init.py` | Idempotent vault skeleton incl. git and push block (allow-list) |
| `core/git_sync.py` | Vault sync with its private remote: commit, rebase, push; conflict-safe |
| `worker/` | `lifeos worker`: scheduler (`scheduler.py`) and jobs (`jobs.py`) |
| `core/locks.py` | File locks shared by the web and worker processes |
| `modules/study` | Question banks in `Studium/` (exam date per bank), append-only progress log, exam-aware repetition, readiness, detail API for the study page |
| `mcp_server/` | MCP server (study tools) for ChatGPT and other assistants. The learner steers a voice session with control words (`fertig`, `bewerten`, `weiter`, `kenn ich`, `zählt als richtig`, `Schluss`, `Hilfe`) named in the instructions and repeated in every `coach_rule`; after grading, a free follow-up talk runs until `weiter`. The study page shows the same words (`features/study/controls.ts`, a test keeps both in sync) |
| `mcp_server/talk.py`, `modules/talk/` | A second MCP server ("LifeOS Talk", own secret path `/talk/<token>/`) for free talks about technology, with no sessions and no control words: `lookup` reads the knowledge hub and says how much a topic counts for the job profiles (via `career/curriculum.py`), `note` appends a line to `ready/knowledge/Learning/Talks/<day>.md`. `read_material` reads the uni scripts (`… - Lesen.md` chapters) and learning notes of a subject section by section, and `lookup` without a topic lists the subjects with their chapters and next exam: the script is what he should know, the hub what he has talked about. Nightly the talk gardener (`modules/talk/gardener.py`, block `talk-gardener` of the control room, Claude Code with file and web tools) works the new notes into `Learning/Knowledge/<Topic>.md` (stage heard/explained/defended, skills, neighbours) and reports a level per profile skill, which the code writes to `Career/Profiles/<profile>/Progress.md` and as the level into `Overview.md` (up and down; a level the owner set by hand stays his and gets a proposal), plus profile weights he stated in a talk; then the curriculum is recalculated. The profiles themselves are never changed |
| `modules/vault_sync` | Sync status and "sync now" endpoints |
| `modules/knowledge` | Tree, read/write, FTS5 search, wikilink backlinks |
| `modules/notes` | JSON Lines store with per-note revisions, column schema (inferred or `schema.json`) |
| `modules/workspaces` | Read-only reports, archive, change logs; md4h feedback rounds (draft → sealed) |
| `agents/` | AI teammates: board contracts and agent definitions (`config.py`), mirror to GitHub (`mirror.py`), taking tickets by state (`team.py`), work orders from `KI:` comments (`assistant.py`), inbox tickets (`inbox.py`), model access API or subscription (`llm.py`, `claude_code.py`), comments and run logs, workflows, one round (`service.py`), agents page API (`admin.py`, `router.py`) |
| `connectors/github` | GraphQL client for issues, comments and Projects v2 boards |
| `connectors/onedrive` | Microsoft device-code sign-in, read-only Graph client, `.pptx` text extraction, one-way mirror into the knowledge hub |
| `connectors/moodle` | Moodle web service client (read-only), token sign-in, incremental mirror of course materials and overviews |
| `core/extract` | Text extraction to Markdown: PDF (pypdf), PowerPoint, Word, HTML, plain text |
| `modules/tasks` | Study planner (`planner.py`) and what it reads from the vault: changed mirror notes, Moodle task facts, run log |
| `templates/` | Typst templates of the application documents |
| `modules/moodle` | Status, connect, course selection and sync endpoints |
| `modules/presentations` | Status, connect/disconnect and sync endpoints for the mirror |
| `connectors/devjobs` | devjobs.at sitemap and posting pages (JSON-LD), polite client over Edge (Playwright) or `curl` |
| `modules/career` | Job profiles and overview (Markdown tables), target curriculum, profile designer workflow, posting statistics, profile loop, posting prefilter (fit, homes, cache), AI job matcher |
| `modules/sheets` | Project sheets: Typst source in the vault, published versions (PDF) in the file store, fork, default |
| `modules/sent` | Sent applications: `sent.yaml` records, certificates file, ZIP download in five modes, one-off migration |
| `modules/jobsearch` | Posting model, sources, the pool in `lifeos.db` with duplicate detection, collector, decisions, import API, PC importer, autorun and Windows autostart |

## Editing safety

Every write sends the revision the client loaded. If the file changed in the meantime
(Obsidian, an agent, git), the server answers 409 and the UI offers to reload or to
overwrite deliberately. Writes go to a temp file and are atomically renamed.

## Deployment targets

The same `compose.yml` works locally and on a server. Two supported options:

1. **Home server + Tailscale:** data never leaves your network; access from the phone
   through the tailnet.
2. **VPS + reverse proxy (Caddy) with HTTPS:** reachable anywhere; set
   `LIFEOS_COOKIE_SECURE=true`.

A deployment guide follows in R6.
