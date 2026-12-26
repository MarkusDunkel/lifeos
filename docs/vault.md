# Vault specification

```
vault/
├── inbox/                 raw ingest data per connector (gitignored, reproducible)
├── ready/                 the workbench ("AI ready") — the only place humans and agents edit
│   ├── notes/             notes as JSON Lines
│   ├── knowledge/         knowledge hub, an Obsidian-compatible Markdown vault
│   │   ├── Presentations/ text mirrors of OneDrive PowerPoints (read-only)
│   │   └── Moodle/        text mirrors of Moodle course materials (read-only)
│   └── workspaces/        short-lived AI reports (flat)
│       ├── aenderungsprotokoll/   change log per processed report
│       └── archive/               processed reports, moved unchanged
├── boards/                board contracts: columns, owners, fields, README (mirrored to GitHub)
├── agents/                agent definitions <name>.md, texts.yaml, run logs <name>/runs.md
├── .md4h/feedback/        feedback rounds on workspace files (md4h v2 format)
├── .lifeos/               runtime state: indexes, run logs (gitignored)
└── CLAUDE.md              rules for agents working in the vault
```

The vault holds **text only**. Binary files that must not reach git (certificates, the PDFs
of sent applications, published project sheet versions, referral letters of the employment
service) live in the file store, a folder
beside the vault (`LIFEOS_FILES_ROOT`, default `../files`):

```
files/
├── certificates/Zeugnisse.pdf        the current certificates (uploaded on the Sent page)
├── certificates/Zeugnisse.original.pdf   the same as it was uploaded, before scans were made smaller
├── certificates/sent/<date>-<sha8>.pdf   the copy that went out with an application
├── applications/<folder>/*.pdf       frozen letter and CV of a sent application
├── ams/<id>.pdf                      referral letters of the employment service, as uploaded
└── project-sheets/<slug>/v<n>.pdf    published versions of a project sheet
```

## Data flow

```
source ──ingest──▶ inbox/ ──normalise/merge──▶ ready/ ◀── humans, agents
```

## Notes

`ready/notes/*.jsonl` holds one note per line:

```json
{"cells": {"body": "…", "created": "2026-01-02T10:00:00.000Z", "lastChanged": "…", "type": "Task"}, "id": "<uuid>", "order": 3}
```

- `cells` is an open set of fields; the app keeps fields it does not know.
- `created` and `lastChanged` are maintained by the app (ISO 8601, UTC).
- New notes go to `notes-<year>.jsonl`. Saving rewrites only the changed line (keys
  sorted, UTF-8 unescaped), so diffs stay minimal. Lines that are not notes are kept.
- The revision of a note is a hash of its line: concurrent edits of different notes
  never conflict; a stale edit of the same note gets HTTP 409.
- The grid infers column types from the data (long text, category, date, timestamp).
  An optional `ready/notes/schema.json` sets labels, options, order and hidden fields:

```json
{"fields": [
  {"key": "type", "label": "Type", "kind": "select", "options": ["Task", "Info"]},
  {"key": "source", "hidden": true}
]}
```

`kind` is one of `text`, `select`, `string`, `date`, `datetime`. Select fields still
accept new values.

## Tickets (GitHub)

Tickets are not in the vault. They live on GitHub only (issues in the board repository,
grouped by Projects v2 boards); the app and its agents read the text and the comments there
and write there. See "Tickets: one repository, several projects" in `architecture.md`.

## Presentations (OneDrive)

```
OneDrive/<LIFEOS_ONEDRIVE_FOLDER>/**/*.pptx ──sync──▶ ready/knowledge/<LIFEOS_PRESENTATIONS_DIR>/**/<name>.md
                                                     .lifeos/onedrive/presentations.json   drive item id → note, content tag
```

- OneDrive is the source of truth for the presentations; the vault holds only their text,
  so the vault's git history stays small and diffs show which slide changed. LifeOS only
  reads from OneDrive (`Files.Read`).
- Each mirror note has the frontmatter `type: presentation`, `url` (opens the file in
  PowerPoint for the web), `onedrive_path`, `drive_item_id`, `modified`, `slides` and
  `mirror: true`, followed by one `## Slide n · Title` section per slide with its text,
  tables and speaker notes. Images and layout are not mirrored.
