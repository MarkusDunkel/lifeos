"""The room: the one way to write and read contracts, runs and events.

The page, the circle manager and the room manager all go through :class:`Room`; nobody
works out a colour of their own. Writing a contract settles its status from data
(:func:`lifeos.modules.room.contracts.settle`); :meth:`Room.sweep` turns contracts red
whose deadline passed, whether or not anybody is looking.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from lifeos.modules.room.contracts import (
    GREEN,
    GREY,
    PIPELINE,
    RED,
    REPAIRS,
    RUNNING,
    STATUSES,
    TYPES,
    Check,
    ContractType,
    State,
    check_written,
    settle,
)
from lifeos.modules.room.store import Repair, RoomStore, Run, Subject, now_iso

APPLICATIONS = "applications"  # the process of the pilot
CIRCLE = "applications-circle"  # its agent process (the id in deep links)
KEEP_DAYS = 7  # a closed application stays in the pipeline this long
CIRCLE_OFF = "the circle is switched off: the application writer handles this ticket"

Clock = Callable[[], datetime]
RepairAction = Callable[[Repair], str]


class RoomError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Room:
    def __init__(self, store: RoomStore, *, circle_enabled: bool = False,
                 clock: Clock | None = None) -> None:  # fmt: skip
        self.store = store
        self.circle_enabled = circle_enabled
        self.clock: Clock = clock or (lambda: datetime.now(UTC))
        self.actions: dict[str, RepairAction] = {}  # repairs this process can run itself
        self._lock = threading.Lock()

    def now(self) -> str:
        return now_iso(self.clock())

    def _later(self, minutes: int) -> str:
        return now_iso(self.clock() + timedelta(minutes=minutes))

    # -- writing ------------------------------------------------------------------------------

    def put(self, state: State, *, fulfilled: bool, kind: ContractType | None = None) -> State:
        """Settle ``state`` and store it as the next version of its contract."""
        kind = kind or TYPES[state.contract]
        was = self.store.current(state.contract, state.ticket)
        state = self.store.write(settle(state, kind, fulfilled=fulfilled, now=self.now()),
                                 self.now())  # fmt: skip
        if state.status == RED and (was is None or was.status != RED):
            self.store.add_event(
                state.ticket, "contract_red", state.at, run=state.run, step=state.step,
                detail={"contract": state.contract, "reason": state.reason, "fault": state.fault},
            )  # fmt: skip
        return state

    def subject(self, subject: Subject) -> None:
        self.store.upsert_subject(replace(subject, created=subject.created or self.now()))

    def started(self, ticket: int, fields: dict[str, Any]) -> State:
        """C1: an application was started. Green when folder and snapshot are there."""
        kind = TYPES["C1"]
        written = check_written(kind, fields)
        # the receiver's side of C1 is the same resolution check: nothing reads it later
        read = Check(GREEN) if written.status == GREEN else Check()
        state = State("C1", ticket, written=written, read=read, fields=fields)
        return self.put(state, fulfilled=written.status == GREEN)

    def ordered(self, ticket: int, fields: dict[str, Any]) -> State:
        """C2: the ticket arrived in Active, the owner's comments are the order."""
        kind = TYPES["C2"]
        if not self.circle_enabled:
            for contract in ("C2", "C3"):
                self.put(State(contract, ticket, fields=fields if contract == "C2" else {},
                               note=CIRCLE_OFF), fulfilled=False)  # fmt: skip
            return self.current("C2", ticket)
        state = State("C2", ticket, written=check_written(kind, fields), fields=fields,
                      deadline=self._later(kind.deadline_minutes or 0))  # fmt: skip
        self.put(State("C3", ticket), fulfilled=False)  # a new order: the old result is void
        return self.put(state, fulfilled=False)

    def archive_due(self, ticket: int, fields: dict[str, Any]) -> State:
        """C4 becomes due: the ticket arrived in Sent."""
        kind = TYPES["C4"]
        state = State("C4", ticket, fields=fields, deadline=self._later(kind.deadline_minutes or 0))
        return self.put(state, fulfilled=False)

    def archived(self, ticket: int, fields: dict[str, Any], error: str = "",
                 reason: str = "") -> State:  # fmt: skip
        """C4: the documents were frozen (or freezing failed, with ``error`` / ``reason``)."""
        kind = TYPES["C4"]
        was = self.store.current("C4", ticket)
        if error or reason:
            state = State("C4", ticket, fields=fields, error=error,
                          reason=reason or "freezing failed",
                          deadline=was.deadline if was else None)  # fmt: skip
            if not error:  # nothing broke, but there was nothing to freeze
                state.written = Check(RED, state.reason)
            return self.put(state, fulfilled=False)
        written = check_written(kind, fields)
        state = State("C4", ticket, fields=fields, written=written,
                      read=Check(GREEN) if written.status == GREEN else Check())  # fmt: skip
        state = self.put(state, fulfilled=written.status == GREEN)
        if state.status == GREEN:
            self.store.close_subject(ticket, state.at)
        return state

    def observe(self, statuses: dict[int, str], closing: Collection[str]) -> None:
        """What the board shows now: where each ticket stands, and which ones are gone."""
        now = self.now()
        for subject in self.store.subjects(APPLICATIONS):
            status = statuses.get(subject.ticket)
            if status is None:  # deleted or taken off the board
                if subject.closed is None:
                    self.store.close_subject(subject.ticket, now)
                continue
            self.store.set_status(subject.ticket, status, now)
            archive = self.store.current("C4", subject.ticket)
            done = archive is not None and archive.status == GREEN
            if status in closing and subject.closed is None:
                self.store.close_subject(subject.ticket, now)
            elif status not in closing and subject.closed is not None and not done:
                self.store.close_subject(subject.ticket, None)

    def sweep(self) -> list[State]:
        """Turn contracts red whose deadline passed. Returns the ones that turned."""
        turned: list[State] = []
        with self._lock:
            for state in self.store.due(self.now()):
                fresh = replace(state, written=replace(state.written), read=replace(state.read))
                turned.append(self.put(fresh, fulfilled=False))
        return turned

    # -- reading ------------------------------------------------------------------------------

    def current(self, contract: str, ticket: int) -> State:
        return self.store.current(contract, ticket) or State(contract, ticket)

    def running(self) -> list[Subject]:
        """Applications the pipeline counts: open ones, and closed ones for a week."""
        limit = now_iso(self.clock() - timedelta(days=KEEP_DAYS))
        return [
            s for s in self.store.subjects(APPLICATIONS) if s.closed is None or s.closed > limit
        ]

    def pipeline(self) -> dict[str, Any]:
        subjects = self.running()
        tickets = {s.ticket for s in subjects}
        latest: dict[tuple[str, int], State] = {
            (s.contract, s.ticket): s for s in self.store.latest(PIPELINE) if s.ticket in tickets
        }
        contracts: list[dict[str, Any]] = []
        for contract in PIPELINE:
            kind = TYPES[contract]
            found = [latest.get((contract, t)) for t in sorted(tickets)]
            counts = {name: 0 for name in STATUSES}
            for state in found:
                counts[state.status if state else GREY] += 1
            contracts.append({
                "id": contract,
                "label": kind.label,
                "sender": kind.sender,
                "receiver": kind.receiver,
                "deadlineMinutes": kind.deadline_minutes,
                "status": _worst(counts),
                "counts": {k: v for k, v in counts.items() if v},
            })  # fmt: skip
        live = [r for r in self.store.runs(CIRCLE, limit=20) if r.ended is None]
        inside_red = any(
            s.status == RED for r in self.store.runs(CIRCLE, limit=50) if r.ticket in tickets
            and r.number == self._newest_run(r.ticket) for s in self.store.of_run(r.number)
        )  # fmt: skip
        nodes = [
            {"id": "postings", "label": "Job postings", "kind": "source", "status": GREY},
            {"id": "start", "label": "Start an application", "kind": "process", "status": GREY},
            {"id": CIRCLE, "label": "Application circle", "kind": "circle",
             "status": RED if inside_red else RUNNING if live else GREY,
             "enabled": self.circle_enabled},
            {"id": "archive", "label": "Send / archive", "kind": "process", "status": GREY},
            {"id": "examples", "label": "Examples", "kind": "dataset", "status": GREY},
        ]  # fmt: skip
        return {
            "process": APPLICATIONS,
            "checkedAt": self.now(),
            "circleEnabled": self.circle_enabled,
            "applications": len(subjects),
            "nodes": nodes,
            # the chain as it is drawn: from, to, and the contracts handed over between them
            "links": [
                {"from": "postings", "to": "start", "contracts": []},
                {"from": "start", "to": CIRCLE, "contracts": ["C1", "C2"]},
                {"from": CIRCLE, "to": "archive", "contracts": ["C3"]},
                {"from": "archive", "to": "examples", "contracts": ["C4"]},
            ],
            "contracts": contracts,
            "repairs": REPAIRS,
        }

    def _newest_run(self, ticket: int) -> int | None:
        runs = self.store.runs(CIRCLE, ticket, limit=1)
        return runs[0].number if runs else None

    def listing(self, contract: str) -> list[dict[str, Any]]:
        """Every running application with its state of ``contract``, red ones first."""
        if contract not in PIPELINE:
            raise RoomError(f"no contract {contract!r}", 404)
        rows: list[dict[str, Any]] = []
        for subject in self.running():
            state = self.current(contract, subject.ticket)
            rows.append(_subject_json(subject) | {
                "status": state.status,
                "reason": state.reason,
                "note": state.note,
                "deadline": state.deadline,
                "run": self._newest_run(subject.ticket),
            })  # fmt: skip
        order = {RED: 0, RUNNING: 1, GREEN: 2, GREY: 3}
        return sorted(rows, key=lambda r: (order.get(r["status"], 9), -int(r["ticket"])))

    def contract(self, contract: str, ticket: int, run: int | None = None,
                 step: int | None = None) -> dict[str, Any]:  # fmt: skip
        """One contract with its fields, its two checks and what happened to it."""
        kind = TYPES.get(contract)
        subject = self.store.subject(ticket)
        if kind is None or subject is None:
            raise RoomError("no such contract", 404)
        state = self.store.current(contract, ticket, run, step) or State(contract, ticket)
        history = [
            {"at": s.at, "status": s.status, "reason": s.reason, "note": s.note,
             "run": s.run, "step": s.step}
            for s in self.store.history(contract, ticket, run)
        ]  # fmt: skip
        return {
            "subject": _subject_json(subject),
            "type": _type_json(kind),
            "state": state_json(state, kind),
            "history": _transitions(history),
            "repairs": [_repair_json(r) for r in self.store.repairs(ticket=ticket)][-5:],
        }

    # -- repairs ------------------------------------------------------------------------------

    def repair(self, action: str, ticket: int, *, run: int | None = None, agent: str = "",
               requested_by: str = "owner") -> dict[str, Any]:  # fmt: skip
        """Start a repair at one of the fixed entry points. Runs at once when this process
        can do it; otherwise it waits for the worker (:meth:`run_repairs`)."""
        if action not in REPAIRS:
            raise RoomError(f"no repair {action!r}; known: {', '.join(REPAIRS)}", 404)
        if self.store.subject(ticket) is None:
            raise RoomError("no such application", 404)
        number = self.store.add_repair(action, ticket, self.now(), run=run, agent=agent,
                                       requested_by=requested_by)  # fmt: skip
        self.store.add_event(ticket, "repair_requested", self.now(), run=run, agent=agent,
                             detail={"action": action, "by": requested_by})  # fmt: skip
        self.run_repairs()
        return next(_repair_json(r) for r in self.store.repairs(ticket=ticket) if r.id == number)

    def run_repairs(self) -> list[str]:
        """Run the pending repairs this process has an action for."""
        done: list[str] = []
        with self._lock:
            for repair in self.store.repairs(state="pending"):
                action = self.actions.get(repair.action)
                if action is None:
                    continue
                try:
                    result, ok = action(repair), True
                except Exception as exc:  # the repair failed: say so, keep the room alive
                    result, ok = f"{type(exc).__name__}: {exc}", False
                self.store.finish_repair(repair.id, self.now(), ok, result)
                self.store.add_event(
                    repair.ticket, "repair_done" if ok else "repair_failed", self.now(),
                    run=repair.run, agent=repair.agent,
                    detail={"action": repair.action, "result": result[:300]},
                )  # fmt: skip
                done.append(f"#{repair.ticket} {repair.action}: {result}")
        return done

    def reds(self) -> list[dict[str, Any]]:
        """Every red contract of a running application: what the room manager reports."""
        tickets = {s.ticket: s for s in self.running()}
        out: list[dict[str, Any]] = []
        for state in self.store.latest(PIPELINE):
            subject = tickets.get(state.ticket)
            if subject is not None and state.status == RED:
                out.append({"subject": _subject_json(subject),
                            "state": state_json(state, TYPES[state.contract])})  # fmt: skip
        return out

    def run_json(self, run: Run) -> dict[str, Any]:
        subject = self.store.subject(run.ticket)
        return {
            "number": run.number,
            "ticket": run.ticket,
            "company": subject.company if subject else "",
            "position": subject.position if subject else "",
            "started": run.started,
            "ended": run.ended,
            "outcome": run.outcome,
            "stopReason": run.stop_reason,
            "costEur": round(run.cost_eur, 2),
        }


