"""What a contract is: a fixed schema with required fields, a deadline and a status.

A contract sits at one handover of a process ("application started", "order for the
circle") or belongs to one agent of a circle. Its status is worked out here, from data
only, when a version is stored:

- ``grey``: not due, or no longer valid because an input changed;
- ``running``: due and in flight (inside its deadline, or its agent is working);
- ``green``: fulfilled;
- ``red``: a check failed or the deadline passed. Red is the only fault signal.

A red contract says what kind of fault it is and where to pick the work up again
(:data:`REPAIRS`), so the owner and a supervising agent start a repair at the same place.

Contracts never hold texts. A field that stands for a document is a reference
(:func:`ref`): where the document lies and which state of it is meant.
"""

from __future__ import annotations

import contextlib
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

GREY = "grey"
RUNNING = "running"
GREEN = "green"
RED = "red"
STATUSES = (GREEN, RUNNING, GREY, RED)  # the order counters are shown in

# what kind of fault a red contract is
TECHNICAL = "technical"  # an exception, a usage limit, a timeout
QUALITY = "quality"  # a check or a rubric was not passed
MISSING = "missing"  # the deadline passed and nothing arrived

# entry points for a repair: the one action that picks the work up where it broke
REPAIR_SNAPSHOT = "recreate-snapshot"
REPAIR_FREEZE = "retry-freeze"
REPAIR_RESTART = "restart-circle"
REPAIR_RESUME = "resume-run"
REPAIRS: dict[str, str] = {
    REPAIR_SNAPSHOT: "Recreate the posting snapshot",
    REPAIR_FREEZE: "Retry freezing the documents",
    REPAIR_RESTART: "Restart the circle",
    REPAIR_RESUME: "Resume the run at this agent",
}

# pipeline contracts of the application process
C1, C2, C3, C4 = "C1", "C2", "C3", "C4"
PIPELINE = (C1, C2, C3, C4)
# agents of the application circle, clockwise, and in its middle the reviewer (its contract
# id stays "manager": it decides where the work goes, as the circle manager did before)
RESEARCH, WRITER, EDITOR = "research", "writer", "editor"
READER, MANAGER = "reader", "manager"
AGENTS = (RESEARCH, WRITER)
CENTER = (MANAGER,)
# the circle of 2026-12-08 (r43): editor in the ring, reader and manager in the middle
R43_AGENTS = (RESEARCH, WRITER, EDITOR)
R43_CENTER = (READER, MANAGER)
# the agents of the first circle (until 2026-12-08): their runs can still be looked at
STRATEGY, CV, LETTER = "strategy", "cv", "letter"
EARLIER_AGENTS = (RESEARCH, STRATEGY, CV, LETTER)


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    required: bool = True
    reference: bool = False  # a document (see ref()), shown as a link


@dataclass(frozen=True)
class ContractType:
    id: str
    label: str
    sender: str  # who writes it
    receiver: str  # who takes it over
    fields: tuple[FieldSpec, ...]
    deadline_minutes: int | None = None
    overdue: str = ""  # the reason shown when the deadline passes
    repair: str = ""  # the entry point offered when it is red


TYPES: dict[str, ContractType] = {
    t.id: t
    for t in (
        ContractType(
            C1,
            "Application started",
            "Start an application",
            "Application circle",
            (
                FieldSpec("snapshot", "Posting snapshot", reference=True),
                FieldSpec("company", "Company"),
                FieldSpec("folder", "Folder"),
                FieldSpec("ticket", "Ticket"),
            ),
            repair=REPAIR_SNAPSHOT,
        ),
        ContractType(
            C2,
            "Order for the circle",
            "Owner (ticket in Active)",
            "Application circle",
            (
                FieldSpec("ticket", "Ticket"),
                FieldSpec("comments", "Owner's comments", required=False),
            ),
            deadline_minutes=30,
            overdue="deadline passed: the circle did not start within 30 minutes",
            repair=REPAIR_RESTART,
        ),
        ContractType(
            C3,
            "Result",
            "Application circle",
            "Send / archive",
            (
                FieldSpec("cv_pdf", "CV (PDF)", reference=True),
                FieldSpec("letter_pdf", "Cover letter (PDF)", reference=True),
                FieldSpec("ticket", "Ticket"),
                FieldSpec("outcome", "Outcome of the circle"),
            ),
            deadline_minutes=60,
            overdue="deadline passed: no result within 60 minutes",
            repair=REPAIR_RESUME,
        ),
        ContractType(
            C4,
            "Archive",
            "Send / archive",
            "Examples",
            (
                FieldSpec("pdfs", "Frozen PDFs"),
                FieldSpec("examples", "Examples (letter and CV)"),
                FieldSpec("ticket", "Ticket"),
            ),
            deadline_minutes=30,
            overdue="deadline passed: nothing frozen within 30 minutes",
            repair=REPAIR_FREEZE,
        ),
    )
}