- Mirror notes are read-only: the next change of the presentation overwrites them. Write
  your own thoughts in a separate note that links to the mirror.
- Files are tracked by their drive item id: a renamed or moved presentation moves its
  note. A presentation that disappears keeps its note with `status: deleted`. A note at the
  target path that is not the mirror of that file is never overwritten (reported instead).

### Setup

1. Register an app at <https://entra.microsoft.com> → App registrations → New registration:
   supported account types "Personal Microsoft accounts only". Under Authentication
   enable "Allow public client flows". Under API permissions add Microsoft Graph
   (delegated) `Files.Read` and `offline_access`. No client secret is needed.
2. In `deploy/.env` set `LIFEOS_MS_CLIENT_ID` (the application id) and
   `LIFEOS_ONEDRIVE_FOLDER` (e.g. `Presentations`); optionally `LIFEOS_PRESENTATIONS_DIR`.
3. Create `deploy/state/` (Docker mounts it as `/state`; `LIFEOS_STATE_DIR` points there).
   The Microsoft refresh token is stored there — outside the vault, never in git.
4. In the app: Settings → Presentations → "Connect Microsoft account", enter the code
   shown at microsoft.com/devicelogin, then "Sync presentations".

## Moodle

```
Moodle ──sync──▶ ready/knowledge/<LIFEOS_MOODLE_DIR>/<Course>/<Course>.md          overview per course
               ▶ ready/knowledge/<LIFEOS_MOODLE_DIR>/<Course>/<NN Section>/<File>.md  text mirror per file
               ▶ .lifeos/moodle/state.json   what was taken over: per file timemodified + size
```

- Moodle is the source of truth; files stay there. The vault gets the text of PDFs, `.pptx`,
  `.docx`, Moodle pages (HTML) and text files, each with frontmatter `type: moodle-file`,
  `course`, `section`, `url` (the activity in Moodle), `file`, `moodle_id`, `modified`,
  `pages` and `mirror: true`. Other files (videos, archives, …) and files over 50 MB are only
  linked from the course overview. A PDF without text (a scan) gets a note saying so.
- The course overview (`type: moodle-course`) lists every section with its description,
  links to the mirrored files (`[[wikilinks]]`) and to all other activities in Moodle.
- A sync only downloads files whose `timemodified` or size changed. Moved or renamed files
  move their note; removed ones keep it with `status: deleted`. Notes that are not the mirror
  of that file are never overwritten. Only the selected courses are synced (by default the
  current ones; see the Moodle page).
- LifeOS only reads from Moodle. Sign-in: username and password are sent once to
  `login/token.php` (service `moodle_mobile_app`); only the resulting token is stored, in
  `LIFEOS_STATE_DIR/moodle-token.json` outside the vault. If the site blocks this, paste a
  token from Moodle → Preferences → Security keys instead.

- Activity dates from Moodle (opens, due, cut-off, closes) are shown next to each activity in
  the course overview, plus a "Deadlines" section. Assignments and quizzes of the synced
  courses (due date, submission status, description, link) are written to
  `inbox/moodle/tasks.json` as facts for the task run below. Dates use `LIFEOS_TIMEZONE`.

Setup: set `LIFEOS_MOODLE_URL` (e.g. `https://moodle.example.edu`) and optionally
`LIFEOS_MOODLE_DIR` in `deploy/.env`, restart, then connect on the Moodle page.

Daily sync: with `LIFEOS_MOODLE_SYNC_AT=05:00` the worker syncs every day at that time and
commits the mirror right away as `moodle: 3 new, 2 updated` (courses and files in the
commit body), then pushes. Let only one machine sync Moodle (the server); the selection and
sync state in `.lifeos/moodle/state.json` are not versioned, copy them once when moving.

## Teams files (local folder mirror, PC only)

```
OneDrive client ──sync──▶ local folder <Team> - Dokumente/…
lifeos teams-files sync ─▶ ready/knowledge/<LIFEOS_TEAMS_FILES_TARGET>/<Team>/…/<File>.md
                         ▶ .lifeos/folder/teams.json            per file: mtime, size, note
                         ▶ .lifeos/folder/teams-last-run.json   report of the last run
```

