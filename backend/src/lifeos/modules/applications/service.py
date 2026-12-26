"""Start an application: ticket on the board, folder in the vault, link at the posting.

Layout in the vault (private), all below ``ready/knowledge/Career/Applications/`` (its
``START.md`` explains it): an application is a folder ``<date> <company> – <title>/`` with
``Application.md`` (links and history) and ``Posting.md`` (a snapshot, since postings go
offline). It begins in ``Drafts/``, moves to ``Sent/`` when it is sent and to ``Archive/``
when it is abandoned; the feedback rounds on its documents move with it. Which ticket belongs
to which folder is kept in ``.lifeos/applications/index.json``.

When an application is sent, its PDFs are frozen into the file store (never the vault) and
``sent.yaml`` records what went out: see ``lifeos.modules.sent``.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field

from lifeos.connectors.github.client import GitHubError
from lifeos.core.extract.text import dump_front, front_matter
from lifeos.core.files import FileStore
from lifeos.core.vault import FEEDBACK, STATE, Vault, write_atomic
from lifeos.modules.applications.board import (
    ACTIVE,
    COMPANY_FIELD,
    DECLINED,
    LABEL,
    NEW,
    NOT_NOW,
    POSTING_FIELD,
    STATUS,
    BoardItem,
    board_items,
    split_project,
)
from lifeos.modules.applications.model import Address
from lifeos.modules.applications.profile import (
    ASSIGNED_STAGES,
    COMMENTS_FILE,
    DRAFTS_DIR,
    ProfileError,
    application_address,
    is_application_folder,
    is_sent_folder,
    load_personal,
    stage_dirs,
)
from lifeos.modules.jobsearch.model import Posting, is_assigned
from lifeos.modules.jobsearch.store import JobStore

log = logging.getLogger("lifeos.applications")

STATE_DIR = f"{STATE}/applications"
INDEX_FILE = f"{STATE_DIR}/index.json"
BOARD_STATE_FILE = f"{STATE_DIR}/board.json"
LETTER_GENERATOR = "application-letter"  # the view of the letter in the review package
NOT_CHOSEN = "no candidate chosen yet, nothing frozen"  # what `sent` answers before the choice
CV_GENERATOR = "application-cv"


class ApplicationError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class ManualPosting(BaseModel):
    """A posting from outside the import (pasted by the user)."""

    company: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    place: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=1000)
    text: str = Field(min_length=1, max_length=100_000)


@dataclass(frozen=True)
class Assigned:
    """A posting the employment service assigned: the owner has to apply. It is not in the
    pool; its application lies in a tree of its own and nothing is learned from it."""

    posting: Posting
    received: str | None = None  # the day of the referral letter
    scenario: str | None = None  # key of the living scenario its place belongs to


def folder_name(day: str, company: str, title: str) -> str:
    """``2026-11-20 Company – Position``, safe on every file system."""
    title = re.sub(r"\((?:[mwfdx]\s*/\s*){2}[mwfdx]\)|\(all genders?\)", "", title, flags=re.I)
    text = f"{day} {company.strip()} – {title.strip()}"
    text = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", text)
    return re.sub(r"\s+", " ", text).strip()[:120].rstrip(" .")


def posting_markdown(posting: Posting, imported: str | None) -> str:
    front = {
        "company": posting.company,
        "position": posting.title,
        "place": posting.place(),
        "source": posting.url,
        "posting": posting.key,
        "imported": imported,
    }
    facts = []
    if posting.salary:
        unit = {"YEAR": "year", "MONTH": "month", "HOUR": "hour"}.get(posting.salary.unit, "")
        facts.append(f"- Salary: from {posting.salary.amount:,.0f} € / {unit}")
    if posting.employment_type:
        facts.append(f"- Employment: {', '.join(posting.employment_type)}")
    if posting.skills:
        facts.append(f"- Technologies: {', '.join(posting.skills)}")
    if posting.benefits:
        facts.append(f"- Benefits: {', '.join(posting.benefits)}")
    body = [f"# {posting.title} – {posting.company}", ""]
    if facts:
        body += facts + [""]
    body += [posting.description.strip(), ""]
    return dump_front({k: v for k, v in front.items() if v}) + "\n" + "\n".join(body)


MAYBE = "Maybe: "  # before the title of a pick the AI was not sure about


def issue_body(posting: Posting, folder: str, address: str = "", assigned: bool = False,
               picked: str = "", maybe: bool = False) -> str:  # fmt: skip
    lines = [
        f"**{posting.company}** – {posting.title}",
        "",
        f"- Place: {posting.place() or '–'}",
        f"- Posting: {posting.url}" if posting.url else "- Posting: (entered by hand)",
    ]
    if assigned:
        lines.append("- Assigned by the employment service (AMS)")
    if posting.skills:
        lines.append(f"- Technologies: {', '.join(posting.skills)}")
    if address:
        lines.append(f"- Sender address: {address}")
    lines += [
        "",
        f"Documents in the vault: `{folder}`",
        "",
        f"Move the ticket to **{ACTIVE}** and LifeOS drafts the cover letter and CV.",
    ]
    if picked:
        lines[-1] = (
            f"Picked automatically ({picked}). "
            + ("The AI was not sure: it is only written when you move it up or to "
               f"**{ACTIVE}**. " if maybe else "The top ones in this column are written at "
               "night, so drag what you want most to the top; move it to "
               f"**{ACTIVE}** to have it written now. ")
            + f"Not wanted: **{NOT_NOW}** (it may come back after two weeks) or **{DECLINED}** "
            "(never again) – or say so in a comment."
        )  # fmt: skip
    return "\n".join(lines)


def _is_gone(exc: Exception) -> bool:
    """GitHub says that the ticket does not exist any more."""
    message = str(exc).lower()
    return "not found" in message or "could not resolve" in message


def _free(vault: Vault, rel: str) -> str:
    """``rel``, or ``rel (2)``, ``rel (3)`` … when a folder of that name is there already."""
    target, n = rel, 2
    while vault.resolve(target).exists():
        target, n = f"{rel} ({n})", n + 1
    return target


def move_application(vault: Vault, old: str, new: str) -> list[str]:
    """Move an application folder, and with it the feedback rounds on its documents (they
    are found by the path of the document). Returns the vault paths that changed."""
    source, target = vault.resolve(old), vault.resolve(new)
    target.parent.mkdir(parents=True, exist_ok=True)
    source.rename(target)
    paths = [old, new]
    rounds = vault.resolve(old, zone=FEEDBACK)
    if rounds.is_dir():
        moved = vault.resolve(new, zone=FEEDBACK)
        moved.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(rounds), str(moved))
        paths += [f"{FEEDBACK}/{old}", f"{FEEDBACK}/{new}"]
    return paths


TICKET_COMMENTS = "## On the ticket"


def _ticket_section(vault: Vault, folder: str, ticket: list[str] | None) -> str:
    """The owner's comments on the ticket as a section: the given ones, or (the ticket is
    not at hand) the section as the file holds it already."""
    if ticket is None:
        try:
            text = vault.resolve(f"{folder}/{COMMENTS_FILE}").read_text(encoding="utf-8")
        except OSError:
            return ""
        _, mark, rest = text.partition(TICKET_COMMENTS + "\n")
        return (TICKET_COMMENTS + "\n" + rest.split("\n## ", 1)[0]).strip() if mark else ""
    said = [" ".join(c.split()) for c in ticket if c.strip()]
    if not said:
        return ""
    return TICKET_COMMENTS + "\n\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(said, 1))


def comments_markdown(vault: Vault, folder: str, ticket: list[str] | None = None) -> str:
    """Every comment and edit of the owner on an application: what he wrote on the ticket
    (``ticket``; None keeps what the file holds) and the sealed review rounds on its
    documents, per document, oldest round first. Empty when there is none."""
    from lifeos.modules.reviews.package import PACKAGE_FILE, parse_package
    from lifeos.modules.workspaces.rounds import FeedbackRounds

    on_ticket = _ticket_section(vault, folder, ticket)
    parts: list[str] = [on_ticket] if on_ticket else []
    try:
        text = vault.resolve(f"{folder}/{PACKAGE_FILE}").read_text(encoding="utf-8")
        package = parse_package(text, folder)
    except (OSError, ValueError):
        package = None
    rounds = FeedbackRounds(vault)
    for document in package.documents if package else []:
        source = package.rel(document.source) if package else ""
        blocks: list[str] = []
        for info in reversed(rounds.rounds(source, current_sha="")):
            if info.state != "sealed":
                continue
            lines: list[str] = []
            for item in rounds.sealed(source, info.round).items:
                quote = " ".join(item.quote.split())
                comment = " ".join(item.feedback.split())
                if item.scope == "edit":
                    after = " ".join(item.after.split())
                    why = f" (reason: {comment})" if comment else ""
                    lines.append(f"- “{quote}” → the owner rewrote it as: “{after}”{why}")
                    continue
                if item.region is not None:
                    where = f"page {item.region.page}" + (f", “{quote}”" if quote else "")
                else:
                    where = f"“{quote}”" if quote else "(whole document)"
                lines.append(f"- {where} → {comment}")
            if lines:
                day = (info.sealed_at or info.created_at or "")[:10]
                blocks.append(f"### Round of {day}\n\n" + "\n".join(lines))
        if blocks:
            parts.append(f"## {document.label}\n\n" + "\n\n".join(blocks))
    if not parts:
        return ""
    head = (
        "# The owner's review comments\n\n"
        "Every comment of the owner on the drafts of this application, in the order of the "
        "review rounds. The first draft is in `first-draft-letter.md` and `first-draft-cv.md`, "
        "the current text in the documents next to this file. Written by LifeOS; do not edit."
    )
    return head + "\n\n" + "\n\n".join(parts) + "\n"


def write_comments(vault: Vault, folder: str, ticket: list[str] | None = None) -> list[str]:
    """Write ``Comments.md`` of an application; returns the path when there are comments."""
    text = comments_markdown(vault, folder, ticket)
    if not text:
        return []
    rel = f"{folder}/{COMMENTS_FILE}"
    write_atomic(vault.resolve(rel), text)
    return [rel]


class Applications:
    def __init__(
        self,
        vault: Vault,
        jobs: JobStore,
        github: Callable[[], Any] | None,
        repo: str | None,
        project_ref: str | None,
        committer: Callable[[list[str], str], None] | None = None,
        timezone: str = "UTC",
        files: FileStore | None = None,
        sheets: Any = None,  # lifeos.modules.sheets.service.Sheets
    ) -> None:
        self.vault = vault
        self.files = files
        self.sheets = sheets
        self.jobs = jobs
        self.github = github
        self.repo = repo
        self.project_ref = project_ref
        self.committer = committer
        self.tz = ZoneInfo(timezone)
        self._lock = threading.Lock()
        # told about every application that was started (ticket number, index entry): the
        # control room writes its contract from it
        self.on_started: Callable[[int, dict[str, Any]], Any] | None = None
        # told when an application's folder moved (ticket number, new folder)
        self.on_moved: Callable[[int, str], Any] | None = None
        # the posting behind the key of an assigned application (it is not in the pool)
        self.assigned_posting: Callable[[str], Posting | None] | None = None

    def missing(self) -> list[str]:
        missing = []
        if self.github is None:
            missing.append("LIFEOS_GITHUB_TOKEN")
        if not self.repo:
            missing.append("LIFEOS_APPLICATIONS_REPO (or LIFEOS_GITHUB_REPOS)")
        if not self.project_ref:
            missing.append("LIFEOS_APPLICATIONS_PROJECT")
        return missing

    def index(self) -> dict[str, dict[str, Any]]:
        path = self.vault.resolve(INDEX_FILE)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def list(self) -> list[dict[str, Any]]:
        rows = [{"issue": int(n), **entry} for n, entry in self.index().items()]
        return sorted(rows, key=lambda r: r.get("created", ""), reverse=True)

    def start(self, posting_key: str | None = None, manual: ManualPosting | None = None,
              assigned: Assigned | None = None, picked: str = "",
              maybe: bool = False) -> dict[str, Any]:  # fmt: skip
        """Start an application to a posting of the pool, to one pasted by hand, or to one
        the employment service assigned. An assigned one goes to **Active** at once (the owner
        has to apply anyway), as the last step: the writer must find the folder. ``picked``:
        the daily picks started it, not the owner, and why; ``maybe``: the AI was not sure, so
        the ticket says so and is only written when the owner moves it."""
        if self.missing():
            raise ApplicationError(f"not set up: {', '.join(self.missing())}", 409)
        if sum(x is not None for x in (posting_key, manual, assigned)) != 1:
            raise ApplicationError("give either a posting or a manual posting")
        if posting_key is not None and is_assigned(posting_key):
            raise ApplicationError("an assigned posting is started from its referral", 400)
        parked = self.parked().get(posting_key) if posting_key and not picked else None
        if parked is not None and self._own_again(parked):
            entry = self.index()[str(parked.number)]
            return {"issue": parked.number, "url": parked.url, "folder": entry["folder"]}
        with self._lock:
            imported = None
            if assigned is not None:
                posting, imported = assigned.posting, assigned.received
            elif posting_key is not None:
                posting = self.jobs.posting(posting_key)
                entry = self.jobs.entry(posting_key)
                if posting is None or entry is None:
                    raise ApplicationError("posting not found", 404)
                if entry.get("application"):
                    raise ApplicationError("already in application: " + entry["application"], 409)
                imported = entry.get("firstSeen")
            else:
                assert manual is not None
                posting = Posting(
                    source="manual",
                    id=datetime.now(UTC).strftime("%Y%m%d%H%M%S"),
                    url=manual.url,
                    title=manual.title,
                    company=manual.company,
                    description=manual.text,
                )
                if manual.place:
                    from lifeos.modules.jobsearch.model import Location

                    posting.locations = [Location(city=manual.place)]

            day = datetime.now(self.tz).date().isoformat()
            drafts = ASSIGNED_STAGES[0] if assigned is not None else DRAFTS_DIR
            folder = f"{drafts}/{folder_name(day, posting.company, posting.title)}"
            if assigned is not None:
                folder = _free(self.vault, folder)
            address = self._address_for(
                posting_key, posting, assigned.scenario if assigned is not None else None
            )
            issue = self._create_ticket(
                posting,
                folder,
                address.label or address.key if address else "",
                assigned=assigned is not None,
                picked=picked,
                maybe=maybe,
            )

            created = datetime.now(UTC).isoformat(timespec="seconds")
            write_atomic(
                self.vault.resolve(f"{folder}/Posting.md"), posting_markdown(posting, imported)
            )
            front = {
                "company": posting.company,
                "position": posting.title,
                "ticket": issue["url"],
                "posting": posting.key,
                "created": created,
            }
            if address:
                front["address"] = address.key
            if assigned is not None:
                front["assigned"] = posting.source
            text = (
                f"# Application: {posting.company} – {posting.title}\n\n"
                f"Ticket: {issue['url']}\n\nPosting: [[Posting]]\n\n## History\n\n"
                f"- {day}: {f'picked automatically ({picked})' if picked else 'selected'} "
                f"for an application (column {NEW})\n"
            )
            summary = self.vault.resolve(f"{folder}/Application.md")
            write_atomic(summary, dump_front(front) + "\n" + text)

            index = self.index()
            index[str(issue["number"])] = {
                "folder": folder,
                "title": posting.title,
                "company": posting.company,
                "posting": posting.key,
                "issue_id": issue["id"],
                "issue_url": issue["url"],
                "item_id": issue["item_id"],
                "created": created,
            }
            if assigned is not None:
                index[str(issue["number"])]["assigned"] = posting.source
            if picked:
                index[str(issue["number"])]["picked"] = picked
            write_atomic(
                self.vault.resolve(INDEX_FILE), json.dumps(index, ensure_ascii=False, indent=1)
            )
            if posting_key is not None:
                self.jobs.mark(posting_key, application=issue["url"])
            if self.committer:
                message = f"application: new – {posting.company}, {posting.title}\n"
                self.committer([folder], message)
            if self.on_started is not None:
                try:
                    self.on_started(issue["number"], index[str(issue["number"])])
                except Exception:  # the application exists; the room catches up on its own
                    log.exception("control room: contract for #%s not written", issue["number"])
            out: dict[str, Any] = {"issue": issue["number"], "url": issue["url"],
                                   "folder": folder}  # fmt: skip
            if assigned is not None:
                out["active"] = self._activate(issue["item_id"])
            elif not picked:
                self._to_the_top(issue["item_id"])
            return out

    def board(self) -> dict[int, BoardItem]:
        """The applications on the board by ticket number, as the board shows them now."""
        gh, project = self._project()
        known = self.index()
        items = board_items(gh.project_items(project.id), project.fields)
        return {i.number: i for i in items if str(i.number) in known}

    def move(self, item: BoardItem, column: str) -> None:
        """Move a ticket to another column. The board watcher sees it at its next round and
        does what the column asks for."""
        gh, project = self._project()
        gh.set_field(project.id, item.item_id, project.fields[STATUS], column)

    def bring_back(self, item: BoardItem, picked: str) -> None:
        """A posting that was set aside or parked is picked again: its ticket returns to New.
        ``picked`` is empty when the owner starts the application himself."""
        parked = bool(self.index()[str(item.number)].get("parked"))
        if parked:
            gh, project = self._project()
            gh.unarchive_item(project.id, item.item_id)
            gh.update_issue(item.issue_id, {"state": "OPEN"})
        self.move(item, NEW)
        with self._lock:
            index = self.index()
            entry = index[str(item.number)]
            entry.pop("parked", None)
            entry.pop("picked", None)
            if picked:
                entry["picked"] = picked
            self._write_index(index)
            if parked:
                self.jobs.mark(entry["posting"], application=entry["issue_url"])

    def park(self, item: BoardItem) -> None:
        """A pick that lost against better postings leaves the board without a trace for the
        owner: the ticket is closed and archived, the posting is back in the pool. When it is
        picked again, the same ticket returns with its comments."""
        gh, project = self._project()
        with self._lock:  # first the index: the board job must not take it for deleted
            index = self.index()
            entry = index[str(item.number)]
            entry["parked"] = datetime.now(UTC).isoformat(timespec="seconds")
            self._write_index(index)
        try:
            gh.archive_item(project.id, item.item_id)
        except GitHubError:
            with self._lock:  # it still lies in New
                index = self.index()
                index[str(item.number)].pop("parked", None)
                self._write_index(index)
            raise
        self.jobs.mark(entry["posting"], application=None)
        gh.update_issue(item.issue_id, {"state": "CLOSED"})

    def parked(self) -> dict[str, BoardItem]:
        """The parked tickets by their posting."""
        return {
            str(e["posting"]): BoardItem(
                item_id=e["item_id"], issue_id=e["issue_id"], number=int(n),
                title=f"{e.get('company', '')} – {e.get('title', '')}",
                url=e["issue_url"], state="CLOSED", status=None,
            )
            for n, e in self.index().items() if e.get("parked")
        }  # fmt: skip

    def arrange(self, items: list[BoardItem]) -> None:
        """Put these tickets on top of the board, in this order."""
        gh, project = self._project()
        after: str | None = None
        for item in items:
            gh.place_item(project.id, item.item_id, after)
            after = item.item_id

    def _to_the_top(self, item_id: str) -> None:
        """What the owner started himself is written first. Only a matter of order: when the
        board refuses, the application exists all the same."""
        try:
            gh, project = self._project()
            gh.place_item(project.id, item_id, None)
        except GitHubError:
            log.exception("the new ticket could not be put on top")

    def _own_again(self, parked: BoardItem) -> bool:
        """The owner starts an application whose ticket is parked. False when that ticket was
        deleted meanwhile: it is forgotten, and a new one is made."""
        try:
            self.bring_back(parked, "")
        except GitHubError as exc:
            if not _is_gone(exc):
                raise
            self.forget(parked.number, "was deleted on GitHub")
            return False
        self._to_the_top(parked.item_id)
        return True

    def _write_index(self, index: dict[str, dict[str, Any]]) -> None:
        write_atomic(
            self.vault.resolve(INDEX_FILE), json.dumps(index, ensure_ascii=False, indent=1)
        )

    def _project(self) -> tuple[Any, Any]:
        if self.missing():
            raise ApplicationError(f"not set up: {', '.join(self.missing())}", 409)
        assert self.github is not None and self.project_ref
        gh = self.github()
        return gh, gh.project(*split_project(self.project_ref))

    def _activate(self, item_id: str) -> bool:
        """Move a ticket to Active. False when the board refused: the application exists,
        and the owner moves the ticket himself."""
        assert self.github is not None and self.project_ref
        try:
            gh = self.github()
            project = gh.project(*split_project(self.project_ref))
            gh.set_field(project.id, item_id, project.fields[STATUS], ACTIVE)
        except GitHubError:
            log.exception("the new ticket could not be moved to %s", ACTIVE)
            return False
        return True

    def resnapshot(self, number: int) -> str:
        """Write ``Posting.md`` of an application again from the stored posting (a repair:
        the snapshot was lost or never written). An existing snapshot is left alone."""
        entry = self.index().get(str(number))
        if entry is None:
            raise ApplicationError(f"no application for ticket #{number}", 404)
        folder = str(entry.get("folder") or "")
        path = self.vault.resolve(f"{folder}/Posting.md")
        if path.is_file():
            return "the snapshot is there"
        key = str(entry.get("posting") or "")
        if is_assigned(key):
            posting = self.assigned_posting(key) if self.assigned_posting else None
        else:
            posting = self.jobs.posting(key) if key and not key.startswith("manual:") else None
        if posting is None:
            raise ApplicationError("the posting is no longer stored; paste it by hand", 409)
        stored = ({} if is_assigned(key) else self.jobs.entry(key)) or {}
        write_atomic(path, posting_markdown(posting, stored.get("firstSeen")))
        if self.committer:
            self.committer([folder], f"application: snapshot restored, ticket #{number}\n")
        return "snapshot written again"

    def reconcile(self, on_board: set[str]) -> list[str]:
        """Applications whose board item is gone: if the issue was deleted, forget them.

        An issue that still exists but was only taken off the board is the user's choice
        and stays as it is.
        """
        if self.github is None or not self.repo:
            return []
        gh = None
        events = []
        for number, entry in self.index().items():
            if entry.get("item_id") in on_board or entry.get("parked"):
                continue
            gh = gh or self.github()
            try:
                gh.issue(self.repo, int(number))
            except GitHubError as exc:
                if _is_gone(exc) and self.forget(int(number), "was deleted on GitHub"):
                    events.append(f"#{number} deleted on GitHub: posting released")
        return events

    def forget(self, number: int, reason: str) -> bool:
        """The ticket is gone (deleted on GitHub): roll the application back.

        The posting loses its "in application" mark so it can be applied to again, and the
        folder moves to ``Applications/Archive/`` marked as abandoned, so its drafts are
        never taken as a model (only what lies in ``Applications/Sent/`` is).
        """
        with self._lock:
            index = self.index()
            entry = index.pop(str(number), None)
            if entry is None:
                return False
            posting = entry.get("posting")
            if posting and not is_assigned(posting) and self.jobs.entry(posting) is not None:
                self.jobs.mark(posting, application=None)
            folder = entry.get("folder")
            archived = self.archive(folder, f"ticket #{number} {reason}") if folder else None
            write_atomic(
                self.vault.resolve(INDEX_FILE), json.dumps(index, ensure_ascii=False, indent=1)
            )
            if self.committer and folder:
                paths = [folder, f"{FEEDBACK}/{folder}"]
                paths += [archived, f"{FEEDBACK}/{archived}"] if archived else []
                self.committer(paths, f"application: abandoned – ticket #{number} {reason}\n")
            return True

    # -- the project sheet of an application ------------------------------------------------

    def _folder_of(self, folder: str) -> str:
        """``folder`` checked: an application folder of the vault."""
        folder = folder.strip("/")
        if not is_application_folder(folder):
            raise ApplicationError("not an application folder", 404)
        if not self.vault.resolve(f"{folder}/Application.md").is_file():
            raise ApplicationError("not an application folder", 404)
        return folder

    def project_sheet(self, folder: str) -> dict[str, Any]:
        """Which project sheet goes out with this application.

        ``Application.md`` names it (``project_sheet: <slug>`` or ``none``); without an entry
        it is the default sheet. Once sent, ``sent.yaml`` says which version went out.
        """
        from lifeos.modules.sent.service import SENT_FILE
        from lifeos.modules.sheets.service import NONE

        folder = self._folder_of(folder)
        summary = self.vault.resolve(f"{folder}/Application.md").read_text(encoding="utf-8")
        chosen = str(front_matter(summary).get("project_sheet") or "").strip()
        slugs = self.sheets.slugs() if self.sheets else []
        sent = None
        record = self.vault.resolve(f"{folder}/{SENT_FILE}")
        if record.is_file():
            data = yaml.safe_load(record.read_text(encoding="utf-8")) or {}
            sent = {"sheet": (data.get("documents") or {}).get("sheet")}
        if chosen != NONE and chosen not in slugs:
            chosen = (self.sheets.default() if self.sheets else None) or NONE
        return {"folder": folder, "sheet": chosen, "options": [*slugs, NONE], "sent": sent}

    def set_project_sheet(self, folder: str, slug: str) -> dict[str, Any]:
        from lifeos.modules.sent.service import SENT_FILE
        from lifeos.modules.sheets.service import NONE

        folder = self._folder_of(folder)
        if self.vault.resolve(f"{folder}/{SENT_FILE}").is_file():
            raise ApplicationError("this application was sent; its sheet is fixed", 409)
        if slug != NONE and (self.sheets is None or slug not in self.sheets.slugs()):
            raise ApplicationError(f"no project sheet {slug!r}", 404)
        with self._lock:
            path = self.vault.resolve(f"{folder}/Application.md")
            text = path.read_text(encoding="utf-8")
            front = front_matter(text)
            body = text[text.find("\n---\n", 4) + 5 :] if front else "\n" + text
            front["project_sheet"] = slug
            write_atomic(path, dump_front(front) + body)
        if self.committer:
            name = folder.rsplit("/", 1)[-1]
            self.committer([f"{folder}/Application.md"], f"application: sheet {slug} – {name}\n")
        return self.project_sheet(folder)

    # -- sender address ---------------------------------------------------------------------

    def _address_for(self, posting_key: str | None, posting: Posting,
                     scenario_key: str | None = None) -> Address | None:  # fmt: skip
        """The sender address a new application starts with: the one of the posting's living
        scenario (``address`` / ``address_in`` in the scenarios), else the default one.
        ``scenario_key``: the scenario of a posting that is not in the pool."""
        from lifeos.modules.career.scenarios import address_of, load_scenarios

        try:
            personal = load_personal(self.vault)
        except ProfileError:
            return None
        key = ""
        if posting_key is not None or scenario_key is not None:
            wanted = scenario_key
            if posting_key is not None:
                stored = self.jobs.fits([posting_key]).get(posting_key)
                wanted = stored[0].get("scenario") if stored else None
            scenario = next((s for s in load_scenarios(self.vault) if s.key == wanted), None)
            key = address_of(scenario, [loc.region for loc in posting.locations])
        return personal.address(key)

    def address(self, folder: str) -> dict[str, Any]:
        """Which sender address the documents of this application carry.

        ``Application.md`` names it (``address: <key>``); without an entry it is the default
        address. Fixed once the application was sent.
        """
        from lifeos.modules.sent.service import SENT_FILE

        folder = self._folder_of(folder)
        try:
            personal = load_personal(self.vault)
        except ProfileError as exc:
            raise ApplicationError(str(exc), 409) from exc
        chosen = personal.address(application_address(self.vault, folder))
        return {
            "folder": folder,
            "address": chosen.key if chosen else "",
            "options": [
                {"key": a.key, "label": a.label or a.key, "street": a.street, "city": a.city}
                for a in personal.addresses
            ],
            "sent": self.vault.resolve(f"{folder}/{SENT_FILE}").is_file(),
        }

    def set_address(self, folder: str, key: str) -> dict[str, Any]:
        from lifeos.modules.sent.service import SENT_FILE

        folder = self._folder_of(folder)
        if self.vault.resolve(f"{folder}/{SENT_FILE}").is_file():
            raise ApplicationError("this application was sent; its address is fixed", 409)
        try:
            known = {a.key for a in load_personal(self.vault).addresses}
        except ProfileError as exc:
            raise ApplicationError(str(exc), 409) from exc
        if key not in known:
            raise ApplicationError(f"no address {key!r}", 404)
        with self._lock:
            path = self.vault.resolve(f"{folder}/Application.md")
            text = path.read_text(encoding="utf-8")
            front = front_matter(text)
            body = text[text.find("\n---\n", 4) + 5 :] if front else "\n" + text
            front["address"] = key
            write_atomic(path, dump_front(front) + body)
        if self.committer:
            name = folder.rsplit("/", 1)[-1]
            self.committer([f"{folder}/Application.md"], f"application: address {key} – {name}\n")
        return self.address(folder)

    # -- sent -------------------------------------------------------------------------------

    def sent(self, item: Any) -> str | None:
        """Board handler for "Sent": freeze what went out and move the application to ``Sent/``.

        The folder moves from ``Drafts/`` to ``Sent/`` first, with the feedback rounds on its
        documents: what lies there is what the owner judged ready to send, the model for
        later applications. Then the review package is frozen: the generated PDFs are stored
        once, dated today, in the file store (the vault stays text only). ``sent.yaml``
        records the facts and the documents, with the version of the project sheet and the
        certificates of today (see ``lifeos.modules.sent``). ``Comments.md`` gets every
        comment of the owner, and ``Application.md`` records the date. ``draft.json`` stays
        in the folder as the structured record of what was sent.
        """
        from lifeos.modules.applications.candidates import package_names
        from lifeos.modules.reviews.package import PACKAGE_FILE
        from lifeos.modules.reviews.service import ReviewService
        from lifeos.modules.sent.service import application_store

        entry = self.index().get(str(item.number)) or {}
        folder = entry.get("folder")
        if not folder or not self.vault.resolve(f"{folder}/{PACKAGE_FILE}").is_file():
            return "no review package, nothing frozen"
        names = package_names(self.vault, folder)
        if not self.vault.resolve(f"{folder}/{names['draft']}").is_file():
            # two candidates wait: there are no documents before the owner chose one
            return NOT_CHOSEN
        day = datetime.now(self.tz).date().isoformat()
        notes: list[str] = []
        with self._lock:
            paths = self._to_sent(item.number, folder)
            folder = self.index()[str(item.number)]["folder"]
            reviews = ReviewService(self.vault, files=self.files)
            package = reviews.load(folder)
            store = application_store(folder) if self.files else None
            frozen_paths = reviews.freeze(folder, day, into=store)
            if not frozen_paths:
                if paths and self.committer:  # moved now, frozen before: keep the move
                    name = folder.rsplit("/", 1)[-1]
                    self.committer(paths, f"application: moved to Sent – {name}\n")
                return "already frozen"
            paths += frozen_paths
            frozen = reviews.load(folder)
            pdfs = [d.view.file for d in frozen.documents if d.view.type == "pdf" and d.view.file]
            names = ", ".join(p.rsplit("/", 1)[-1] for p in pdfs)
            # texts the owner edited on the review page but never sent as feedback: sealed
            # now, so the comments below show them
            for d in package.documents:
                generated = d.view.generator in (LETTER_GENERATOR, CV_GENERATOR)
                if generated and self.vault.resolve(package.rel(d.source)).is_file():
                    paths += reviews.feedback.seal_edits(package.rel(d.source))
            paths += write_comments(self.vault, folder)
            if self.files is not None:
                paths += self.record_sent(folder, day, entry.get("issue_url"), notes)
            summary = self.vault.resolve(f"{folder}/Application.md")
            if summary.is_file():
                text = summary.read_text(encoding="utf-8").rstrip("\n")
                write_atomic(summary, f"{text}\n- {day}: sent; frozen: {names}\n")
                paths.append(f"{folder}/Application.md")
        if self.committer:
            name = folder.rsplit("/", 1)[-1]
            self.committer(paths, f"application: sent – {name}\n")
        return "; ".join([f"frozen: {names}", *notes])

    def _to_sent(self, number: int, folder: str) -> list[str]:
        """Move the application of ticket ``number`` into ``Sent/`` (no-op when it is there);
        returns the vault paths that changed."""
        if is_sent_folder(folder):
            return []
        name = folder.rsplit("/", 1)[-1]
        target = _free(self.vault, f"{stage_dirs(folder)[1]}/{name}")
        paths = move_application(self.vault, folder, target)
        index = self.index()
        if str(number) in index:
            index[str(number)]["folder"] = target
            write_atomic(
                self.vault.resolve(INDEX_FILE), json.dumps(index, ensure_ascii=False, indent=1)
            )
        if self.on_moved is not None:
            try:
                self.on_moved(number, target)
            except Exception:  # the folder moved; the room catches up on its own
                log.exception("control room: new folder of #%s not recorded", number)
        return paths

    def record_sent(self, folder: str, day: str, ticket: str | None, notes: list[str]) -> list[str]:
        """Write ``sent.yaml`` for a frozen application; returns the vault paths written.

        ``notes`` receives what could not be attached (no sheet, no certificates).
        """
        from lifeos.modules.applications.candidates import planned, read_choice
        from lifeos.modules.reviews.service import ReviewService
        from lifeos.modules.sent.service import SENT_FILE, build_record, freeze_certificates
        from lifeos.modules.sheets.service import NONE, SheetError, stored_pdf

        assert self.files is not None
        paths: list[str] = []
        documents: dict[str, Any] = {}
        frozen = ReviewService(self.vault, files=self.files).load(folder)
        stored = [d for d in frozen.documents if d.view.type == "pdf" and d.view.store == "files"]
        # the letter comes first in an application's package, the CV second
        for key, doc in zip(("letter", "cv"), stored, strict=False):
            documents[key] = doc.view.file
        slug = self.project_sheet(folder)["sheet"]
        if self.sheets is not None and slug != NONE:
            name = folder.rsplit("/", 1)[-1]
            try:
                version, written = self.sheets.ensure_version(slug, f"auto: sent {name}")
                documents["sheet"] = {
                    "slug": slug,
                    "version": version,
                    "file": stored_pdf(slug, version),
                }
                paths += written
            except SheetError as exc:
                notes.append(f"no project sheet ({exc})")
        else:
            notes.append("no project sheet")
        certificates = freeze_certificates(self.files, day)
        if certificates:
            documents["certificates"] = certificates
        else:
            notes.append("no certificates stored")
        record = build_record(self.vault, folder, day, documents, ticket)
        choice = read_choice(self.vault, folder)
        chosen = planned(choice).get(str(choice.get("chosen") or ""))
        if chosen is not None:  # which pair wrote what went out
            record["candidate"] = {"key": str(choice["chosen"]), "pair": chosen.get("pair"),
                                   "version": chosen.get("version")}  # fmt: skip
        write_atomic(
            self.vault.resolve(f"{folder}/{SENT_FILE}"),
            yaml.safe_dump(record, allow_unicode=True, sort_keys=False),
        )
        return [*paths, f"{folder}/{SENT_FILE}"]

    def archive(self, folder: str, reason: str) -> str | None:
        """Move an application folder to the archive and mark it as never sent."""
        source = self.vault.resolve(folder)
        if not source.is_dir():
            return None
        target_rel = _free(self.vault, f"{stage_dirs(folder)[2]}/{source.name}")
        move_application(self.vault, folder, target_rel)
        target = self.vault.resolve(target_rel)
        summary = target / "Application.md"
        day = datetime.now(self.tz).date().isoformat()
        if summary.is_file():
            text = summary.read_text(encoding="utf-8")
            front = front_matter(text)
            body = text[text.find("\n---\n", 4) + 5 :] if front else text
            front |= {"status": "abandoned", "abandoned": day, "reason": reason}
            title, _, rest = body.lstrip("\n").partition("\n")
            notice = (
                "> **Abandoned, never sent.** The drafts in this folder did not pass a final "
                "review. Do not use them as an example or template."
            )
            body = f"{title}\n\n{notice}\n{rest.rstrip()}\n- {day}: {reason}; archived\n"
            write_atomic(summary, dump_front(front) + "\n" + body)
        return target_rel

    def _create_ticket(self, posting: Posting, folder: str, address: str = "",
                       assigned: bool = False, picked: str = "",
                       maybe: bool = False) -> dict[str, Any]:  # fmt: skip
        assert self.github is not None and self.repo and self.project_ref
        gh = self.github()
        meta = gh.repo(self.repo)
        if LABEL not in meta.labels:
            raise ApplicationError(f"label '{LABEL}' missing; run lifeos applications setup-board")
        owner, number = split_project(self.project_ref)
        project = gh.project(owner, number)
        for name in (STATUS, COMPANY_FIELD, POSTING_FIELD):
            if name not in project.fields:
                raise ApplicationError(f"board field '{name}' missing; run setup-board", 409)
        issue = gh.create_issue(
            meta.id,
            {
                "title": f"{MAYBE if maybe else ''}{posting.company} – {posting.title}"[:250],
                "body": issue_body(posting, folder, address, assigned, picked, maybe),
                "labelIds": [meta.labels[LABEL]],
            },
        )
        item_id = gh.add_to_project(project.id, issue["id"])
        gh.set_field(project.id, item_id, project.fields[STATUS], NEW)
        gh.set_field(project.id, item_id, project.fields[COMPANY_FIELD], posting.company)
        if posting.url:
            gh.set_field(project.id, item_id, project.fields[POSTING_FIELD], posting.url)
        return issue | {"item_id": item_id}