AGENT_LABELS = {RESEARCH: "Research", WRITER: "Writer", EDITOR: "Editor", READER: "Reader",
                MANAGER: "Reviewer", STRATEGY: "Strategy", CV: "CV",
                LETTER: "Cover letter"}  # fmt: skip
_COMMENTS = FieldSpec("comments", "Owner's comments taken", required=False)
_ASSESSMENT = FieldSpec("assessment", "Reviewer's assessment", required=False)

# Inside the circle: research hands its notes to the writer, the writer its draft to the
# reviewer in the middle, who sends it back once with concrete points or lets it go to the
# owner. These contracts exist per run and per step.
TYPES.update({
    t.id: t
    for t in (
        ContractType(
            RESEARCH, "Research notes", AGENT_LABELS[RESEARCH], AGENT_LABELS[WRITER],
            (FieldSpec("notes", "Research notes", reference=True),
             FieldSpec("searches", "Web searches", required=False),
             FieldSpec("sources", "Sources named", required=False),
             _COMMENTS, _ASSESSMENT),
            repair=REPAIR_RESUME,
        ),
        ContractType(
            WRITER, "Draft: CV and cover letter", AGENT_LABELS[WRITER], AGENT_LABELS[MANAGER],
            (FieldSpec("cv", "CV", reference=True),
             FieldSpec("letter", "Cover letter", reference=True),
             FieldSpec("plan", "The thread of the application", required=False),
             FieldSpec("pages", "Pages"),
             FieldSpec("fill", "Last CV page filled", required=False),
             FieldSpec("words", "Words of the letter (without address, subject and greeting)"),
             FieldSpec("entries", "Entries chosen from the master CV"),
             FieldSpec("master_updates", "Master CV updates from the owner's comments",
                       required=False),
             _COMMENTS, _ASSESSMENT),
            repair=REPAIR_RESUME,
        ),
        ContractType(
            EDITOR, "Edited draft (earlier circle)", AGENT_LABELS[EDITOR], AGENT_LABELS[READER],
            (FieldSpec("cv", "CV", reference=True),
             FieldSpec("letter", "Cover letter", reference=True),
             FieldSpec("changes", "Changes (where, before, after, why)", reference=True),
             FieldSpec("changed", "Number of changes", required=False),
             FieldSpec("pages", "Pages"),
             FieldSpec("words", "Words of the letter (without address, subject and greeting)"),
             _COMMENTS, _ASSESSMENT),
            repair=REPAIR_RESUME,
        ),
        ContractType(
            READER, "Reader's judgement (earlier circle)", AGENT_LABELS[READER],
            AGENT_LABELS[MANAGER],
            (FieldSpec("judgement", "Judgement", reference=True),
             FieldSpec("invite", "Would invite (1 to 5)"),
             FieldSpec("impression", "After twenty seconds", required=False),
             FieldSpec("weak", "Where interest drops", required=False),
             FieldSpec("followed", "Followed by the manager", required=False)),
            repair=REPAIR_RESUME,
        ),
        ContractType(
            MANAGER, "Reviewer's judgement", AGENT_LABELS[MANAGER], "Agents of the circle",
            (FieldSpec("decision", "Decision"),
             FieldSpec("round", "Round"),
             FieldSpec("scores", "Assessment per agent", required=False),
             FieldSpec("points", "Points for the writer (at most five)", required=False),
             FieldSpec("judgement", "Judgement", required=False, reference=True),
             FieldSpec("goal", "Judgement: defensible, as good as the sent ones, invite",
                       required=False),
             FieldSpec("rubrics", "Rubrics used (state)", required=False),
             FieldSpec("comments", "Owner's comments and who took them", required=False),
             FieldSpec("limits", "Stop limits", required=False)),
            repair=REPAIR_RESUME,
        ),
        # the first circle (until 2026-12-08 morning): kept so that its runs can be shown
        ContractType(
            STRATEGY, "Strategy (earlier circle)", AGENT_LABELS[STRATEGY], AGENT_LABELS[CV],
            (FieldSpec("document", "Strategy", reference=True),
             FieldSpec("requirements", "Requirements that count, with their evidence"),
             FieldSpec("gaps", "Gaps and how the application deals with them", required=False),
             _COMMENTS, _ASSESSMENT),
            repair=REPAIR_RESUME,
        ),
        ContractType(
            CV, "CV (earlier circle)", AGENT_LABELS[CV], AGENT_LABELS[LETTER],
            (FieldSpec("document", "CV", reference=True),
             FieldSpec("pages", "Pages", required=False),
             FieldSpec("entries", "Entries chosen from the master CV"),
             FieldSpec("evidence", "Evidence of the strategy shown", required=False),
             FieldSpec("master_updates", "Master CV updates from the owner's comments",
                       required=False),
             _COMMENTS, _ASSESSMENT),
            repair=REPAIR_RESUME,
        ),
        ContractType(
            LETTER, "Cover letter (earlier circle)", AGENT_LABELS[LETTER], AGENT_LABELS[MANAGER],
            (FieldSpec("document", "Cover letter", reference=True),
             FieldSpec("words", "Words (without address, subject and greeting)"),
             FieldSpec("pages", "Pages", required=False),
             FieldSpec("coverage", "Requirement → paragraph → evidence", required=False),
             _COMMENTS, _ASSESSMENT),
            repair=REPAIR_RESUME,
        ),
    )
})  # fmt: skip