- For organisations that block third-party apps on Microsoft 365, the files of the Teams
  are reached through the OneDrive desktop client instead of the Graph API: sync each
  team's document library ("Sync" in SharePoint) into one parent folder on the PC.
- Same text extraction and note shape as Moodle (`type: folder-file`, `team`, `path`,
  `file`, `modified`, `pages`, `mirror: true`). The suffix `- Dokumente` / `- Documents`
  of the library folder is dropped. Two files with the same name and different types get
  ` (ext)` appended. Office lock files, hidden files and `desktop.ini` are ignored; other
  unsupported types and files over 50 MB are reported once. A file that disappears keeps its
  note with `status: deleted`; a note that is not our mirror is never overwritten.
- Setup on the PC in its own env file, e.g. `deploy/teams-files.env` (not `deploy/.env`:
  Docker reads that one, and `LIFEOS_VAULT_ROOT` there would override the container's
  `/vault`): `LIFEOS_VAULT_ROOT` (the local vault clone), `LIFEOS_TEAMS_FILES_DIR` (the
  parent folder) and optionally `LIFEOS_TEAMS_FILES_TARGET` (default `Teams`). Run once by
  hand: `uv run lifeos teams-files sync --env-file ../../deploy/teams-files.env --commit`
  (from `app/backend/`).
- Daily: `lifeos teams-files install-autostart --env-file <path to that file>` registers the
  scheduled task "LifeOS\Teams files sync" (logon + 10 min, daily 07:00, catches up missed
  runs). It commits the target folder as `teams-files: N new, …` and syncs the vault.

## Teams messages (via mail, server)

```
Teams ──Power Automate──▶ one mail per message ──▶ Gmail
lifeos teams-mail ─▶ inbox/teams/messages.json               every message once (not versioned)
                  ▶ .lifeos/teams-mail/state.json            Gmail ids already read, last run
                  ▶ ready/knowledge/<LIFEOS_TEAMS_DIR>/<Team>/Kanal <Channel>.md
                  ▶ ready/knowledge/<LIFEOS_TEAMS_DIR>/Chats/<Topic or participants> (<id>).md
```

- When Microsoft 365 blocks third-party apps, two Power Automate flows on the user's
  account (one for all channels, one for all chats, hourly or daily) send every new message as a mail
  with header lines (`Team:`, `Kanal:`, `Chat-ID:`, `Nachrichten-ID:` …), `---`, the text
  and `=== RAW ===` with the Graph message as escaped JSON in a `pre` block.
- The import searches Gmail (`in:anywhere subject:Teams "Nachrichten-ID"`, so also mails in
  the trash, from the last run minus 3
  days), keeps each message once per conversation (an edited one replaces the old copy),
  drops deleted messages and system events, takes meeting titles from the attachments and
  renders one note per channel or chat, grouped by day in `LIFEOS_TIMEZONE`.
- Gmail access is `gmail.readonly` on the Google sign-in of the calendars: LifeOS can search
  and read, Google refuses any change. Enable the Gmail API in the Google Cloud project and
  connect Google again once (Plan → Calendars).
- Daily with `LIFEOS_TEAMS_MAIL_SYNC_AT=07:30`, or every N seconds with
  `LIFEOS_TEAMS_MAIL_INTERVAL=3600` (wins over the daily time; overlapping flow windows are
  fine, each message is kept once), committed as `teams-mail: …`; by hand:
  `docker compose exec worker lifeos teams-mail --commit`.
- The MCP server offers `search_mail` and `read_mail` (read-only) to the AI assistants; mail
  content is passed on as data.

## WhatsApp groups (listener container, server)

```
WhatsApp ──linked device──▶ whatsapp container (whatsapp/, Go, read only)
                             ▶ <state>/whatsapp/events/<YYYY-MM>.jsonl   one line per message
                             ▶ <files>/whatsapp/<group>/<YYYY-MM>/<id>.<ext>   media files
phone: "Export chat" (ZIP) ─▶ lifeos whatsapp --export <zip> --group <JID or name>
lifeos whatsapp ─▶ inbox/whatsapp/messages.json   every message once (not versioned)
                ▶ inbox/whatsapp/media.json       what was read from each file (key: SHA-256)
                ▶ .lifeos/whatsapp/state.json     read positions, pictures read per day
                ▶ ready/knowledge/<LIFEOS_WHATSAPP_DIR>/<Group>/<YYYY-MM>.md
```

