"""The room manager: one open report per red contract, nothing else."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_application_circle import (  # noqa: F401 - fixtures
    Script,
    World,
    letter,
    thin_second_page,
    vault,
    world,
)
from test_room import Setup, item

from lifeos.modules.room.contracts import RED
from lifeos.modules.room.manager import RoomManager

BASE = "https://lifeos.example.test"


class Board:
    """Where reports go: it keeps the tickets and which of them are still open."""

    def __init__(self, room: Any) -> None:
        self.tickets: list[dict[str, Any]] = []
        self.closed: set[int] = set()
        self.manager = RoomManager(room, self.open_ticket, self.is_open, BASE)

    def open_ticket(self, title: str, body: str) -> dict[str, Any]:
        number = len(self.tickets) + 1
        ticket = {"number": number, "url": f"https://example.test/issues/{number}",
                  "title": title, "body": body}  # fmt: skip
        self.tickets.append(ticket)
        return ticket

    def is_open(self, number: int) -> bool:
        return number not in self.closed


def red_order(vault_root: Path, tmp_path: Path) -> Setup:
    """An application whose order nobody took: C2 is red after 240 minutes."""
    setup = Setup(vault_root, tmp_path, circle=True)
    setup.start()
    setup.rooms.active(item(status="Active"))
    setup.clock.forward(241)
    setup.room.sweep()
    assert setup.room.current("C2", 7).status == RED
    return setup


def test_a_red_contract_is_reported_once_with_reason_and_link(
    vault_root: Path, tmp_path: Path
) -> None:
    setup = red_order(vault_root, tmp_path)
    board = Board(setup.room)
    events = board.manager.run()
    assert events == ["reported C2 of #7: https://example.test/issues/1"]
    report = board.tickets[0]
    assert "C2" in report["title"] and "#7 Nordwind Analytics GmbH" in report["title"]
    assert "240 minutes" in report["body"] and "missing: The deadline passed" in report["body"]
    assert "Restart the circle" in report["body"]  # the entry point for the repair
    assert f"{BASE}/control-room?process=applications&contract=C2&ticket=7" in report["body"]
    setup.clock.forward(5)
    assert board.manager.run() == []  # still red: no second report
    assert len(board.tickets) == 1


def test_nothing_red_means_no_report(vault_root: Path, tmp_path: Path) -> None:
    setup = Setup(vault_root, tmp_path, circle=True)
    setup.start()
    setup.rooms.active(item(status="Active"))  # C2 is running, C1 green, the rest grey
    board = Board(setup.room)
    assert board.manager.run() == []
    assert board.tickets == []


def test_a_closed_report_is_not_repeated_for_the_same_red_but_for_a_new_one(
    vault_root: Path, tmp_path: Path
) -> None:
    setup = red_order(vault_root, tmp_path)
    board = Board(setup.room)
    board.manager.run()
    board.closed.add(1)  # the owner has seen it and closed the ticket
    assert board.manager.run() == []
    # the order is taken, then a new order is missed again: a new red
    setup.room.circle_started(7, 1)
    setup.clock.forward(241)
    setup.rooms.active(item(status="Active"))
    setup.clock.forward(241)
    setup.room.sweep()
    assert setup.room.current("C2", 7).status == RED
    assert len(board.manager.run()) == 1
    assert len(board.tickets) == 2


def test_an_open_report_covers_a_new_red_of_the_same_contract(
    vault_root: Path, tmp_path: Path
) -> None:
    setup = red_order(vault_root, tmp_path)
    board = Board(setup.room)
    board.manager.run()
    setup.room.circle_started(7, 1)
    setup.clock.forward(241)
    setup.rooms.active(item(status="Active"))
    setup.clock.forward(241)
    setup.room.sweep()
    assert board.manager.run() == []  # the first report is still open
    assert len(board.tickets) == 1


def test_a_circle_that_stopped_red_is_reported_with_a_link_to_its_run(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    thin_second_page(monkeypatch, times=100)  # still failing after the revision
    world.run(Script())
    assert world.last.outcome == "red"
    before = [s.seq for s in world.room.store.of_run(world.last.number)]
    board = Board(world.room)
    events = board.manager.run()
    assert len(events) == 1 and "reported manager of #1" in events[0]
    body = board.tickets[0]["body"]
    assert "Reviewer contract, run 1" in body and "the fixed checks still fail" in body
    assert f"{BASE}/control-room?process=applications-circle&run=1&contract=manager" in body
    # it starts no agent and changes no contract
    assert [s.seq for s in world.room.store.of_run(world.last.number)] == before
    assert board.manager.run() == []


def test_a_broken_run_is_reported_where_it_broke_with_its_error(world: World) -> None:  # noqa: F811
    world.run(Script(WriterLetter=[RuntimeError("usage limit reached"), letter()]))
    board = Board(world.room)
    assert len(board.manager.run()) == 1
    report = board.tickets[0]
    assert "Writer contract is red for #1" in report["title"]
    assert "technical" in report["body"] and "usage limit reached" in report["body"]
    assert "Resume the run at this agent" in report["body"] and "`resume-run`" in report["body"]


def test_the_report_says_what_the_page_says(vault_root: Path, tmp_path: Path) -> None:
    """One source: the ticket is written from the same data `/api/room/reds` returns."""
    setup = red_order(vault_root, tmp_path)
    board = Board(setup.room)
    board.manager.run()
    body = board.tickets[0]["body"]
    red = setup.room.reds(BASE)[0]
    assert red["contract"] == {
        "id": "C2", "code": "C2", "label": "Order for the circle",
        "sender": "Start writing", "receiver": "Application circle",
    }  # fmt: skip
    assert [f["id"] for f in red["failed"]] == ["in-time"]
    failed = red["failed"][0]
    assert failed["text"] in body and failed["fix"] in body and "**What to do:**" in body
    assert red["repair"]["action"] == "restart-circle"
    assert red["repair"]["request"] == {
        "method": "POST", "path": "/api/room/repair",
        "body": {"action": "restart-circle", "ticket": 7},
    }  # fmt: skip
    assert red["link"] in body and red["since"] == red["state"]["at"]
    assert red["definition"]["path"].endswith("Contracts/C2 Order for the circle.md")


def test_the_report_links_the_definition_in_the_vault(vault_root: Path, tmp_path: Path) -> None:
    from lifeos.modules.room.definitions import Definitions, write_defaults

    setup = Setup(vault_root, tmp_path, circle=True)
    write_defaults(setup.vault)
    setup.room.definitions = Definitions(setup.vault)
    setup.start()
    setup.rooms.active(item(status="Active"))
    setup.clock.forward(241)
    setup.room.sweep()
    board = Board(setup.room)
    board.manager.run()
    body = board.tickets[0]["body"]
    assert "What this contract asks for is defined in the vault" in body
    assert (f"{BASE}/knowledge/Projects/LifeOS/Control%20Room/Applications/Contracts/"
            "C2%20Order%20for%20the%20circle.md") in body  # fmt: skip


def test_a_stopped_circle_reports_the_open_criterion(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    thin_second_page(monkeypatch, times=100)
    world.run(Script())
    red = world.room.reds()[0]
    assert red["contract"]["code"] == "A3" and [f["id"] for f in red["failed"]] == ["checks-closed"]
    assert red["repair"]["request"]["body"] == {"action": "restart-circle", "ticket": 1,
                                                "run": 1, "agent": "manager"}  # fmt: skip