def ref(path: str, store: str, root: Path | None = None) -> dict[str, Any]:
    """A reference to a document: where it lies (``vault`` or ``files``) and, when ``root``
    is given and the file exists, the state that is meant (a hash of its content)."""
    out: dict[str, Any] = {"path": path, "store": store}
    if root is not None:
        # no file, no state: the reference does not resolve then, and the check says so
        with contextlib.suppress(OSError):
            out["rev"] = hashlib.sha256((root / path).read_bytes()).hexdigest()[:12]
    return out


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


@dataclass
class Check:
    """One of the two checks of a contract: written by the sender, read by the receiver."""

    status: str = GREY
    reason: str = ""


def check_written(kind: ContractType, fields: dict[str, Any]) -> Check:
    """The sender's side: every required field is there, every reference names a state."""
    missing = [f.label for f in kind.fields if f.required and is_empty(fields.get(f.key))]
    if missing:
        return Check(RED, "missing: " + ", ".join(missing))
    unresolved = [
        f.label
        for f in kind.fields
        if f.reference and not is_empty(fields.get(f.key)) and not _resolves(fields[f.key])
    ]
    if unresolved:
        return Check(RED, "missing: " + ", ".join(unresolved))
    return Check(GREEN)


def _resolves(value: Any) -> bool:
    return isinstance(value, dict) and bool(cast("dict[str, Any]", value).get("rev"))


@dataclass
class State:
    """One stored version of a contract."""

    contract: str
    ticket: int
    status: str = GREY
    reason: str = ""
    fault: str = ""  # TECHNICAL | QUALITY | MISSING when red
    repair: str = ""  # entry point when red
    written: Check = field(default_factory=Check)
    read: Check = field(default_factory=Check)
    fields: dict[str, Any] = field(default_factory=dict[str, Any])
    deadline: str | None = None  # ISO time; None when there is none or it is met
    note: str = ""  # e.g. "circle is switched off", "invalid since step 5"
    error: str = ""  # the error text of a technical fault
    run: int | None = None
    step: int | None = None
    at: str = ""
    seq: int = 0


def settle(state: State, kind: ContractType, *, fulfilled: bool, now: str) -> State:
    """Work out the status of ``state`` from its checks, its deadline and the time.

    Order: a failed check is red (quality); an explicit technical error is red; fulfilled
    is green; a passed deadline is red (missing); a deadline that still runs is running;
    everything else keeps the status it was given (grey or running).
    """
    if state.error:
        state.status, state.fault = RED, TECHNICAL
        state.reason = state.reason or state.error.splitlines()[0][:200]
    elif RED in (state.written.status, state.read.status):
        failed = state.written if state.written.status == RED else state.read
        state.status, state.fault, state.reason = RED, QUALITY, state.reason or failed.reason
    elif fulfilled:
        state.status, state.fault, state.reason, state.deadline = GREEN, "", "", None
    elif state.deadline is not None and now >= state.deadline:
        state.status, state.fault, state.reason = RED, MISSING, kind.overdue
    elif state.deadline is not None:
        state.status, state.fault, state.reason = RUNNING, "", ""
    state.repair = kind.repair if state.status == RED else ""
    return state