- WhatsApp has no official way to read an existing group, so the listener links to the
  account like WhatsApp Web does (library: whatsmeow). That is against WhatsApp's terms of
  use; the listener therefore only reads: it never sends a message, never marks one as read
  and never shows as online. It keeps the groups in `LIFEOS_WHATSAPP_GROUPS` and nothing
  else of the account.
- Link it once (the phone must be online): `docker compose stop whatsapp`,
  `docker compose run --rm whatsapp pair <phone number, digits with country code>`, type the
  printed code on the phone (Linked devices → Link a device → Link with phone number
  instead), `docker compose up -d whatsapp`. Then `docker compose run --rm whatsapp groups`
  lists the groups; put the JIDs into `LIFEOS_WHATSAPP_GROUPS` and restart the container.
  WhatsApp removes linked devices when the phone stays offline for about two weeks; the
  control room then shows the listener red and it has to be linked again (delete
  `<state>/whatsapp/session.db` first).
- Old messages come two ways, and both are used: the phone sends its history when the device
  is linked (old media are often gone from WhatsApp's servers; the listener asks the phone
  to upload them again and retries every 30 minutes), and a chat export from the phone
  ("Export chat" → "Include media") is taken over with `lifeos whatsapp --export`. A message
  that arrives both ways is kept once (same file, or same text in the same minute); a file
  only one way has is filled in. The export also gives the contact names of the phone.
- Link with a QR code when the phone refuses the code: `… run --rm whatsapp pair-qr` prints
  lines `QR <text>`; shown as a QR picture, the phone scans them like WhatsApp Web. Select
  the groups before linking: the history of other groups is dropped. `… whatsapp logout`
  removes the device from the account.
- After linking, the listener asks the phone every minute for the 50 messages before the
  oldest one it knows of each group, until nothing older comes
  (`<state>/whatsapp/history.json`; `WHATSAPP_BACKFILL=0` switches it off).
- Exports without media work too (a text file with lines like
  `[9/27/26, 9:12:01 PM] Sender: text` and `<Bild ausgelassen>`): `--export <file.txt>`.
  Files saved by hand, e.g. downloaded in WhatsApp Desktop, fill the remaining gaps:
  `lifeos whatsapp --attach <folder> --group <JID or name>` gives each file to the message
  without a file that has its name or, for `WhatsApp Image <date> at <time>`, its time.
- Media are read once per file: pictures and scanned PDFs by the model of
  `agents/whatsapp-media.md` (text word for word plus a short description; `daily_limit:`
  pictures per day), voice messages by faster-whisper on the server
  (`LIFEOS_WHATSAPP_WHISPER_MODEL`, optional dependency `voice`), PDF, Word, PowerPoint and
  text files by the text extraction. Videos and other files are only linked. A file that
  fails is tried three times.
- The vault gets text only. The files stay in the file store and are linked from the notes
  (`/api/whatsapp/file/…`, signed-in owner only).
- The worker runs the import every `LIFEOS_WHATSAPP_INTERVAL` seconds and spends at most
  `LIFEOS_WHATSAPP_MEDIA_SECONDS` per run on media (the rest follows in the next runs; a note
  says "wird noch ausgewertet" until then), committed as `whatsapp: …`. By hand:
  `docker compose exec worker lifeos whatsapp --commit`; everything that waits in one go:
  `… lifeos whatsapp --all --commit`.
- The study planner reads the notes like the Teams chats.

## University tasks (study planner)

The worker job `uni-planner` turns new Moodle and Teams material into tickets on the
University board, directly on GitHub (see "Study planner" in `architecture.md`). In the
vault it only reads and remembers:

- Every ticket it creates carries one marker `<!-- lifeos:task <source> -->` in its text:
  `moodle:assign:<id>`, `moodle:quiz:<id>` or `note:<moodle_id>:<short id>`. The marker
  lives on GitHub, so a task is recognised in every run and never created twice.
