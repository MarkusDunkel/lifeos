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
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from urllib.parse import urlencode

from lifeos.modules.room.checks import evaluate, failed, faulty_repair
from lifeos.modules.room.contracts import (
    AGENTS,
    C3,
    CENTER,
    EARLIER_AGENTS,
    EDITOR,
    GREEN,
    GREY,
    MANAGER,
    MISSING,
    QUALITY,
    R43_AGENTS,
    R43_CENTER,
    READER,
    RED,
    REPAIRS,
    RUNNING,
    STATUSES,
    Check,
    ContractType,
    State,
    check_written,
    settle,
)
from lifeos.modules.room.definitions import BlockDef, ContractDef, Definitions
from lifeos.modules.room.store import Event, Repair, RoomStore, Run, Subject, now_iso

APPLICATIONS = "applications"  # the process of the pilot
JOBS = "jobs"  # the job search: its contracts are about days, not applications
CHAINS = ((JOBS, "Job search"), (APPLICATIONS, "Applications"))  # the rows of the page
DAY = "day"  # a contract whose subject is one day of its process
DAYS_LISTED = 14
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
                 clock: Clock | None = None,
                 definitions: Definitions | None = None) -> None:  # fmt: skip
        self.store = store
        # what the contracts ask for: the files of the vault, or the starter version
        self.definitions = definitions or Definitions()
        self.circle_enabled = circle_enabled
        self.clock: Clock = clock or (lambda: datetime.now(UTC))
        self.actions: dict[str, RepairAction] = {}  # repairs this process can run itself
        # what waits for the owner at an actionable that is not about applications
        self.waiting: dict[str, Callable[[], int]] = {}
        self._lock = threading.Lock()

    def now(self) -> str:
        return now_iso(self.clock())

    def _later(self, minutes: int) -> str:
        return now_iso(self.clock() + timedelta(minutes=minutes))

    # -- definitions --------------------------------------------------------------------------

    def kind(self, contract: str) -> ContractDef:
        """The definition of a contract as it applies now."""
        found = self.definitions.contract(contract)
        if found is None:
            raise RoomError(f"no contract {contract!r}", 404)
        return found

    def pipeline_ids(self) -> tuple[str, ...]:
        """The contracts of the chain about applications (one state per application), in
        the chain's order."""
        return tuple(c.id for c in self.definitions.between("") if c.subject != DAY)

    def day_ids(self) -> tuple[str, ...]:
        """The contracts of the chain about days (one state per day of their process)."""
        return tuple(c.id for c in self.definitions.between("") if c.subject == DAY)

    def inner_ids(self) -> set[str]:
        """The contracts inside the circle (one state per run and step), of every circle
        there has been."""
        return {*AGENTS, *CENTER, *EARLIER_AGENTS, *R43_AGENTS, *R43_CENTER}

    # -- writing ------------------------------------------------------------------------------

    def put(self, state: State, *, fulfilled: bool, kind: ContractType | None = None) -> State:
        """Settle ``state`` and store it as the next version of its contract, together with
        its criteria as they stand and the definition that applied."""
        kind = kind or self.kind(state.contract)
        was = self.store.current(state.contract, state.ticket)
        now = self.now()
        settle(state, kind, fulfilled=fulfilled, now=now)
        state.criteria = evaluate(state, kind)
        state.repair = faulty_repair(state, kind)
        if isinstance(kind, ContractDef):
            state.definition = kind.doc.json()
        state = self.store.write(state, now)
        if state.status == RED and (was is None or was.status != RED):
            self.store.add_event(
                state.ticket, "contract_red", state.at, run=state.run, step=state.step,
                detail={"contract": state.contract, "reason": state.reason, "fault": state.fault},
            )  # fmt: skip
        return state

    def subject(self, subject: Subject) -> None:
        self.store.upsert_subject(replace(subject, created=subject.created or self.now()))

    def put_day(self, contract: str, day: date | str, *, fields: dict[str, Any],
                facts: dict[str, Any], note: str = "",
                error: str = "") -> State | None:  # fmt: skip
        """A contract about one day: green when the code of the process found nothing wrong
        (``facts``: what failed, by the id of its criterion), red otherwise. A new version is
        stored only when something changed. None when the contract is not defined."""
        kind = self.definitions.contract(contract)
        if kind is None or kind.subject != DAY:
            return None
        key = day_key(day)
        failed = {k: v for k, v in facts.items() if v}
        reason = "; ".join(_said(v) for v in failed.values())
        written = Check(RED, reason) if failed else Check(GREEN)
        read = Check() if failed or error else Check(GREEN)
        was = self.store.current(contract, key)
        if was is not None and (
            was.written.status, was.written.reason, was.note, was.facts, was.fields, was.error
        ) == (written.status, written.reason, note, failed, fields, error):  # fmt: skip
            return was
        state = State(contract, key, written=written, read=read, fields=fields, note=note,
                      error=error, facts=failed)  # fmt: skip
        return self.put(state, fulfilled=not failed and not error)

    def started(self, ticket: int, fields: dict[str, Any]) -> State:
        """C1: an application was started. Green when folder and snapshot are there."""
        kind = self.kind("C1")
        written = check_written(kind, fields)
        # the receiver's side of C1 is the same resolution check: nothing reads it later
        read = Check(GREEN) if written.status == GREEN else Check()
        state = State("C1", ticket, written=written, read=read, fields=fields)
        return self.put(state, fulfilled=written.status == GREEN)

    def ordered(self, ticket: int, fields: dict[str, Any]) -> State:
        """C2: the ticket arrived in Active, the owner's comments are the order."""
        kind = self.kind("C2")
        if not self.circle_enabled:
            for contract in ("C2", "C3"):
                self.put(State(contract, ticket, fields=fields if contract == "C2" else {},
                               note=CIRCLE_OFF), fulfilled=False)  # fmt: skip
            return self.current("C2", ticket)
        if self._order_taken(ticket):  # the circle was faster than the board check
            return self.current("C2", ticket)
        state = State("C2", ticket, written=check_written(kind, fields), fields=fields,
                      deadline=self._later(kind.deadline_minutes or 0))  # fmt: skip
        self.put(State("C3", ticket), fulfilled=False)  # a new order: the old result is void
        return self.put(state, fulfilled=False)

    def _order_taken(self, ticket: int) -> bool:
        """The circle already works on this order: a run is live, or one took the order
        within the deadline of C2 (the agents and the board are checked independently)."""
        runs = self.store.runs(CIRCLE, ticket, limit=1)
        if runs and runs[0].ended is None:
            return True
        order = self.store.current("C2", ticket)
        recent = now_iso(self.clock() - timedelta(minutes=self.kind("C2").deadline_minutes or 0))
        return order is not None and order.status == GREEN and order.at > recent

    def circle_started(self, ticket: int, run: int, resumed: bool = False) -> None:
        """The circle took the order: C2 is read, and its result (C3) is due."""
        order = self.store.current("C2", ticket)
        fields = order.fields if order else {"ticket": {"number": ticket, "status": "Active"}}
        note = f"taken by run {run}" + (" (resumed)" if resumed else "")
        self.put(State("C2", ticket, written=Check(GREEN), read=Check(GREEN, note),
                       fields=fields), fulfilled=True)  # fmt: skip
        result = self.store.current("C3", ticket)
        if resumed and result is not None and result.deadline:
            return  # the first deadline still counts
        kind = self.kind("C3")
        self.put(State("C3", ticket, deadline=self._later(kind.deadline_minutes or 0),
                       note=f"run {run} is working"), fulfilled=False)  # fmt: skip

    def result(self, ticket: int, run: int, fields: dict[str, Any], note: str = "") -> State:
        """C3: the circle hands over the PDFs of ``run``."""
        kind = self.kind("C3")
        written = check_written(kind, fields)
        state = State("C3", ticket, written=written, fields=fields | {"run": run}, note=note)
        return self.put(state, fulfilled=written.status == GREEN)

    def archive_due(self, ticket: int, fields: dict[str, Any]) -> State:
        """C4 becomes due: the ticket arrived in Sent."""
        kind = self.kind("C4")
        state = State("C4", ticket, fields=fields, deadline=self._later(kind.deadline_minutes or 0))
        return self.put(state, fulfilled=False)

    def archived(self, ticket: int, fields: dict[str, Any], error: str = "",
                 reason: str = "") -> State:  # fmt: skip
        """C4: the documents were frozen (or freezing failed, with ``error`` / ``reason``)."""
        kind = self.kind("C4")
        was = self.store.current("C4", ticket)
        if error or reason:
            state = State("C4", ticket, fields=fields, error=error,
                          reason=reason or "freezing failed",
                          deadline=was.deadline if was else None)  # fmt: skip
            if not error:  # nothing broke, but there was nothing to freeze
                state.written = Check(RED, state.reason)
                state.facts = {"package": state.reason}
            return self.put(state, fulfilled=False)
        written = check_written(kind, fields)
        state = State("C4", ticket, fields=fields, written=written,
                      read=Check(GREEN) if written.status == GREEN else Check())  # fmt: skip
        state = self.put(state, fulfilled=written.status == GREEN)
        if state.status == GREEN and self.definitions.contract("C5") is None:
            self.store.close_subject(ticket, state.at)  # nothing follows the archive
        return state

    def learn_due(self, ticket: int, fields: dict[str, Any], contract: str = "C5") -> State:
        """A learning contract becomes due: C5 when the documents are frozen (the learning
        agent takes them next), J8 when an application was started to a posting of the pool
        (the job learning takes it)."""
        kind = self.kind(contract)
        state = State(contract, ticket, fields=fields,
                      deadline=self._later(kind.deadline_minutes or 0))  # fmt: skip
        return self.put(state, fulfilled=False)

    def learning_due(self, contract: str = "C5") -> list[State]:
        """The applications whose learning (``contract``) waits for its agent, oldest first."""
        found = [self.store.current(contract, s.ticket) for s in self.store.subjects(APPLICATIONS)]
        waiting = [s for s in found if s is not None and s.status == RUNNING]
        return sorted(waiting, key=lambda s: s.at)

    def learned(self, ticket: int, fields: dict[str, Any], error: str = "",
                reason: str = "", contract: str = "C5", note: str = "") -> State:  # fmt: skip
        """A learning contract: its agent is done (or it failed, with ``error`` / ``reason``).
        A green C5 ends the application: it leaves the pipeline. J8 ends nothing: the
        application goes on."""
        kind = self.kind(contract)
        was = self.store.current(contract, ticket)
        if error or reason:
            state = State(contract, ticket, fields=fields, error=error,
                          reason=reason or "learning failed",
                          deadline=was.deadline if was else None)  # fmt: skip
            if not error:
                state.written = Check(RED, state.reason)
                state.facts = {"learned": state.reason}
            return self.put(state, fulfilled=False)
        written = check_written(kind, fields)
        state = State(contract, ticket, fields=fields, written=written, note=note,
                      read=Check(GREEN) if written.status == GREEN else Check())  # fmt: skip
        state = self.put(state, fulfilled=written.status == GREEN)
        if state.status == GREEN and contract == "C5":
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
            learning = self.store.current("C5", subject.ticket)
            # frozen and (where the learning was asked for) learned from: it is done
            done = (archive is not None and archive.status == GREEN
                    and (learning is None or learning.status == GREEN))  # fmt: skip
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
        """The chains as the definitions draw them: per process its blocks in order, one
        contract between two blocks, and per contract how it stands: for a contract about
        applications how many stand in which colour, for one about days the colour of the
        newest day."""
        subjects = self.running()
        tickets = {s.ticket for s in subjects}
        ids = self.pipeline_ids()
        latest: dict[tuple[str, int], State] = {
            (s.contract, s.ticket): s for s in self.store.latest(ids) if s.ticket in tickets
        } if ids else {}  # fmt: skip
        contracts: list[dict[str, Any]] = []
        for contract in ids:
            kind = self.kind(contract)
            counts = {name: 0 for name in STATUSES}
            for ticket in tickets:
                state = latest.get((contract, ticket))
                counts[state.status if state else GREY] += 1
            contracts.append(_chip(kind) | {
                "status": _worst(counts),
                "counts": {k: v for k, v in counts.items() if v},
            })  # fmt: skip
        for contract in self.day_ids():
            state = self.newest_day(contract)
            contracts.append(_chip(self.kind(contract)) | {
                "status": state.status if state else GREY,
                "counts": {},
                "day": day_text(state.ticket) if state else None,
                "note": state.note if state else "",
            })  # fmt: skip
        live = [r for r in self.store.runs(CIRCLE, limit=20) if r.ended is None]
        inside_red = any(
            s.status == RED for r in self.store.runs(CIRCLE, limit=50) if r.ticket in tickets
            and r.number == self._newest_run(r.ticket) for s in self.store.of_run(r.number)
        )  # fmt: skip

        def colour(ticket: int, contract: str | None) -> str:
            state = latest.get((contract, ticket)) if contract else None
            return state.status if state else GREY

        between = self.definitions.between("")

        def node(block: BlockDef, elsewhere: bool = False) -> dict[str, Any]:
            out: dict[str, Any] = {"id": block.id, "label": block.label, "kind": block.kind,
                                   "status": GREY,
                                   "inside": bool(self.definitions.inside(block.id))}  # fmt: skip
            if elsewhere:  # the block belongs to the next row; the chain hands over to it
                out["elsewhere"] = True
            if block.id == CIRCLE:
                out |= {"status": RED if inside_red else RUNNING if live else GREY,
                        "enabled": self.circle_enabled}  # fmt: skip
            if block.kind == "actionable":
                if block.id in self.waiting:
                    try:
                        out["waiting"] = self.waiting[block.id]()
                    except Exception:  # the page must load even if a count fails
                        out["waiting"] = None
                else:
                    # what waits for the owner: it arrived (green) and he has not acted yet
                    arrived = next((c.id for c in between if c.receiver == block.id), None)
                    left = next((c.id for c in between if c.sender == block.id), None)
                    out["waiting"] = sum(
                        1 for s in subjects if s.closed is None
                        and colour(s.ticket, arrived) == GREEN and colour(s.ticket, left) == GREY
                    )  # fmt: skip
            return out

        rows: list[dict[str, Any]] = []
        for process, label in CHAINS:
            blocks = self.definitions.chain(process)
            if not blocks:
                continue
            ids_here = {b.id for b in blocks}
            shown: list[BlockDef] = []
            away: set[str] = set()  # blocks of another row this one passes through
            for here, after in zip(blocks, [*blocks[1:], None], strict=True):
                shown.append(here)
                if after is not None and any(c.sender == here.id and c.receiver == after.id
                                             for c in between):  # fmt: skip
                    continue
                # the chain leaves the row: through a block of another row back to the next
                # block of this one, or (at the end) to the block it goes to
                out = [c.receiver for c in between
                       if c.sender == here.id and c.receiver not in ids_here]  # fmt: skip
                back = next((r for r in out if after is not None and any(
                    c.sender == r and c.receiver == after.id for c in between)), None)  # fmt: skip
                hop = back or (out[0] if after is None and out else None)
                target = self.definitions.block(hop) if hop else None
                if target is not None:
                    shown.append(target)
                    away.add(target.id)
            nodes = [node(b, elsewhere=b.id in away) for b in shown]
            links = [
                {"from": a.id, "to": b.id,
                 "contracts": [c.id for c in between if c.sender == a.id and c.receiver == b.id]}
                for a, b in zip(shown, shown[1:], strict=False)
            ]  # fmt: skip
            rows.append({"process": process, "label": label, "nodes": nodes, "links": links})
        empty: dict[str, Any] = {"nodes": [], "links": []}
        main = next((r for r in rows if r["process"] == APPLICATIONS), empty)
        return {
            "process": APPLICATIONS,
            "checkedAt": self.now(),
            "circleEnabled": self.circle_enabled,
            "applications": len(subjects),
            # the applications' chain, as before the rows
            "nodes": main["nodes"],
            "links": main["links"],
            "rows": rows,
            "contracts": contracts,
            "repairs": {r: self.definitions.repair_label(r) for r in REPAIRS},
        }

    def newest_day(self, contract: str) -> State | None:
        """The newest day of a contract about days; a day older than yesterday counts as not
        checked (grey), so a process that stopped is not shown green forever."""
        found = next(iter(self.store.days(contract, 1)), None)
        if found is None:
            return None
        if found.ticket < day_key(self.clock().date() - timedelta(days=1)):
            return replace(found, status=GREY, reason="",
                           note=f"not checked since {day_text(found.ticket)}")  # fmt: skip
        return found

    def _newest_run(self, ticket: int) -> int | None:
        runs = self.store.runs(CIRCLE, ticket, limit=1)
        return runs[0].number if runs else None

    def listing(self, contract: str) -> list[dict[str, Any]]:
        """Every running application with its state of ``contract``, red ones first; for a
        contract about days the newest days, newest first."""
        if contract in self.day_ids():
            return [_day_json(s.ticket) | {
                "status": s.status, "reason": s.reason, "note": s.note,
                "deadline": s.deadline, "run": None,
            } for s in self.store.days(contract, DAYS_LISTED)]  # fmt: skip
        if contract not in self.pipeline_ids():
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

    def _as_of(self, contract: str, ticket: int, run: int | None, step: int | None) -> State:
        """A contract of the chain as it stood when ``step`` of ``run`` was over (now, when
        no step is given)."""
        seq = self.store.last_seq(run, step) if run is not None and step is not None else None
        found = (self.store.current(contract, ticket) if seq is None
                 else self.store.current_until(contract, ticket, seq))  # fmt: skip
        return found or State(contract, ticket)

    def contract(self, contract: str, ticket: int, run: int | None = None,
                 step: int | None = None) -> dict[str, Any]:  # fmt: skip
        """One contract with its definition, its criteria and what happened to it. A contract
        of the chain asked for with a run and a step is shown as it stood at that step."""
        kind = self.definitions.contract(contract)
        if kind is not None and kind.subject == DAY:
            state = self.store.current(contract, ticket)
            if state is None:
                raise RoomError("no such contract", 404)
            history = [{"at": s.at, "status": s.status, "reason": s.reason, "note": s.note,
                        "run": None, "step": None}
                       for s in self.store.history(contract, ticket)]  # fmt: skip
            return {"subject": _day_json(ticket), "type": self.definitions.contract_json(kind),
                    "state": self.state_json(state, kind), "history": _transitions(history),
                    "repairs": []}  # fmt: skip
        subject = self.store.subject(ticket)
        if kind is None or subject is None:
            raise RoomError("no such contract", 404)
        if contract in self.pipeline_ids():
            state = self._as_of(contract, ticket, run, step)
            run = None
        else:
            state = self.store.current(contract, ticket, run, step) or State(contract, ticket)
        history = [
            {"at": s.at, "status": s.status, "reason": s.reason, "note": s.note,
             "run": s.run, "step": s.step}
            for s in self.store.history(contract, ticket, run)
        ]  # fmt: skip
        return {
            "subject": _subject_json(subject),
            "type": self.definitions.contract_json(kind),
            "state": self.state_json(state, kind),
            "history": _transitions(history),
            "repairs": [self._repair_json(r) for r in self.store.repairs(ticket=ticket)][-5:],
        }

    def state_json(self, state: State, kind: ContractType | None = None) -> dict[str, Any]:
        """A stored version for the page and for agents. Its criteria are the ones stored
        with it; a version from before criteria were stored gets them worked out now."""
        kind = kind or self.kind(state.contract)
        stored = state.criteria is not None
        criteria = state.criteria if state.criteria is not None else evaluate(state, kind)
        return {
            "contract": state.contract,
            "ticket": state.ticket,
            "status": state.status,
            "reason": state.reason,
            "fault": state.fault,
            "repair": state.repair,
            "repairLabel": self.definitions.repair_label(state.repair) if state.repair else "",
            "written": {"status": state.written.status, "reason": state.written.reason},
            "read": {"status": state.read.status, "reason": state.read.reason},
            "fields": state.fields,
            "missing": [str(c["id"]).removeprefix("field-") for c in failed(criteria)
                        if c.get("check") == "field"],
            "criteria": criteria,
            "criteriaStored": stored,
            "definition": state.definition or None,
            "deadline": state.deadline,
            "note": state.note,
            "error": state.error,
            "run": state.run,
            "step": state.step,
            "at": state.at,
        }  # fmt: skip

    def _repair_json(self, repair: Repair) -> dict[str, Any]:
        return {
            "id": repair.id,
            "at": repair.at,
            "action": repair.action,
            "label": self.definitions.repair_label(repair.action),
            "run": repair.run,
            "agent": repair.agent,
            "by": repair.requested_by,
            "state": repair.state,
            "result": repair.result,
            "done": repair.done,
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
        return next(self._repair_json(r) for r in self.store.repairs(ticket=ticket)
                    if r.id == number)  # fmt: skip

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

    # -- what is red ----------------------------------------------------------------------------

    def red_states(self) -> list[State]:
        """Every red contract of a running application: the contracts of the chain, and the
        contracts of an application's last run of the circle once that run has stopped (a
        red contract in a live run is the circle's own business)."""
        store = self.store
        tickets = {s.ticket for s in self.running()}
        inner = self.inner_ids()
        circle: list[State] = []
        for ticket in sorted(tickets):
            last = next(iter(store.runs(CIRCLE, ticket, limit=1)), None)
            if last is None or last.outcome == "running":
                continue
            red = [s for s in store.of_run(last.number)
                   if s.contract in inner and s.status == RED]  # fmt: skip
            if any(s.contract == MANAGER for s in red):
                # the reviewer stopped the circle: its contract names what stays open, so
                # the agents' quality faults are not reported a second time
                red = [s for s in red if s.contract == MANAGER or s.fault != QUALITY]
            circle += red
        broken = {s.ticket for s in circle}
        ids = self.pipeline_ids()
        chain = [
            s for s in (store.latest(ids) if ids else [])
            if s.ticket in tickets and s.status == RED
            # one fault, one report: a result that is missing because the run broke
            and not (s.contract == C3 and s.fault == MISSING and s.ticket in broken)
        ]  # fmt: skip
        days = [d for d in (self.newest_day(c) for c in self.day_ids())
                if d is not None and d.status == RED]  # fmt: skip
        return days + chain + circle

    def since(self, state: State) -> str:
        """When the contract turned red this time."""
        since = state.at
        for old in reversed(self.store.history(state.contract, state.ticket, state.run)):
            if old.status != RED:
                break
            since = old.at
        return since

    def link(self, state: State, base: str = "") -> str:
        """The deep link to a contract: in the chain, or in its run of the circle."""
        if state.contract in self.day_ids():
            query = {"process": JOBS, "contract": state.contract, "ticket": state.ticket}
        elif state.contract in self.pipeline_ids():
            query = {"process": APPLICATIONS, "contract": state.contract, "ticket": state.ticket}
        else:
            query = {"process": CIRCLE, "run": state.run, "contract": state.contract}
        return f"{base.rstrip('/')}/control-room?{urlencode(query)}"

    def red_json(self, state: State, base: str = "") -> dict[str, Any]:
        """One red contract with everything needed to act on it: which criterion failed,
        what to do, and the repair that picks the work up. The page, the room manager's
        ticket and any agent get exactly this."""
        kind = self.kind(state.contract)
        if kind.subject == DAY:
            subject = _day_json(state.ticket)
        else:
            subject = _subject_json(self.store.subject(state.ticket) or Subject(state.ticket, ""))
        shown = self.state_json(state, kind)
        body: dict[str, Any] = {"action": state.repair, "ticket": state.ticket}
        if state.run is not None and state.contract not in self.pipeline_ids():
            body |= {"run": state.run, "agent": state.contract}
        return {
            "subject": subject,
            "contract": {"id": kind.id, "code": kind.code or kind.id, "label": kind.label,
                         "sender": self.definitions.label(kind.sender),
                         "receiver": self.definitions.label(kind.receiver)},
            "state": shown,
            "since": self.since(state),
            "failed": failed(shown["criteria"]),
            "repair": {"action": state.repair, "label": shown["repairLabel"],
                       "request": {"method": "POST", "path": "/api/room/repair", "body": body}}
            if state.repair else None,
            "definition": kind.doc.json(),
            "link": self.link(state, base),
        }  # fmt: skip

    def reds(self, base: str = "") -> list[dict[str, Any]]:
        """Everything that is red, as :meth:`red_json`."""
        return [self.red_json(s, base) for s in self.red_states()]

    # -- runs of the circle ------------------------------------------------------------------------

    def runs(self, ticket: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """The runs of the circle, newest first; of one application when ``ticket`` is given."""
        return [self.run_json(r) for r in self.store.runs(CIRCLE, ticket, limit)]

    def run_view(self, number: int, step: int | None = None) -> dict[str, Any]:
        """One run as it was after ``step`` (now, when None): its timeline, the contracts
        inside the circle, what the manager decided and what it cost."""
        run = self.store.run(number)
        if run is None or run.process != CIRCLE:
            raise RoomError(f"no run {number}", 404)
        events = self.store.events(number)
        steps = _steps(events)
        last = steps[-1]["step"] if steps else 0
        at = last if step is None else max(0, min(step, last))
        seen = [e for e in events if (e.step or 0) <= at]
        contracts = {
            s.contract: self.state_json(s) for s in self.store.of_run(number, at)
            if self.definitions.contract(s.contract) is not None
        }  # fmt: skip
        # the contracts of the chain that lead into the circle and out of it, as they stood
        edge = [c.id for c in self.definitions.between("") if CIRCLE in (c.sender, c.receiver)]
        for contract in edge:
            shown = self._as_of(contract, run.ticket, number, None if at >= last else at)
            contracts[contract] = self.state_json(shown)
        open_step = next((s for s in reversed(steps) if s["ended"] is None), None)
        live = run.ended is None
        state: dict[str, Any] = run.data.get("state") or {}
        ring, center = _ring(state, {s.contract for s in self.store.of_run(number)})
        verdicts: list[dict[str, Any]] = state.get("verdicts") or []
        return {
            "run": self.run_json(run),
            "subject": _subject_json(self.store.subject(run.ticket) or Subject(run.ticket, "")),
            "step": at,
            "lastStep": last,
            "live": live,
            "steps": steps,
            # the agents of this run clockwise, and who sits in the middle: runs of the
            # earlier circle had four agents and the manager alone
            "ring": ring,
            "center": center,
            "contracts": contracts,
            # the agent that is working right now (only while the run is live)
            "working": open_step if live and open_step is not None else None,
            "tokens": sum(int(e.detail.get("tokens") or 0) for e in seen if e.kind == "tokens"),
            "decisions": [
                {"step": e.step, "at": e.at, **e.detail}
                for e in seen
                if e.kind == "manager_decision"
            ],  # fmt: skip
            "events": [
                {
                    "seq": e.seq,
                    "at": e.at,
                    "step": e.step,
                    "agent": e.agent,
                    "kind": e.kind,
                    "detail": e.detail,
                }
                for e in seen
                if e.kind not in ("tokens", "call_started")
            ],  # fmt: skip
            "rounds": [
                {
                    "round": v.get("round"),
                    "step": v.get("step"),
                    "scores": v.get("scores") or {},
                    "interview": v.get("interview"),
                    "quality": v.get("quality"),
                    "defensible": v.get("defensible"),
                    "summary": v.get("summary") or "",
                    "start": v.get("start"),
                }
                for v in verdicts
                if int(v.get("step") or 0) <= at
            ],  # fmt: skip
            "repairs": [
                self._repair_json(r)
                for r in self.store.repairs(ticket=run.ticket)
                if r.run in (None, number)
            ][-5:],  # fmt: skip
        }

    def run_json(self, run: Run) -> dict[str, Any]:
        subject = self.store.subject(run.ticket)
        state: dict[str, Any] = run.data.get("state") or {}
        result: dict[str, Any] = state.get("result") or {}
        archive = self.store.current("C4", run.ticket)
        return {
            "rounds": result.get("rounds") or state.get("round"),
            "interview": result.get("interview"),
            "quality": result.get("quality"),
            "scores": result.get("scores") or {},
            # what came of it: the measure of whether the circle writes better applications
            "sent": archive is not None and archive.status == GREEN,
            "comments": len(state.get("assign") or {}),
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


def _ring(state: dict[str, Any], contracts: set[str]) -> tuple[list[str], list[str]]:
    """The circle a run was made with: stored with the run, or for a run from before that
    told by its contracts."""
    ring: list[str] = state.get("ring") or []
    center: list[str] = state.get("center") or []
    if ring:
        if center:
            return ring, center
        # runs of 2026-12-08 (r43) stored their ring but not their middle
        return ring, list(R43_CENTER if EDITOR in ring else CENTER)
    if contracts & (set(EARLIER_AGENTS) - set(R43_AGENTS)):
        return list(EARLIER_AGENTS), [MANAGER]
    if contracts & {EDITOR, READER}:
        return list(R43_AGENTS), list(R43_CENTER)
    return list(AGENTS), list(CENTER)


def day_key(day: date | str) -> int:
    """The ticket of a contract about days: the day as ``yyyymmdd``."""
    return int(str(day)[:10].replace("-", ""))


def day_text(key: int) -> str:
    text = str(key)
    return f"{text[:4]}-{text[4:6]}-{text[6:8]}"


def _said(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in cast("list[Any]", value))
    return str(value)


def _chip(kind: ContractDef) -> dict[str, Any]:
    """What the chain shows of a contract, before its colour."""
    return {"id": kind.id, "code": kind.code or kind.id, "label": kind.label,
            "sender": kind.sender, "receiver": kind.receiver,
            "deadlineMinutes": kind.deadline_minutes, "subject": kind.subject}  # fmt: skip


def _day_json(key: int) -> dict[str, Any]:
    """A day in the place of an application (the page shows both alike)."""
    return {"ticket": key, "company": "", "position": "", "url": "", "folder": "",
            "boardStatus": "", "closed": None, "day": day_text(key)}  # fmt: skip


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
        "day": None,
    }


def _steps(events: list[Event]) -> list[dict[str, Any]]:
    """The timeline of a run: one entry per step, in order, with who worked and how it ended."""
    steps: dict[int, dict[str, Any]] = {}
    for e in events:
        if e.step is None:
            continue
        if e.kind == "step_started":
            steps[e.step] = {
                "step": e.step, "agent": e.agent, "round": e.detail.get("round"),
                "rework": bool(e.detail.get("rework")), "started": e.at, "ended": None,
                "status": RUNNING, "problems": [], "retries": 0,
            }  # fmt: skip
        entry = steps.get(e.step)
        if entry is None:
            continue
        if e.kind == "retry":
            entry["retries"] += 1
        elif e.kind == "step_done":
            entry |= {"ended": e.at, "status": e.detail.get("status") or GREEN,
                      "problems": e.detail.get("problems") or []}  # fmt: skip
        elif e.kind == "manager_decision":
            entry |= {"ended": e.at, "status": GREEN, "decision": e.detail.get("decision") or ""}
        elif e.kind == "error":
            entry |= {"ended": e.at, "status": RED, "problems": [e.detail.get("error") or ""]}
    return [steps[n] for n in sorted(steps)]
