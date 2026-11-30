"""Start an application: ticket on the board, folder in the vault, link at the posting.

Layout in the vault (private): ``ready/knowledge/Career/Applications/<date> <company> –
<title>/`` with ``Application.md`` (links and history) and ``Posting.md`` (a snapshot, since
postings go offline). Which ticket belongs to which folder is kept in
``.lifeos/applications/index.json``.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from lifeos.connectors.github.client import GitHubError
from lifeos.core.extract.text import dump_front, front_matter
from lifeos.core.vault import STATE, Vault, write_atomic
from lifeos.modules.applications.board import (
    ACTIVE,
    COMPANY_FIELD,
    LABEL,
    NEW,
    POSTING_FIELD,
    STATUS,
    split_project,
)
from lifeos.modules.applications.profile import (
    APPLICATIONS_DIR,
    EXAMPLE_CVS_DIR,
    EXAMPLES_DIR,
    FIRST_DRAFT_CV,
    FIRST_DRAFT_LETTER,
)
from lifeos.modules.jobsearch.model import Posting
from lifeos.modules.jobsearch.store import JobStore

ARCHIVE_DIR = f"{APPLICATIONS_DIR}/Archive"
STATE_DIR = f"{STATE}/applications"
INDEX_FILE = f"{STATE_DIR}/index.json"
BOARD_STATE_FILE = f"{STATE_DIR}/board.json"
LETTER_GENERATOR = "application-letter"  # the view of the letter in the review package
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


def issue_body(posting: Posting, folder: str) -> str:
    lines = [
        f"**{posting.company}** – {posting.title}",
        "",
        f"- Place: {posting.place() or '–'}",
        f"- Posting: {posting.url}" if posting.url else "- Posting: (entered by hand)",
    ]
    if posting.skills:
        lines.append(f"- Technologies: {', '.join(posting.skills)}")
    lines += [
        "",
        f"Documents in the vault: `{folder}`",
        "",
        f"Move the ticket to **{ACTIVE}** and LifeOS drafts the cover letter and CV.",
    ]
    return "\n".join(lines)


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
    ) -> None:
        self.vault = vault
        self.jobs = jobs
        self.github = github
        self.repo = repo
        self.project_ref = project_ref
        self.committer = committer
        self.tz = ZoneInfo(timezone)
        self._lock = threading.Lock()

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

    def start(self, posting_key: str | None = None, manual: ManualPosting | None = None) -> dict:
        if self.missing():
            raise ApplicationError(f"not set up: {', '.join(self.missing())}", 409)
        if (posting_key is None) == (manual is None):
            raise ApplicationError("give either a posting or a manual posting")
        with self._lock:
            imported = None
            if posting_key is not None:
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
            folder = f"{APPLICATIONS_DIR}/{folder_name(day, posting.company, posting.title)}"
            issue = self._create_ticket(posting, folder)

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
            text = (
                f"# Application: {posting.company} – {posting.title}\n\n"
                f"Ticket: {issue['url']}\n\nPosting: [[Posting]]\n\n## History\n\n"
                f"- {day}: selected for an application (column {NEW})\n"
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
            write_atomic(
                self.vault.resolve(INDEX_FILE), json.dumps(index, ensure_ascii=False, indent=1)
            )
            if posting_key is not None:
                self.jobs.mark(posting_key, application=issue["url"])
            if self.committer:
                message = f"application: new – {posting.company}, {posting.title}\n"
                self.committer([folder], message)
            return {"issue": issue["number"], "url": issue["url"], "folder": folder}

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
            if entry.get("item_id") in on_board:
                continue
            gh = gh or self.github()
            try:
                gh.issue(self.repo, int(number))
            except GitHubError as exc:
                message = str(exc).lower()
                gone = "not found" in message or "could not resolve" in message
                if gone and self.forget(int(number), "was deleted on GitHub"):
                    events.append(f"#{number} deleted on GitHub: posting released")
        return events

    def forget(self, number: int, reason: str) -> bool:
        """The ticket is gone (deleted on GitHub): roll the application back.

        The posting loses its "in application" mark so it can be applied to again, and the
        folder moves to ``Applications/Archive/`` marked as abandoned, so its drafts are
        never taken as examples (only ``Applications/Examples/`` is).
        """
        with self._lock:
            index = self.index()
            entry = index.pop(str(number), None)
            if entry is None:
                return False
            posting = entry.get("posting")
            if posting and self.jobs.entry(posting) is not None:
                self.jobs.mark(posting, application=None)
            folder = entry.get("folder")
            archived = self.archive(folder, f"ticket #{number} {reason}") if folder else None
            write_atomic(
                self.vault.resolve(INDEX_FILE), json.dumps(index, ensure_ascii=False, indent=1)
            )
            if self.committer and folder:
                paths = [folder] + ([archived] if archived else [])
                self.committer(paths, f"application: abandoned – ticket #{number} {reason}\n")
            return True

    def sent(self, item: Any) -> str | None:
        """Board handler for "Sent": freeze the PDFs and keep letter and CV as examples.

        The review package of the application is frozen (the generated PDFs are stored
        once, dated today), the letter is copied to ``Applications/Examples/`` and the CV
        with its selection to ``Applications/Examples/CV/`` as models for future
        applications, and ``Application.md`` records the date. ``draft.json`` stays in the
        folder as the structured record of what was sent.
        """
        from lifeos.modules.reviews.package import PACKAGE_FILE
        from lifeos.modules.reviews.service import ReviewService

        entry = self.index().get(str(item.number)) or {}
        folder = entry.get("folder")
        if not folder or not self.vault.resolve(f"{folder}/{PACKAGE_FILE}").is_file():
            return "no review package, nothing frozen"
        reviews = ReviewService(self.vault)
        package = reviews.load(folder)
        letter = next((d for d in package.documents if d.view.generator == LETTER_GENERATOR),
                      None)  # fmt: skip
        cv = next((d for d in package.documents if d.view.generator == CV_GENERATOR), None)
        day = datetime.now(self.tz).date().isoformat()
        with self._lock:
            paths = reviews.freeze(folder, day)
            if not paths:
                return "already frozen"
            if letter is not None:
                paths.append(self._example(folder, package.rel(letter.source), entry, day))
            if cv is not None:
                paths.append(self._example_cv(folder, package.rel(cv.source), entry, day))
            summary = self.vault.resolve(f"{folder}/Application.md")
            if summary.is_file():
                text = summary.read_text(encoding="utf-8").rstrip("\n")
                files = ", ".join(p.rsplit("/", 1)[-1] for p in paths if p.endswith(".pdf"))
                write_atomic(summary, f"{text}\n- {day}: sent; frozen: {files}\n")
                paths.append(f"{folder}/Application.md")
        if self.committer:
            name = folder.rsplit("/", 1)[-1]
            self.committer(paths, f"application: sent – {name}\n")
        return "frozen: " + ", ".join(p.rsplit("/", 1)[-1] for p in paths if p.endswith(".pdf"))

    def _example(self, folder: str, letter: str, entry: dict[str, Any], day: str) -> str:
        """The sent letter in ``Examples/``: the writer reads the newest ones as models."""
        name = folder.rsplit("/", 1)[-1]
        rel = f"{EXAMPLES_DIR}/{name}.md"
        front = {
            "company": entry.get("company", ""),
            "position": entry.get("title", ""),
            "date": day,
            "source": f"LifeOS, sent application ({folder}/draft.json)",
        }
        body = self.vault.resolve(letter).read_text(encoding="utf-8").rstrip("\n")
        body += self._lessons(folder, letter, FIRST_DRAFT_LETTER)
        write_atomic(self.vault.resolve(rel), dump_front(front) + "\n" + body + "\n")
        return rel

    def _lessons(self, folder: str, source: str, first_draft: str) -> str:
        """What the owner corrected: the writer's first draft and every comment of the sealed
        review rounds on the document, oldest first. Empty without a first draft."""
        from lifeos.modules.workspaces.rounds import FeedbackRounds

        first = self.vault.resolve(f"{folder}/{first_draft}")
        if not first.is_file():
            return ""
        text = first.read_text(encoding="utf-8").strip()
        out = f"\n\n## First draft by the writer\n\n````markdown\n{text}\n````"
        rounds = FeedbackRounds(self.vault)
        lines = []
        for info in reversed(rounds.rounds(source, current_sha="")):
            if info.state != "sealed":
                continue
            for item in rounds.sealed(source, info.round).items:
                quote = " ".join(item.quote.split())
                comment = " ".join(item.feedback.split())
                if item.region is not None:
                    where = f"page {item.region.page}" + (f", “{quote}”" if quote else "")
                else:
                    where = f"“{quote}”" if quote else "(whole document)"
                lines.append(f"- {where} → {comment}")
        if lines:
            out += "\n\n## The owner's comments on the drafts\n\n" + "\n".join(lines)
        return out

    def _example_cv(self, folder: str, cv: str, entry: dict[str, Any], day: str) -> str:
        """The sent CV in ``Examples/CV/`` with its selection from the master CV (ids)."""
        name = folder.rsplit("/", 1)[-1]
        rel = f"{EXAMPLE_CVS_DIR}/{name}.md"
        front = {
            "company": entry.get("company", ""),
            "position": entry.get("title", ""),
            "date": day,
            "source": f"LifeOS, sent application ({folder}/draft.json)",
        }
        body = self.vault.resolve(cv).read_text(encoding="utf-8").rstrip("\n")
        draft = self.vault.resolve(f"{folder}/draft.json")
        if draft.is_file():
            selection = json.loads(draft.read_text(encoding="utf-8")).get("cv")
            if selection:
                text = json.dumps(selection, ensure_ascii=False, indent=1)
                body += f"\n\n## Selection\n\n```json\n{text}\n```"
        body += self._lessons(folder, cv, FIRST_DRAFT_CV)
        write_atomic(self.vault.resolve(rel), dump_front(front) + "\n" + body + "\n")
        return rel

    def archive(self, folder: str, reason: str) -> str | None:
        """Move an application folder to the archive and mark it as never sent."""
        source = self.vault.resolve(folder)
        if not source.is_dir():
            return None
        name = source.name
        target_rel = f"{ARCHIVE_DIR}/{name}"
        n = 2
        while self.vault.resolve(target_rel).exists():
            target_rel, n = f"{ARCHIVE_DIR}/{name} ({n})", n + 1
        target = self.vault.resolve(target_rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)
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

    def _create_ticket(self, posting: Posting, folder: str) -> dict[str, Any]:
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
                "title": f"{posting.company} – {posting.title}"[:250],
                "body": issue_body(posting, folder),
                "labelIds": [meta.labels[LABEL]],
            },
        )
        item_id = gh.add_to_project(project.id, issue["id"])
        gh.set_field(project.id, item_id, project.fields[STATUS], NEW)
        gh.set_field(project.id, item_id, project.fields[COMPANY_FIELD], posting.company)
        if posting.url:
            gh.set_field(project.id, item_id, project.fields[POSTING_FIELD], posting.url)
        return issue | {"item_id": item_id}