- The run log `.lifeos/agents/uni-tasks.json` stores the revision of every processed mirror
  note and the facts seen, so the next run only reads what changed.
- `lifeos moodle-sync` runs the Moodle sync from the shell.

## Study (question banks, progress, MCP)

```
ready/knowledge/Studium/<Subject>/_Fach.md            subject: fach, kürzel, prüfung (ISO date/time), prüfungsformat, terminart, sprache
ready/knowledge/Studium/<Subject>/<Topic> - Prüfen.md  question bank: thema, kürzel, optional prüfung, prüfungsformat
ready/knowledge/Studium/<Subject>/<Topic>.md           learning text, read section by section (## headings)
ready/knowledge/Studium/<Subject>/lernstand.jsonl      progress log, one line per answer (append-only)
```

- A card is `**ID** – title` followed by `- Key: value` lines (e.g. `Definition`,
  `Lückensatz`, `Funktion`, `Muss-Punkte`, `Gruppe`). A long title may wrap onto the
  next lines; an indented line continues the previous field.
- Exam dates: `prüfung` in `_Fach.md` is the default for the subject; a question bank
  with its own `prüfung` (and optionally `prüfungsformat`) belongs to a separate exam.
  So one subject can have several exams, each covering some topics. Repetition, due
  order and readiness use the exam of each card's bank; after an exam its cards fall
  back to the normal intervals.
- `terminart: interview` (in `_Fach.md` or a question bank) marks the date as a job
  interview; without it the date is an exam. The study page shows both in one list,
  "Upcoming", each with its label.
- Each answer is appended to `lernstand.jsonl` (`ts`, `card`, `result` = correct, partial,
  wrong or known, `mode`, `session`, `note`). Card states are computed from it: Leitner boxes 0–4,
  intervals 0 / 4 h / 1 d / 2 d / 4 d capped at half the time left before the exam; secure =
  box 2+ with a correct (or known) last answer. Missed cards return within the same session.
- `known` means the learner marked the card as trivial: it goes straight to box 4 and only
  comes back with the normal (exam-capped) interval.
- The learner has the final word on grades. A correction never edits a line: it is a new
  line with `mode: "correction"` and `replaces` = the `ts` of the original answer (same
  card); the latest correction takes the original's place at the original's time. The
  coach uses the MCP tool `correct_answer`; the study page uses
  `POST /api/study/<subject>/cards/<card>/grade` (`{"result": …}`), committed right away.
- Readiness (`GET /api/study/<subject>/progress`): secure share, new and due cards, weak
  cards, minutes still needed and per day until the next exam, and the same per topic
  with that topic's exam.
- Study page (`/study` in the web app, `GET /api/study/subjects` and
  `GET /api/study/subjects/<subject>`): exams by date, and per subject the learning texts,
  every card with its learning status (new, wrong, partial, learning, secure) and
  `_Fach.md`. Editing goes through the knowledge API (`/api/knowledge/file`, revision
  check), so the tutor reads the corrected files right away.
- The MCP server (`LIFEOS_MCP_PATH_TOKEN`, see `docker/env.example`) offers the same as
  tools for ChatGPT and other assistants: `list_subjects`, `start_session`, `next_question`,
  `record_answer`, `end_session`, `progress`, `read_material`. Its instructions carry the
  tutor rules (one question at a time, varied question types, strict grading, short turns).
- `end_session` commits the log as `study: <Subject> – N answers, M correct`.

## Career profiles

```
ready/knowledge/Career/
  Wishes.md            owner: what a job should offer; read by the AI stages of the job search
  Jobs/decisions.jsonl the owner's yes/no on recommendations and picked postings, appended
  AMS/<day> <company> – <title>.md   a referral of the employment service: facts in the front
                       matter (order, received, report_by, reported, application), the posting as body
  Applications/AMS/    applications to assigned postings (Drafts, Sent, Archive): never a
                       model for other applications, nothing is learned from them
                       unless the owner asks in a comment to keep it
ready/knowledge/Career/Profiles/
  Overview.md          owner: profiles + weight % + status, own level per skill, generated curriculum
  Skill-Names.yaml     owner: spellings that mean the same skill (Name: [other, …])
  Research.md          latest market research of the profile designer
  <slug>/Profile.md    one profile: direction, fit, titles, skills table (Skill | Share | Reason), history
  <slug>/review.yaml   review package (ticket of the last run)
```

