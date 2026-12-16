"""The room's tables in ``lifeos.db``: contract versions, runs, events, repairs.

Everything a run leaves behind is append-only. A contract is never updated: each change is
a new version (``room_contracts.seq``), so "the contract as it was after step 3" is a query,
and a red period stays visible after the contract turned green. Only ``room_subjects`` (which
applications exist and where their ticket stands) is a plain registry that is updated.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from lifeos.core.db import Database
from lifeos.modules.room.contracts import Check, State

MIGRATIONS = [
    """
    CREATE TABLE room_subjects (
        ticket INTEGER PRIMARY KEY,
        process TEXT NOT NULL,
        company TEXT NOT NULL DEFAULT '',
        position TEXT NOT NULL DEFAULT '',
        folder TEXT NOT NULL DEFAULT '',
        url TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT '',
        status_since TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL,
        closed TEXT
    );
    CREATE TABLE room_contracts (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        contract TEXT NOT NULL,
        ticket INTEGER NOT NULL,
        run INTEGER,
        step INTEGER,
        at TEXT NOT NULL,
        status TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        fault TEXT NOT NULL DEFAULT '',
        repair TEXT NOT NULL DEFAULT '',
        written TEXT NOT NULL DEFAULT 'grey',
        written_reason TEXT NOT NULL DEFAULT '',
        read TEXT NOT NULL DEFAULT 'grey',
        read_reason TEXT NOT NULL DEFAULT '',
        deadline TEXT,
        note TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        fields TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX room_contracts_subject ON room_contracts (ticket, contract, seq);
    CREATE INDEX room_contracts_run ON room_contracts (run, contract, seq);
    CREATE TABLE room_runs (
        number INTEGER PRIMARY KEY AUTOINCREMENT,
        process TEXT NOT NULL,
        ticket INTEGER NOT NULL,
        started TEXT NOT NULL,
        ended TEXT,
        outcome TEXT NOT NULL DEFAULT 'running',
        stop_reason TEXT NOT NULL DEFAULT '',
        cost_eur REAL NOT NULL DEFAULT 0,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX room_runs_ticket ON room_runs (ticket, number);
    CREATE TABLE room_events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        run INTEGER,
        ticket INTEGER NOT NULL,
        at TEXT NOT NULL,
        step INTEGER,
        agent TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX room_events_run ON room_events (run, seq);
    CREATE TABLE room_repairs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL,
        action TEXT NOT NULL,
        ticket INTEGER NOT NULL,
        run INTEGER,
        agent TEXT NOT NULL DEFAULT '',
        requested_by TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'pending',
        result TEXT NOT NULL DEFAULT '',
        done TEXT
    )
    """,
    # r45: why a version has its colour (the criteria as they stood), what the code found
    # (facts) and which definition applied. Only new columns with defaults: older code keeps
    # working on this database.
    """
    ALTER TABLE room_contracts ADD COLUMN criteria TEXT;
    ALTER TABLE room_contracts ADD COLUMN facts TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE room_contracts ADD COLUMN definition TEXT NOT NULL DEFAULT '{}'
    """,
]


def now_iso(now: datetime | None = None) -> str:
    """UTC, whole seconds, always the same form: times compare as strings."""
    return (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")


@dataclass
class Subject:
    """What a contract is about: one application and where its ticket stands."""

    ticket: int
    process: str
    company: str = ""
    position: str = ""
    folder: str = ""
    url: str = ""
    status: str = ""
    status_since: str = ""
    created: str = ""
    closed: str | None = None


@dataclass
class Run:
    number: int
    process: str
    ticket: int
    started: str
    ended: str | None = None
    outcome: str = "running"  # running | passed | red | interrupted
    stop_reason: str = ""
    cost_eur: float = 0.0
    data: dict[str, Any] = field(default_factory=dict[str, Any])


@dataclass
class Event:
    seq: int
    run: int | None
    ticket: int
    at: str
    step: int | None
    agent: str
    kind: str
    detail: dict[str, Any]


@dataclass
class Repair:
    id: int
    at: str
    action: str
    ticket: int
    run: int | None
    agent: str
    requested_by: str
    state: str  # pending | done | failed
    result: str
    done: str | None


class RoomStore:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.db.migrate("room", MIGRATIONS)

    def _conn(self) -> sqlite3.Connection:
        return self.db.connect()

    # -- subjects -----------------------------------------------------------------------------

    def upsert_subject(self, subject: Subject) -> None:
        self._conn().execute(
            "INSERT INTO room_subjects (ticket, process, company, position, folder, url, "
            "status, status_since, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ticket) DO UPDATE SET company = excluded.company, "
            "position = excluded.position, folder = excluded.folder, url = excluded.url",
            (subject.ticket, subject.process, subject.company, subject.position, subject.folder,
             subject.url, subject.status, subject.status_since, subject.created),
        )  # fmt: skip

    def set_status(self, ticket: int, status: str, at: str) -> None:
        self._conn().execute(
            "UPDATE room_subjects SET status = ?, status_since = ? WHERE ticket = ? "
            "AND status != ?",
            (status, at, ticket, status),
        )

    def close_subject(self, ticket: int, at: str | None) -> None:
        self._conn().execute("UPDATE room_subjects SET closed = ? WHERE ticket = ?", (at, ticket))

    def subject(self, ticket: int) -> Subject | None:
        row = self._conn().execute(
            "SELECT * FROM room_subjects WHERE ticket = ?", (ticket,)
        ).fetchone()  # fmt: skip
        return Subject(**dict(row)) if row else None

    def subjects(self, process: str) -> list[Subject]:
        rows = self._conn().execute(
            "SELECT * FROM room_subjects WHERE process = ? ORDER BY ticket", (process,)
        )
        return [Subject(**dict(r)) for r in rows]

    # -- contracts ----------------------------------------------------------------------------

    def write(self, state: State, at: str) -> State:
        """Store ``state`` as the next version of its contract."""
        cursor = self._conn().execute(
            "INSERT INTO room_contracts (contract, ticket, run, step, at, status, reason, fault, "
            "repair, written, written_reason, read, read_reason, deadline, note, error, fields, "
            "criteria, facts, definition) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (state.contract, state.ticket, state.run, state.step, at, state.status, state.reason,
             state.fault, state.repair, state.written.status, state.written.reason,
             state.read.status, state.read.reason, state.deadline, state.note, state.error,
             json.dumps(state.fields, ensure_ascii=False),
             None if state.criteria is None else json.dumps(state.criteria, ensure_ascii=False),
             json.dumps(state.facts, ensure_ascii=False),
             json.dumps(state.definition, ensure_ascii=False)),
        )  # fmt: skip
        state.at, state.seq = at, int(cursor.lastrowid or 0)
        return state

    def current(self, contract: str, ticket: int, run: int | None = None,
                step: int | None = None) -> State | None:  # fmt: skip
        """The newest version; of one run when ``run`` is given, as it was after ``step``
        of that run when ``step`` is given too."""
        sql = "SELECT * FROM room_contracts WHERE contract = ? AND ticket = ?"
        args: list[Any] = [contract, ticket]
        if run is not None:
            sql += " AND run = ?"
            args.append(run)
        if step is not None:
            sql += " AND step <= ?"
            args.append(step)
        row = self._conn().execute(sql + " ORDER BY seq DESC LIMIT 1", args).fetchone()
        return _state(row) if row else None

    def last_seq(self, run: int, step: int) -> int | None:
        """The last version any contract of ``run`` got up to ``step``: the point in the
        room's history at which that step was over."""
        row = (
            self._conn()
            .execute(
                "SELECT MAX(seq) AS seq FROM room_contracts WHERE run = ? AND step <= ?",
                (run, step),
            )
            .fetchone()
        )
        return int(row["seq"]) if row and row["seq"] is not None else None

    def current_until(self, contract: str, ticket: int, seq: int) -> State | None:
        """The version that was the newest when version ``seq`` was written."""
        row = (
            self._conn()
            .execute(
                "SELECT * FROM room_contracts WHERE contract = ? AND ticket = ? AND seq <= ? "
                "ORDER BY seq DESC LIMIT 1",
                (contract, ticket, seq),
            )
            .fetchone()
        )
        return _state(row) if row else None

    def history(self, contract: str, ticket: int, run: int | None = None) -> list[State]:
        sql = "SELECT * FROM room_contracts WHERE contract = ? AND ticket = ?"
        args: list[Any] = [contract, ticket]
        if run is not None:
            sql += " AND run = ?"
            args.append(run)
        return [_state(r) for r in self._conn().execute(sql + " ORDER BY seq", args)]

    def latest(self, contracts: tuple[str, ...]) -> list[State]:
        """The newest version of each of ``contracts`` for every ticket."""
        marks = ", ".join("?" for _ in contracts)
        rows = self._conn().execute(
            f"SELECT * FROM room_contracts WHERE seq IN (SELECT MAX(seq) FROM room_contracts "
            f"WHERE contract IN ({marks}) GROUP BY contract, ticket) ORDER BY ticket, contract",
            contracts,
        )
        return [_state(r) for r in rows]

    def days(self, contract: str, limit: int = 1) -> list[State]:
        """The newest version of a contract about days, for its newest ``limit`` days (the
        ticket of such a contract is the day as ``yyyymmdd``)."""
        rows = self._conn().execute(
            "SELECT * FROM room_contracts WHERE seq IN (SELECT MAX(seq) FROM room_contracts "
            "WHERE contract = ? GROUP BY ticket) ORDER BY ticket DESC LIMIT ?",
            (contract, limit),
        )
        return [_state(r) for r in rows]

    def of_run(self, run: int, step: int | None = None) -> list[State]:
        """The newest version of every contract of ``run`` (as it was after ``step``)."""
        inner = "SELECT MAX(seq) FROM room_contracts WHERE run = ?"
        args: list[Any] = [run]
        if step is not None:
            inner += " AND step <= ?"
            args.append(step)
        rows = self._conn().execute(
            f"SELECT * FROM room_contracts WHERE seq IN ({inner} GROUP BY contract) "
            "ORDER BY contract",
            args,
        )
        return [_state(r) for r in rows]

    def due(self, now: str) -> list[State]:
        """Newest versions whose deadline has passed and that are not red yet."""
        rows = self._conn().execute(
            "SELECT * FROM room_contracts WHERE seq IN (SELECT MAX(seq) FROM room_contracts "
            "GROUP BY contract, ticket) AND deadline IS NOT NULL AND deadline <= ? "
            "AND status != 'red'",
            (now,),
        )
        return [_state(r) for r in rows]

    # -- runs and events ----------------------------------------------------------------------

    def start_run(self, process: str, ticket: int, at: str, data: dict[str, Any]) -> Run:
        cursor = self._conn().execute(
            "INSERT INTO room_runs (process, ticket, started, data) VALUES (?, ?, ?, ?)",
            (process, ticket, at, json.dumps(data, ensure_ascii=False)),
        )
        return Run(int(cursor.lastrowid or 0), process, ticket, at, data=data)

    def end_run(self, number: int, at: str, outcome: str, stop_reason: str,
                cost_eur: float) -> None:  # fmt: skip
        self._conn().execute(
            "UPDATE room_runs SET ended = ?, outcome = ?, stop_reason = ?, cost_eur = ? "
            "WHERE number = ?",
            (at, outcome, stop_reason, cost_eur, number),
        )

    def update_run(self, number: int, data: dict[str, Any], cost_eur: float) -> None:
        self._conn().execute(
            "UPDATE room_runs SET data = ?, cost_eur = ? WHERE number = ?",
            (json.dumps(data, ensure_ascii=False), cost_eur, number),
        )

    def reopen_run(self, number: int) -> None:
        self._conn().execute(
            "UPDATE room_runs SET ended = NULL, outcome = 'running', stop_reason = '' "
            "WHERE number = ?",
            (number,),
        )

    def run(self, number: int) -> Run | None:
        row = self._conn().execute(
            "SELECT * FROM room_runs WHERE number = ?", (number,)
        ).fetchone()  # fmt: skip
        return _run(row) if row else None

    def runs(self, process: str, ticket: int | None = None, limit: int = 200) -> list[Run]:
        sql = "SELECT * FROM room_runs WHERE process = ?"
        args: list[Any] = [process]
        if ticket is not None:
            sql += " AND ticket = ?"
            args.append(ticket)
        rows = self._conn().execute(sql + " ORDER BY number DESC LIMIT ?", [*args, limit])
        return [_run(r) for r in rows]

    def add_event(self, ticket: int, kind: str, at: str, *, run: int | None = None,
                  step: int | None = None, agent: str = "",
                  detail: dict[str, Any] | None = None) -> None:  # fmt: skip
        self._conn().execute(
            "INSERT INTO room_events (run, ticket, at, step, agent, kind, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (run, ticket, at, step, agent, kind, json.dumps(detail or {}, ensure_ascii=False)),
        )

    def events(self, run: int, after: int = 0) -> list[Event]:
        rows = self._conn().execute(
            "SELECT * FROM room_events WHERE run = ? AND seq > ? ORDER BY seq", (run, after)
        )
        return [
            Event(r["seq"], r["run"], r["ticket"], r["at"], r["step"], r["agent"], r["kind"],
                  json.loads(r["detail"]))
            for r in rows
        ]  # fmt: skip

    def events_of(self, ticket: int, kind: str) -> list[Event]:
        """Events of one kind about one application, whether they belong to a run or not."""
        rows = self._conn().execute(
            "SELECT * FROM room_events WHERE ticket = ? AND kind = ? ORDER BY seq", (ticket, kind)
        )
        return [
            Event(r["seq"], r["run"], r["ticket"], r["at"], r["step"], r["agent"], r["kind"],
                  json.loads(r["detail"]))
            for r in rows
        ]  # fmt: skip

    # -- repairs ------------------------------------------------------------------------------

    def add_repair(self, action: str, ticket: int, at: str, *, run: int | None = None,
                   agent: str = "", requested_by: str = "") -> int:  # fmt: skip
        cursor = self._conn().execute(
            "INSERT INTO room_repairs (at, action, ticket, run, agent, requested_by) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (at, action, ticket, run, agent, requested_by),
        )
        return int(cursor.lastrowid or 0)

    def finish_repair(self, repair: int, at: str, ok: bool, result: str) -> None:
        self._conn().execute(
            "UPDATE room_repairs SET state = ?, result = ?, done = ? WHERE id = ?",
            ("done" if ok else "failed", result[:500], at, repair),
        )

    def repairs(self, state: str | None = None, ticket: int | None = None) -> list[Repair]:
        sql, args = "SELECT * FROM room_repairs WHERE 1 = 1", list[Any]()
        if state is not None:
            sql += " AND state = ?"
            args.append(state)
        if ticket is not None:
            sql += " AND ticket = ?"
            args.append(ticket)
        return [Repair(**dict(r)) for r in self._conn().execute(sql + " ORDER BY id", args)]


def _state(row: sqlite3.Row) -> State:
    return State(
        contract=row["contract"],
        ticket=row["ticket"],
        status=row["status"],
        reason=row["reason"],
        fault=row["fault"],
        repair=row["repair"],
        written=Check(row["written"], row["written_reason"]),
        read=Check(row["read"], row["read_reason"]),
        fields=json.loads(row["fields"]),
        deadline=row["deadline"],
        note=row["note"],
        error=row["error"],
        run=row["run"],
        step=row["step"],
        at=row["at"],
        seq=row["seq"],
        facts=json.loads(row["facts"] or "{}"),
        criteria=None if row["criteria"] is None else json.loads(row["criteria"]),
        definition=json.loads(row["definition"] or "{}"),
    )


def _run(row: sqlite3.Row) -> Run:
    return Run(
        number=row["number"],
        process=row["process"],
        ticket=row["ticket"],
        started=row["started"],
        ended=row["ended"],
        outcome=row["outcome"],
        stop_reason=row["stop_reason"],
        cost_eur=row["cost_eur"],
        data=json.loads(row["data"]),
    )
