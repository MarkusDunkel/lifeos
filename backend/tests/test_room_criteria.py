"""Criteria of a contract: each check, what a stored version shows, and old versions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.room.checks import FAILED, PASSED, PENDING, evaluate
from lifeos.modules.room.contracts import GREEN, GREY, RED, RUNNING, Check, State, settle
from lifeos.modules.room.definitions import defaults
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import MIGRATIONS, RoomStore, Subject

NOW = "2026-12-10T09:00:00+00:00"
LATER = "2026-12-10T09:30:00+00:00"


def kind(contract: str):
    return defaults().contracts[contract]


def outcome(state: State, contract: str, *, fulfilled: bool, now: str = NOW) -> dict[str, Any]:
    settle(state, kind(contract), fulfilled=fulfilled, now=now)
    return {c["id"]: c for c in evaluate(state, kind(contract))}


def test_nothing_due_is_pending_not_failed() -> None:
    found = outcome(State("C3", 7), "C3", fulfilled=False)
    assert {c["status"] for c in found.values()} == {PENDING}
    assert set(found) == {"field-cv_pdf", "field-letter_pdf", "field-ticket", "field-outcome",
                          "ran", "in-time"}  # fmt: skip


def test_a_running_deadline_and_a_missed_one() -> None:
    state = State("C2", 7, written=Check(GREEN), fields={"ticket": {"number": 7}}, deadline=LATER)
    found = outcome(state, "C2", fulfilled=False)
    assert state.status == RUNNING
    assert found["in-time"]["status"] == PENDING and found["in-time"]["value"] == f"until {LATER}"
    assert found["field-ticket"]["status"] == PASSED and found["taken"]["status"] == PENDING
    missed = outcome(state, "C2", fulfilled=False, now=LATER)
    assert state.status == RED and missed["in-time"]["status"] == FAILED
    assert (
        missed["in-time"]["fault"] == "missing" and missed["in-time"]["repair"] == "restart-circle"
    )
    assert "did not start within 30 minutes" in missed["in-time"]["detail"]
    assert [c["id"] for c in missed.values() if c["status"] == FAILED] == ["in-time"]


def test_a_taken_order_is_green_on_both_sides() -> None:
    state = State("C2", 7, written=Check(GREEN), read=Check(GREEN, "taken by run 3"),
                  fields={"ticket": {"number": 7}})  # fmt: skip
    found = outcome(state, "C2", fulfilled=True)
    assert state.status == GREEN and {c["status"] for c in found.values()} == {PASSED}
    assert found["taken"]["value"] == "taken by run 3"


def test_a_technical_error_fails_only_the_run_criterion() -> None:
    state = State("writer", 7, error="RuntimeError: usage limit reached\nmore", run=1, step=2)
    found = outcome(state, "writer", fulfilled=False)
    assert state.status == RED and state.fault == "technical"
    assert [c["id"] for c in found.values() if c["status"] == FAILED] == ["ran"]
    assert found["ran"]["detail"] == "RuntimeError: usage limit reached"
    assert found["ran"]["repair"] == "resume-run" and "Resume the run" in found["ran"]["fix"]


def test_a_reported_fault_without_a_criterion_is_not_lost() -> None:
    state = State("C4", 7, written=Check(RED, "something new broke"), fields={"ticket": {"n": 7}})
    found = outcome(state, "C4", fulfilled=False)
    assert found["reported-written"]["status"] == FAILED
    assert found["reported-written"]["detail"] == "something new broke"
    named = State("C4", 7, written=Check(RED, "x"), facts={"unknown-check": ["it failed"]})
    assert outcome(named, "C4", fulfilled=False)["unknown-check"]["detail"] == "it failed"


def test_the_reviewers_score_is_the_receivers_side() -> None:
    judged = {"score": 2, "passed": False, "findings": ["only the industry"]}
    fields = {"notes": {"path": "n.md", "rev": "1"}, "sources": 2, "assessment": judged}
    read = Check(RED, "Reviewer: only the industry")
    state = State("research", 7, written=Check(GREEN), read=read, fields=fields)
    found = outcome(state, "research", fulfilled=True)
    assert state.status == RED and state.fault == "quality"
    score = found["reviewer-score"]
    assert (score["status"], score["side"], score["value"]) == (FAILED, "read", "score 2 of 5")
    assert score["detail"] == "only the industry" and found["sources"]["value"] == "2"
    assert "reported-read" not in found  # the criterion names it


def test_a_version_from_before_criteria_were_stored(vault_root: Path) -> None:
    """The migration only adds columns: old rows stay, and their criteria are worked out
    when they are shown."""
    vault = Vault.open(vault_root)
    db = Database.for_vault(vault)
    db.migrate("room", MIGRATIONS[:1])
    db.connect().execute(
        "INSERT INTO room_contracts (contract, ticket, at, status, written, read, fields) "
        "VALUES ('C1', 7, ?, 'green', 'green', 'green', ?)",
        (NOW, json.dumps({"snapshot": {"path": "a/Posting.md", "store": "vault", "rev": "abc"},
                          "company": "Nordwind", "folder": "a", "ticket": {"number": 7}})),
    )  # fmt: skip
    room = Room(RoomStore(db))
    room.subject(Subject(7, "applications", "Nordwind"))
    old = room.store.current("C1", 7)
    assert old is not None and old.criteria is None and old.facts == {} and old.definition == {}
    shown = room.contract("C1", 7)["state"]
    assert shown["criteriaStored"] is False and shown["definition"] is None
    assert {c["status"] for c in shown["criteria"]} == {PASSED}
    assert shown["criteria"][0]["value"] == "a/Posting.md · state abc"
    fresh = room.started(7, {"snapshot": None, "company": "Nordwind", "folder": "a",
                             "ticket": {"number": 7}})  # fmt: skip
    assert fresh.criteria is not None and room.contract("C1", 7)["state"]["criteriaStored"] is True
    assert GREY not in {fresh.status}