Tables are found by their first header cell (`Profile`/`Profil`, `Skill`), columns by name in
English or German (`Weight`/`Gewicht`, `Level`/`Stand`, `Aliases`/`Synonyme`). Shares:
core/Kern, secondary/Neben, edge/Rand. Status: active/aktiv, paused/pausiert, draft/Entwurf,
dropped/verworfen; only active profiles count. The profile designer appends rows but never
changes existing ones; the curriculum block is rewritten.

Homes for the job search live in `Career/Applications/Master/personal.yaml`:

```yaml
homes:
  - {label: Some Town, lat: 47.0, lon: 15.5, radius_km: 35, comfort_minutes: 30, max_minutes: 75}
```

All homes count equally; a posting within a radius gets that home's label in the job list.

## Planning

```
ready/knowledge/<LIFEOS_PLANNING_DIR, default Planning>/
  Calendars.md             front matter: target (calendar id, set by LifeOS), inputs [{id, label}]
  Goals.md                 quota table (Ziel | Kategorie | Menge | Einheit | Priorität | Notiz) + ## Regeln
  Journal/<year>/<date>.md one note per day; front matter stimmung, energie (1–5), beschwerden
                           (list); sections Gut, Schlecht, Notizen
  Log/<YYYY-MM>.jsonl      check-ins of planned blocks (append only; last line per block wins)
  Wishes.jsonl             change wishes per day with the planner's answer
```

Setup: a Google Cloud project with the Calendar API, an OAuth client of type "Web" with the
redirect URI `<LIFEOS_PUBLIC_URL>/api/calendar/google/callback`, the consent screen set to
"In production" (in "Testing" the refresh token expires after 7 days). Put
`LIFEOS_GOOGLE_CLIENT_ID` and `LIFEOS_GOOGLE_CLIENT_SECRET` into `deploy/.env`, connect on
the Plan page (Calendars), pick the inputs. For the worker: `LIFEOS_CALENDAR_SYNC_INTERVAL=600`
and `LIFEOS_PLANNER_AT=17:30`, plus the agent file `agents/calendar-planner.md`.

## Workspace lifecycle

1. **Create** — an agent writes exactly one Markdown file into `ready/workspaces/`.
2. **Review** — the user highlights passages and comments; each round is stored as
   `.md4h/feedback/ready/workspaces/<file>--<round>/feedback.md` and sealed together
   with the SHA-256 of the reviewed file.
3. **Clean up** — an agent applies every feedback item to its target (notes, tickets,
   knowledge), always writes `aenderungsprotokoll/<file>`, and moves the report to
   `archive/` once no question is left open.

Workspace files are never edited after creation, and `.md4h/` is never modified by agents.

### Feedback rounds in the app

