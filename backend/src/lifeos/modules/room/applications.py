"""The application process in the room: who writes which pipeline contract, and when.

Pipeline: suggestions of the job search → (J7) start an application → (C1) start writing →
(C2) application circle → (C3) send / archive → (C4) sent applications → (C5) learning. J7 is
written here because it is about an application; the job search's contracts about days are
checked in :mod:`lifeos.modules.career.jobroom`. A new J7 makes J8 due: the job learning
(:mod:`lifeos.modules.career.joblearning`) compares the choice with the other suggestions.
"Start an application" and "send / archive" work as before and additionally leave their
contract here; the repairs of C1, C4, C5 and J8 live here too. The learning itself is run by
worker jobs (:mod:`lifeos.modules.applications.learning`): it takes long, and the board must
not wait for it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any, cast

import yaml

from lifeos.core.files import FileStore
from lifeos.core.vault import Vault
from lifeos.modules.applications.board import CLOSING, NEW, SENT, BoardItem
from lifeos.modules.applications.candidates import INVITED, REJECTED, outcome_of, set_outcome
from lifeos.modules.applications.profile import (
    COMMENTS_FILE,
    is_application_folder,
    is_assigned_folder,
    is_sent_folder,
)
from lifeos.modules.applications.service import NOT_CHOSEN, Applications
from lifeos.modules.room.contracts import (
    C5,
    GREEN,
    GREY,
    REPAIR_FREEZE,
    REPAIR_JOB_LEARN,
    REPAIR_LEARN,
    REPAIR_RESTART,
    REPAIR_RESUME,
    REPAIR_SNAPSHOT,
    Check,
    State,
    check_written,
    ref,
)
from lifeos.modules.room.service import APPLICATIONS, DAY, Room
from lifeos.modules.room.store import Repair, Subject

log = logging.getLogger("lifeos.room")

NOTHING_TO_FREEZE = "no review package, nothing frozen"  # what Applications.sent answers
J7 = "J7"  # an application started from a posting of the pool (the job search hands over)
J8 = "J8"  # the job learning takes the choice
Comments = Callable[[BoardItem], list[dict[str, Any]]]


class ApplicationRoom:
    def __init__(self, room: Room, vault: Vault, files: FileStore | None,
                 applications: Applications, comments: Comments | None = None,
                 repairs: bool = True) -> None:  # fmt: skip
        """``repairs``: this process runs the repairs of C1 and C4 (one process only, the
        web process: it is never blocked by a long agent run)."""
        self.room = room
        self.vault = vault
        self.files = files
        self.applications = applications
        self.comments = comments
        applications.on_started = self.started
        applications.on_moved = self.moved
        if repairs:
            room.actions[REPAIR_LEARN] = self._repair_learn
            room.actions[REPAIR_JOB_LEARN] = self._repair_job_learn
            room.actions[REPAIR_SNAPSHOT] = self._repair_snapshot
            room.actions[REPAIR_FREEZE] = self._repair_freeze

    # -- C1 -----------------------------------------------------------------------------------

    def started(self, number: int, entry: dict[str, Any], status: str = NEW) -> State:
        """An application exists: register it and write C1 from what is really in the vault."""
        folder = str(entry.get("folder") or "")
        self.room.subject(Subject(
            ticket=number,
            process=APPLICATIONS,
            company=str(entry.get("company") or ""),
            position=str(entry.get("title") or ""),
            folder=folder,
            url=str(entry.get("issue_url") or ""),
            status=status,
            status_since=str(entry.get("created") or ""),
            created=str(entry.get("created") or ""),
        ))  # fmt: skip
        there = bool(folder) and self.vault.resolve(folder).is_dir()
        fields: dict[str, Any] = {
            "snapshot": ref(f"{folder}/Posting.md", "vault", self.vault.root) if there else None,
            "company": entry.get("company") or "",
            "folder": folder if there else "",
            "ticket": {"number": number, "url": entry.get("issue_url") or "", "status": status},
        }
        state = self.room.started(number, fields)
        try:
            self.applied(number, entry, status, learn=True)
        except Exception:  # the job search's contract must not stop the application's
            log.exception("control room: J7 for #%s not written", number)
        return state

    def applied(self, number: int, entry: dict[str, Any], status: str = NEW,
                learn: bool = False) -> State | None:  # fmt: skip
        """J7: the application was started from a posting of the pool, and whether that
        posting had been suggested. Nothing for a posting pasted by hand or assigned by the
        employment service: they never were in the pool. ``learn``: a new choice, the job
        learning takes it (J8); applications registered later teach nothing new."""
        kind = self.room.definitions.contract(J7)
        key = str(entry.get("posting") or "")
        source = key.partition(":")[0]
        if kind is None or kind.subject == DAY or not key or entry.get("assigned"):
            return None
        if source == "manual":
            return None
        found = self.applications.jobs.suggestion(key)
        suggestion = ({"day": found["day"], "scenario": found["scenario"], "kind": found["kind"]}
                      if found else None)  # fmt: skip
        fields: dict[str, Any] = {
            "posting": key,
            "ticket": {"number": number, "url": entry.get("issue_url") or "", "status": status},
            "suggestion": suggestion,
        }
        note = (f"suggested on {found['day']} ({found['scenario']})" if found
                else "not suggested: started from the catalogue or the map")  # fmt: skip
        written = check_written(kind, fields)
        state = State(J7, number, written=written, fields=fields, note=note,
                      read=Check(GREEN) if written.status == GREEN else Check())  # fmt: skip
        state = self.room.put(state, fulfilled=written.status == GREEN)
        if learn and state.status == GREEN:
            self.job_learn_due(number)
        return state

    def job_learn_due(self, number: int) -> State | None:
        """J8 becomes due: the job learning compares the choice with what else was suggested.
        Only for an application with a J7 (a posting of the pool)."""
        if self.room.definitions.contract(J8) is None:
            return None
        applied = self.room.store.current(J7, number)
        if applied is None or not applied.fields.get("posting"):
            return None
        return self.room.learn_due(number, {"posting": applied.fields["posting"],
                                            "ticket": applied.fields.get("ticket")},
                                   contract=J8)  # fmt: skip

    def moved(self, number: int, folder: str) -> None:
        """The application's folder lies somewhere else now (it was sent or archived)."""
        subject = self.room.store.subject(number)
        if subject is not None and subject.folder != folder:
            self.room.store.upsert_subject(replace(subject, folder=folder))

    def backfill(self) -> int:
        """Applications the room does not know yet (started before it existed, or while it
        could not be written): register them from the index. Returns how many."""
        known = {s.ticket for s in self.room.store.subjects(APPLICATIONS)}
        added = 0
        has_j7 = self.room.definitions.contract(J7) is not None
        for number, entry in self.applications.index().items():
            if int(number) in known:
                # started before the job search had its contract: J7 once, from the index
                if has_j7 and self.room.store.current(J7, int(number)) is None:
                    subject = self.room.store.subject(int(number))
                    self.applied(int(number), entry, subject.status if subject else NEW)
                continue
            self.started(int(number), entry)
            sent = self._sent_record(str(entry.get("folder") or ""))
            if sent is not None:  # went out before the room existed: archived on that day
                self.room.archived(int(number), self._archive_fields(int(number), entry))
                self.room.store.close_subject(int(number), f"{sent}T00:00:00+00:00")
            added += 1
        return added

    def _sent_record(self, folder: str) -> str | None:
        """The day an application was sent (from ``sent.yaml``), or None."""
        from lifeos.modules.sent.service import SENT_FILE

        path = self.vault.resolve(f"{folder}/{SENT_FILE}") if folder else None
        if path is None or not path.is_file():
            return None
        try:
            data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return None
        if not isinstance(data, dict):
            return None
        return str(cast("dict[str, Any]", data).get("sent") or "") or None

    # -- C2 -----------------------------------------------------------------------------------

    def active(self, item: BoardItem) -> str | None:
        """Board handler for "Active": the order for the circle (C2)."""
        self._ensure(item.number)
        comments = self.comments(item) if self.comments else []
        fields: dict[str, Any] = {
            "ticket": {"number": item.number, "url": item.url, "status": item.status},
            "comments": comments,
        }
        self.room.ordered(item.number, fields)
        return None

    # -- C4 -----------------------------------------------------------------------------------

    def sent(self, item: BoardItem) -> str | None:
        """Board handler for "Sent": freeze as before, and leave C4 behind."""
        self._ensure(item.number)
        entry = self.applications.index().get(str(item.number)) or {}
        self.room.archive_due(item.number, {"ticket": self._ticket(item.number, entry, SENT)})
        return self._freeze(item.number, item)

    def _freeze(self, number: int, item: Any) -> str | None:
        entry = self.applications.index().get(str(number)) or {}
        due = {"ticket": self._ticket(number, entry, SENT)}
        try:
            note = self.applications.sent(item)
        except Exception as exc:
            self.room.archived(number, due, error=f"{type(exc).__name__}: {exc}")
            raise
        entry = self.applications.index().get(str(number)) or entry  # the folder moved
        if note == NOTHING_TO_FREEZE:
            self.room.archived(number, due, reason="freezing failed: no review package")
            return note
        if note == NOT_CHOSEN:
            self.room.archived(number, due, reason="freezing failed: choose one of the two "
                               "candidates on the review page first, then move the ticket to "
                               "Sent again")  # fmt: skip
            return note
        state = self.room.archived(number, self._archive_fields(number, entry))
        learning = self.room.store.current(C5, number)
        if state.status == GREEN and (learning is None or learning.status == GREY):
            self.learn_due(number)
        return note

    # -- how it ended ---------------------------------------------------------------------------

    def invited(self, item: BoardItem) -> str | None:
        """Board handler for the interview columns and beyond: the application did what it
        was written for."""
        return self._outcome(item, INVITED)

    def rejected(self, item: BoardItem) -> str | None:
        """Board handler for "Rejected". A rejection after an interview stays an invitation:
        the documents got the owner invited."""
        return self._outcome(item, REJECTED)

    def _outcome(self, item: BoardItem, outcome: str) -> str | None:
        entry = self.applications.index().get(str(item.number)) or {}
        folder = str(entry.get("folder") or "")
        if not folder or not self.vault.resolve(folder).is_dir():
            return None
        if outcome_of(self.vault, folder)["outcome"] == INVITED:
            return None
        day = datetime.now(self.applications.tz).date().isoformat()
        rel = set_outcome(self.vault, folder, outcome, day)
        if rel and self.applications.committer:
            name = folder.rsplit("/", 1)[-1]
            self.applications.committer([rel], f"application: outcome {outcome} – {name}\n")
        return f"outcome {outcome}" if rel else None

    # -- C5 -----------------------------------------------------------------------------------

    def learn_due(self, number: int) -> State | None:
        """The sent application waits for the learning agent (its worker job takes it).
        Nothing is learned from an assigned application: for it there is no C5."""
        if self.room.definitions.contract(C5) is None:
            return None
        entry = self.applications.index().get(str(number)) or {}
        if is_assigned_folder(str(entry.get("folder") or "")):
            return None
        return self.room.learn_due(number, {
            "application": str(entry.get("folder") or ""),
            "ticket": self._ticket(number, entry, SENT),
        })  # fmt: skip

    def _archive_fields(self, number: int, entry: dict[str, Any]) -> dict[str, Any]:
        """What really lies in the file store and in ``Sent/`` after freezing."""
        from lifeos.modules.reviews.service import ReviewService

        folder = str(entry.get("folder") or "")
        pdfs: list[dict[str, Any]] = []
        if self.files is not None and folder:
            try:
                package = ReviewService(self.vault, files=self.files).load(folder)
            except (OSError, ValueError, yaml.YAMLError):
                package = None
            for document in package.documents if package else []:
                view = document.view
                if view.type == "pdf" and view.store == "files" and view.file:
                    stored = ref(view.file, "files", self.files.root)
                    if stored.get("rev"):
                        pdfs.append(stored)
        kept = is_sent_folder(folder) and is_application_folder(folder)
        comments = ref(f"{folder}/{COMMENTS_FILE}", "vault", self.vault.root)
        return {
            "pdfs": pdfs if len(pdfs) >= 2 else [],  # letter and CV, or it is not frozen
            "folder": folder if kept and self.vault.resolve(folder).is_dir() else "",
            "comments": comments if comments.get("rev") else None,
            "ticket": self._ticket(number, entry, SENT),
        }

    # -- deadlines ----------------------------------------------------------------------------

    def sweep(self) -> None:
        """One round of the minute check: missed deadlines turn red, waiting repairs run."""
        self.room.sweep()
        self.room.run_repairs()

    # -- the board ----------------------------------------------------------------------------

    def observe(self, items: list[BoardItem]) -> None:
        self.backfill()
        self.room.observe({i.number: i.status or "" for i in items}, CLOSING)

    def _ensure(self, number: int) -> None:
        if self.room.store.subject(number) is None:
            entry = self.applications.index().get(str(number))
            if entry is not None:
                self.started(number, entry)

    def _ticket(self, number: int, entry: dict[str, Any], status: str) -> dict[str, Any]:
        return {"number": number, "url": entry.get("issue_url") or "", "status": status}

    # -- repairs ------------------------------------------------------------------------------

    def _repair_snapshot(self, repair: Repair) -> str:
        entry = self.applications.index().get(str(repair.ticket))
        if entry is None:
            raise LookupError(f"no application for ticket #{repair.ticket}")
        note = self.applications.resnapshot(repair.ticket)
        subject = self.room.store.subject(repair.ticket)
        state = self.started(repair.ticket, entry, subject.status if subject else NEW)
        return f"{note}; C1 is {state.status}"

    def _repair_freeze(self, repair: Repair) -> str:
        class Ticket:  # what Applications.sent reads of a board item
            number = repair.ticket

        note = self._freeze(repair.ticket, Ticket())
        return f"{note}; C4 is {self.room.current('C4', repair.ticket).status}"

    def _repair_learn(self, repair: Repair) -> str:
        entry = self.applications.index().get(str(repair.ticket)) or {}
        folder = str(entry.get("folder") or "")
        if not is_sent_folder(folder):
            raise LookupError(f"the application of ticket #{repair.ticket} was not sent")
        if is_assigned_folder(folder):
            raise LookupError("an assigned application: nothing is learned from it")
        state = self.learn_due(repair.ticket)
        if state is None:
            raise LookupError("there is no contract C5")
        return "the learning agent takes the application at its next round"

    def _repair_job_learn(self, repair: Repair) -> str:
        if self.job_learn_due(repair.ticket) is None:
            raise LookupError("no application to a posting of the pool, or no contract J8")
        return "the job learning takes the application at its next round"