def _worst(counts: dict[str, int]) -> str:
    """The colour of a contract in the chain: red beats running beats green beats grey."""
    for status in (RED, RUNNING, GREEN):
        if counts.get(status):
            return status
    return GREY


def _transitions(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The history without repeats: one line each time status or reason changed."""
    out: list[dict[str, Any]] = []
    for line in history:
        last = out[-1] if out else None
        if last is None or (last["status"], last["reason"], last["note"]) != (
            line["status"], line["reason"], line["note"]
        ):  # fmt: skip
            out.append(line)
    return out


def _subject_json(subject: Subject) -> dict[str, Any]:
    return {
        "ticket": subject.ticket,
        "company": subject.company,
        "position": subject.position,
        "url": subject.url,
        "folder": subject.folder,
        "boardStatus": subject.status,
        "closed": subject.closed,
    }


def _type_json(kind: ContractType) -> dict[str, Any]:
    return {
        "id": kind.id,
        "label": kind.label,
        "sender": kind.sender,
        "receiver": kind.receiver,
        "deadlineMinutes": kind.deadline_minutes,
        "fields": [
            {"key": f.key, "label": f.label, "required": f.required, "reference": f.reference}
            for f in kind.fields
        ],
    }


def state_json(state: State, kind: ContractType) -> dict[str, Any]:
    missing = [
        f.key for f in kind.fields
        if f.required and state.written.status == RED and f.label in state.written.reason
    ]  # fmt: skip
    return {
        "contract": state.contract,
        "ticket": state.ticket,
        "status": state.status,
        "reason": state.reason,
        "fault": state.fault,
        "repair": state.repair,
        "repairLabel": REPAIRS.get(state.repair, ""),
        "written": {"status": state.written.status, "reason": state.written.reason},
        "read": {"status": state.read.status, "reason": state.read.reason},
        "fields": state.fields,
        "missing": missing,
        "deadline": state.deadline,
        "note": state.note,
        "error": state.error,
        "run": state.run,
        "step": state.step,
        "at": state.at,
    }


def _repair_json(repair: Repair) -> dict[str, Any]:
    return {
        "id": repair.id,
        "at": repair.at,
        "action": repair.action,
        "label": REPAIRS.get(repair.action, repair.action),
        "run": repair.run,
        "agent": repair.agent,
        "by": repair.requested_by,
        "state": repair.state,
        "result": repair.result,
        "done": repair.done,
    }