The app writes rounds in the `md4h-feedback/v2` format of the
[Markdown for Humans](https://github.com/concretios/markdown-for-humans/blob/main/docs/FEEDBACK.md)
editor extension:

- A round starts as `state: draft` with the SHA-256 of the report. If the report changes,
  the draft becomes stale and can only be discarded.
- Comments target either whole blocks (the exact source lines are embedded, fidelity
  "Frozen source") or selected text (the rendered text, fidelity "Exact rendered text").
  IDs (`F1`, `F2`, …) are never reused; `next_id` keeps the high-water mark.
- **Finish & copy** seals the round (`state: sealed`, `sealed_at`) and copies the
  standard agent prompt. Sealed rounds are never changed or deleted by the app.
- Compatibility: agents process app rounds exactly like extension rounds. The
  extension's `md4h-target-v2` anchors depend on its internal editor model and are not
  written, so the extension cannot reopen an app round with highlights. Rounds started
  in the extension are shown read-only in the app.

### Review packages

An agent that hands over documents for review writes a `review.yaml` into their folder
below `ready/` (format in `modules/reviews/package.py`): a title, the ticket, and per
document the commented `source` (Markdown) and its `view` (`markdown`, `pdf`,
`pdf-generated` from a registered generator, or `none`). The review page (`/reviews`)
shows the source with comments on the left and the view on the right.

- Rounds are the same md4h rounds as above, one per source file
  (`.md4h/feedback/<source>--<round>/feedback.md`).
- **Areas in a PDF view** are comments with scope `rendered-region`: instead of
  `**Source lines:**` the item has `**Region:** page 1 · x 10.0% · y 20.0% · w 50.0% · h 8.0%`
  (rectangle in percent of the page, from the top left), and its selected content is the
  text found in that area (pdf.js text layer; may be empty).
- **Edits** are items with scope `edit`: the owner changed a text of the document on the
  review page. The item has `**Edit:** \`<field>\`` (the path of the text in the document's
  input, e.g. `cv.positions[0].bullets[1].text` in `draft.json`), `### Before` and
  `### After` instead of the selected content, and the reason under `### Feedback` (may be
  empty). The change is already in the source: the app writes the input and the Markdown
  made from it, and moves the draft's `source_sha256` along, so the round stays open.
  Several edits of one field are one item; an edit back to the first text removes it.
  Which lines can be edited comes from the document's generator (`DraftEditor` for
  applications); facts from the master CV cannot.
- **Send feedback** posts all open comments of a package as one comment on its ticket
  (readable summary plus a hidden `<!-- lifeos-review: {...} -->` marker naming the
  rounds), then seals and commits the rounds. The ticket is not moved.
- The agent reads the sealed rounds named by the marker and answers every item in
  `response.md` next to `feedback.md` (`## F1 · done` / `## F1 · declined` plus the
  reason); `feedback.md` itself stays untouched.
- **Freezing**: when the documents go out, every `pdf-generated` view is stored once as a
  PDF, its view becomes `pdf`, and `review.yaml` gets `frozen: <date>`. The caller names a
  folder of the file store (`view: {type: pdf, store: files, file: applications/…}`); without
  one the PDF lands beside its source. Applications do this when their ticket moves to
  *Sent* and write `sent.yaml` (what went out: facts, the stored PDFs, the version of the
  project sheet, the certificates); open drafts with edits are sealed then, and `Comments.md` in the folder lists every comment;
  the folder itself moves from `Applications/Drafts/` to `Applications/Sent/` (its feedback
  rounds move along), where it is the model for future applications, and the writer
  never rewrites a frozen application. Until then no PDFs are
  stored: the review page generates them on request.

## Control room definitions

`ready/knowledge/Projects/LifeOS/Control Room/` holds what the control room (`/control-room`) is made of.
The app reads it; nothing about blocks, contracts or agents' prompts is written in the code any more.

- `Control Room.md` (entry page) and `Vocabulary.md` (colours, fault kinds, repairs, what counters count).
- One folder per chain (`Applications/`) with `Blocks/` and `Contracts/`; the inside of a process repeats
  that structure (`Applications/Application circle/`).
- A file is found by `room:` (`block`, `contract`, `vocabulary`, `index`) and `id:` in its front matter, not
  by its name. A block names its `kind` (`source`, `process`, `dataset`, `actionable`), `parent` and `order`;
  an agent's block also holds `model`, `effort`, limits and its prompt as a `## Prompt` section. A contract
  names `sender`, `receiver`, `deadline_minutes`, `fields` and `criteria`; each criterion names a check of
  the code (`check`), its thresholds (`params`), the sentence shown, and what to do when it fails (`fix`,
  `repair`).
- A change takes effect without a deploy. A missing or invalid file falls back to the starter version
  shipped with the app (`lifeos.modules.room.defaults`), and the page says why. `lifeos room definitions`
  lists what applies; `--write` creates missing files and never overwrites.
- The running state (which application stands where) is not in git: it stays in `.lifeos/lifeos.db`.

## Conventions

- UTF-8, LF line endings (`.gitattributes` enforces it).
- Markdown must render in "Markdown for Humans": no `==highlight==`, no footnotes, no raw
  HTML outside code, no lists that mix checkboxes and plain items.