def owner_comments(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The owner's comments of a ticket, numbered in the order they were written: the order
    for the circle. Comments of agents (they carry a marker) are left out."""
    from lifeos.agents import comments
    from lifeos.modules.reviews import handoff

    out: list[dict[str, Any]] = []
    for note in notes:
        body = str(note.get("body") or "").strip()
        if not body or comments.agent_of(body) is not None:
            continue
        sealed = handoff.parse_marker(body) is not None  # sent from the review page
        out.append({
            "n": len(out) + 1,
            "text": "review round sent from the review page" if sealed else body,
            "review": sealed,
            "at": str(note.get("createdAt") or ""),
            "url": str(note.get("url") or ""),
        })  # fmt: skip
    return out


def circle_repairs(room: Room, github: Callable[[], Any], project_ref: str) -> None:
    """Register the two entry points into the circle. Both free the ticket (the ``AI`` field
    is cleared, the ticket goes back to Active), so the agents take it at their next round:
    ``resume-run`` continues the broken run at the agent it broke in, ``restart-circle``
    begins a new run. They run in the worker, next to the agents."""
    from lifeos.agents.config import AI_FIELD
    from lifeos.agents.mirror import STATUS
    from lifeos.modules.applications.board import ACTIVE, board_items, split_project
    from lifeos.modules.room.service import CIRCLE

    def free(repair: Repair, fresh: bool) -> str:
        last = next(iter(room.store.runs(CIRCLE, repair.ticket, limit=1)), None)
        if last is not None and fresh:
            room.store.update_run(last.number, last.data | {"fresh": True}, last.cost_eur)
        gh = github()
        owner, number = split_project(project_ref)
        project = gh.project(owner, number)
        items = board_items(gh.project_items(project.id), project.fields)
        item = next((i for i in items if i.number == repair.ticket), None)
        if item is None:
            raise LookupError(f"ticket #{repair.ticket} is not on the applications board")
        gh.set_field(project.id, item.item_id, project.fields[AI_FIELD], None)
        if item.status != ACTIVE:
            gh.set_field(project.id, item.item_id, project.fields[STATUS], ACTIVE)
        state: dict[str, Any] = (last.data.get("state") or {}) if last else {}
        queue: list[str] = state.get("queue") or []
        if fresh or last is None or last.outcome not in ("running", "error"):
            return "ticket freed: the circle begins a new run at the next round of the agents"
        where = queue[0] if queue else "the manager"
        return (f"ticket freed: run {last.number} continues at {where} at the next round of "
                "the agents")  # fmt: skip

    room.actions[REPAIR_RESUME] = lambda repair: free(repair, fresh=False)
    room.actions[REPAIR_RESTART] = lambda repair: free(repair, fresh=True)
