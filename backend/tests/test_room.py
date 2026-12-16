"""Control room v2: contracts, deadlines, the pipeline of applications and its repairs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lifeos.agents import comments
from lifeos.core.db import Database
from lifeos.core.files import FileStore
from lifeos.core.vault import Vault
from lifeos.modules.applications.board import BoardItem
from lifeos.modules.room.applications import NOTHING_TO_FREEZE, ApplicationRoom, owner_comments
from lifeos.modules.room.contracts import (
    GREEN,
    GREY,
    MISSING,
    QUALITY,
    RED,
    REPAIR_FREEZE,
    REPAIR_LEARN,
    REPAIR_SNAPSHOT,
    REPAIRS,
    RUNNING,
    TECHNICAL,
)
from lifeos.modules.room.service import CIRCLE_OFF, Room, RoomError
from lifeos.modules.room.store import RoomStore

FOLDER = "ready/applications/2026-12-01 Nordwind Analytics"
SENT_FOLDER = "ready/knowledge/Career/Applications/Sent/2026-12-01 Nordwind Analytics"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def forward(self, minutes: int) -> None:
        self.now += timedelta(minutes=minutes)


class FakeApplications:
    """What the room uses of ``Applications``: the index, freezing and the snapshot."""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.on_started: Any = None
        self.on_moved: Any = None
        self.entries: dict[str, dict[str, Any]] = {}
        self.freeze: Any = "frozen 2 documents"

    def index(self) -> dict[str, dict[str, Any]]:
        return self.entries

    def add(self, number: int, folder: str = FOLDER, snapshot: bool = True) -> dict[str, Any]:
        entry = {"folder": folder, "company": "Nordwind Analytics GmbH", "title": "Data Engineer",
                 "issue_url": f"https://example.test/issues/{number}",
                 "created": "2026-12-01T08:00:00+00:00"}  # fmt: skip
        self.entries[str(number)] = entry
        if snapshot:
            path = self.vault.root / folder
            path.mkdir(parents=True, exist_ok=True)
            (path / "Posting.md").write_text("# Data Engineer\n", encoding="utf-8")
        return entry

    def sent(self, item: Any) -> str | None:
        if isinstance(self.freeze, Exception):
            raise self.freeze
        return self.freeze

    def resnapshot(self, number: int) -> str:
        path = self.vault.root / self.entries[str(number)]["folder"]
        path.mkdir(parents=True, exist_ok=True)
        (path / "Posting.md").write_text("# Data Engineer\n", encoding="utf-8")
        return "snapshot written"


class Setup:
    def __init__(self, root: Path, tmp: Path, circle: bool = False) -> None:
        self.vault = Vault.open(root)
        self.clock = Clock()
        self.room = Room(RoomStore(Database.for_vault(self.vault)), circle_enabled=circle,
                         clock=self.clock)  # fmt: skip
        self.applications = FakeApplications(self.vault)
        self.files = FileStore.open(tmp / "files")
        self.rooms = ApplicationRoom(self.room, self.vault, self.files, self.applications)  # type: ignore[arg-type]

    def start(self, number: int = 7, snapshot: bool = True) -> None:
        self.rooms.started(number, self.applications.add(number, snapshot=snapshot))

    def freeze_files(self) -> None:
        """Make the archive fields resolve: two PDFs and the folder in ``Sent/``."""
        self.rooms._archive_fields = lambda number, entry: {  # type: ignore[method-assign]
            "pdfs": [{"path": "a.pdf", "rev": "1"}, {"path": "b.pdf", "rev": "2"}],
            "folder": SENT_FOLDER,
            "comments": None,
            "ticket": {"number": number, "status": "Sent"},
        }


def item(number: int = 7, status: str = "Sent") -> BoardItem:
    return BoardItem(f"item-{number}", f"issue-{number}", number, "Data Engineer",
                     f"https://example.test/issues/{number}", "OPEN", status)  # fmt: skip


@pytest.fixture
def setup(vault_root: Path, tmp_path: Path) -> Setup:
    return Setup(vault_root, tmp_path)


# -- C1 -----------------------------------------------------------------------------------------


def test_started_application_writes_a_green_c1_with_the_snapshot_state(setup: Setup) -> None:
    setup.start()
    state = setup.room.current("C1", 7)
    assert state.status == GREEN
    assert state.fields["snapshot"]["path"] == f"{FOLDER}/Posting.md"
    assert len(state.fields["snapshot"]["rev"]) == 12
    assert state.fields["ticket"]["number"] == 7


def test_missing_required_field_turns_the_contract_red_and_names_it(setup: Setup) -> None:
    setup.start(snapshot=False)
    state = setup.room.current("C1", 7)
    assert state.status == RED
    assert state.fault == QUALITY
    assert "Posting snapshot" in state.reason and "Folder" in state.reason
    assert state.repair == REPAIR_SNAPSHOT


def test_repair_recreates_the_snapshot_and_c1_turns_green(setup: Setup) -> None:
    setup.start(snapshot=False)
    done = setup.room.repair(REPAIR_SNAPSHOT, 7, requested_by="owner")
    assert done["state"] == "done"
    assert setup.room.current("C1", 7).status == GREEN
    history = [s.status for s in setup.room.store.history("C1", 7)]
    assert history == [RED, GREEN]  # the red time stays in the history


def test_unknown_repair_and_unknown_application_are_refused(setup: Setup) -> None:
    setup.start()
    with pytest.raises(RoomError):
        setup.room.repair("delete-everything", 7)
    with pytest.raises(RoomError):
        setup.room.repair(REPAIR_SNAPSHOT, 99)


# -- C2 / C3 ------------------------------------------------------------------------------------


def test_circle_switched_off_leaves_c2_and_c3_grey_with_a_note(setup: Setup) -> None:
    setup.start()
    setup.rooms.active(item(status="Active"))
    for contract in ("C2", "C3"):
        state = setup.room.current(contract, 7)
        assert (state.status, state.note) == (GREY, CIRCLE_OFF)
    setup.clock.forward(600)
    assert setup.room.sweep() == []  # no deadline runs while the circle is off


def test_order_runs_with_a_deadline_and_turns_red_when_nobody_takes_it(
    vault_root: Path, tmp_path: Path
) -> None:
    setup = Setup(vault_root, tmp_path, circle=True)
    setup.start()
    setup.rooms.comments = lambda _: [{"n": 1, "text": "more weight on Python"}]
    setup.rooms.active(item(status="Active"))
    order = setup.room.current("C2", 7)
    assert order.status == RUNNING and order.deadline is not None
    assert order.fields["comments"][0]["text"] == "more weight on Python"
    setup.clock.forward(29)
    assert setup.room.sweep() == []
    setup.clock.forward(2)
    turned = setup.room.sweep()
    assert [(s.contract, s.status, s.fault) for s in turned] == [("C2", RED, MISSING)]
    assert "30 minutes" in turned[0].reason
    assert setup.room.sweep() == []  # red once, not again every minute


# -- C4 -----------------------------------------------------------------------------------------


def test_sent_freezes_and_c4_turns_green_and_the_learning_becomes_due(setup: Setup) -> None:
    setup.start()
    setup.freeze_files()
    assert setup.rooms.sent(item()) == "frozen 2 documents"
    archive = setup.room.current("C4", 7)
    assert archive.status == GREEN and archive.fields["folder"] == SENT_FOLDER
    learning = setup.room.current("C5", 7)
    assert learning.status == RUNNING and learning.deadline is not None
    assert learning.fields["ticket"] == {
        "number": 7, "url": "https://example.test/issues/7", "status": "Sent",
    }  # fmt: skip
    assert [s.ticket for s in setup.room.learning_due()] == [7]
    subject = setup.room.store.subject(7)
    assert subject is not None and subject.closed is None  # the learning is still to come


def test_a_green_c5_closes_the_application(setup: Setup) -> None:
    setup.start()
    setup.freeze_files()
    setup.rooms.sent(item())
    fields = {"application": SENT_FOLDER, "ticket": {"number": 7, "status": "Sent"}}
    failed = setup.room.learned(7, fields, error="RuntimeError: no answer")
    assert (failed.status, failed.fault, failed.repair) == (RED, TECHNICAL, REPAIR_LEARN)
    assert setup.room.store.subject(7).closed is None  # type: ignore[union-attr]
    assert setup.room.learning_due() == []
    nothing = setup.room.learned(7, fields, reason="no sent application to learn from")
    assert (nothing.status, nothing.fault) == (RED, QUALITY)
    incomplete = setup.room.learned(7, fields)  # the report is missing
    assert incomplete.status == RED and "Report" in incomplete.reason
    assert setup.room.store.subject(7).closed is None  # type: ignore[union-attr]
    done = setup.room.learned(7, fields | {"learned": {"path": "Learned.md", "rev": "1"}})
    assert done.status == GREEN
    assert setup.room.store.subject(7).closed is not None  # type: ignore[union-attr]
    # the ticket stays in Sent: the board does not open the application again
    setup.rooms.observe([item(7, "Sent")])
    assert setup.room.store.subject(7).closed is not None  # type: ignore[union-attr]


def test_a_frozen_application_is_not_done_before_it_was_learned_from(setup: Setup) -> None:
    setup.start()
    setup.rooms.observe([item(7, "Rejected")])
    assert setup.room.store.subject(7).closed is not None  # type: ignore[union-attr]
    setup.freeze_files()
    setup.rooms.sent(item())
    setup.rooms.observe([item(7, "Sent")])  # back among the open ones: C5 is not green yet
    assert setup.room.store.subject(7).closed is None  # type: ignore[union-attr]


def test_retry_learning_makes_c5_due_again_for_a_sent_application(setup: Setup) -> None:
    assert REPAIR_LEARN == "retry-learning" and REPAIR_LEARN in REPAIRS
    setup.start()
    refused = setup.room.repair(REPAIR_LEARN, 7)  # not sent: nothing to learn from
    assert refused["state"] == "failed" and "was not sent" in refused["result"]
    assert setup.room.current("C5", 7).status == GREY
    setup.freeze_files()
    setup.rooms.sent(item())
    setup.applications.entries["7"]["folder"] = SENT_FOLDER
    setup.room.learned(7, {"application": SENT_FOLDER}, error="RuntimeError: no answer")
    assert setup.room.current("C5", 7).status == RED
    done = setup.room.repair(REPAIR_LEARN, 7)
    assert done["state"] == "done" and "next round" in done["result"]
    again = setup.room.current("C5", 7)
    assert again.status == RUNNING and again.fields["application"] == SENT_FOLDER
    assert [s.status for s in setup.room.store.history("C5", 7)] == [RUNNING, RED, RUNNING]


def test_a_second_freeze_does_not_ask_for_the_learning_again(setup: Setup) -> None:
    setup.start()
    setup.freeze_files()
    setup.rooms.sent(item())
    fields = {"application": SENT_FOLDER, "ticket": {"number": 7, "status": "Sent"},
              "learned": {"path": "Learned.md", "rev": "1"}}  # fmt: skip
    setup.room.learned(7, fields)
    setup.room.repair(REPAIR_FREEZE, 7)
    assert setup.room.current("C5", 7).status == GREEN


def test_a_moved_folder_reaches_the_subject_and_the_archive_fields(setup: Setup) -> None:
    setup.start()
    assert setup.applications.on_moved == setup.rooms.moved
    entry = setup.applications.entries["7"]
    assert setup.rooms._archive_fields(7, entry)["folder"] == ""  # not in Sent/
    entry["folder"] = SENT_FOLDER
    assert setup.rooms._archive_fields(7, entry)["folder"] == ""  # no such folder
    folder = setup.vault.root / SENT_FOLDER
    folder.mkdir(parents=True)
    setup.rooms.moved(7, SENT_FOLDER)
    assert setup.room.store.subject(7).folder == SENT_FOLDER  # type: ignore[union-attr]
    fields = setup.rooms._archive_fields(7, entry)
    assert fields["folder"] == SENT_FOLDER and fields["comments"] is None
    assert fields["pdfs"] == [] and fields["ticket"]["status"] == "Sent"
    (folder / "Comments.md").write_text("# The owner's review comments\n", encoding="utf-8")
    comments = setup.rooms._archive_fields(7, entry)["comments"]
    assert comments["path"] == f"{SENT_FOLDER}/Comments.md" and len(comments["rev"]) == 12
    setup.rooms.moved(99, SENT_FOLDER)  # an application the room does not know: ignored
    assert setup.room.store.subject(99) is None


def test_missed_archive_deadline_is_red_and_green_later_keeps_the_red_time(setup: Setup) -> None:
    setup.start()
    setup.room.archive_due(7, {"ticket": {"number": 7}})
    assert setup.room.current("C4", 7).status == RUNNING
    setup.clock.forward(31)
    setup.room.sweep()
    late = setup.room.current("C4", 7)
    assert (late.status, late.fault, late.repair) == (RED, MISSING, REPAIR_FREEZE)
    setup.freeze_files()
    setup.room.repair(REPAIR_FREEZE, 7)
    assert setup.room.current("C4", 7).status == GREEN
    shown = setup.room.contract("C4", 7)["history"]
    assert [h["status"] for h in shown] == [RUNNING, RED, GREEN]


def test_failed_freezing_is_a_technical_fault_with_the_error(setup: Setup) -> None:
    setup.start()
    setup.applications.freeze = RuntimeError("file store is not writable")
    with pytest.raises(RuntimeError):
        setup.rooms.sent(item())
    state = setup.room.current("C4", 7)
    assert (state.status, state.fault) == (RED, TECHNICAL)
    assert "file store is not writable" in state.error


def test_nothing_to_freeze_is_a_quality_fault(setup: Setup) -> None:
    setup.start()
    setup.applications.freeze = NOTHING_TO_FREEZE
    setup.rooms.sent(item())
    state = setup.room.current("C4", 7)
    assert (state.status, state.fault) == (RED, QUALITY)
    assert "no review package" in state.reason


# -- the pipeline -------------------------------------------------------------------------------


def test_pipeline_counts_each_contract_and_shows_the_worst_light(setup: Setup) -> None:
    setup.start(7)
    setup.rooms.started(8, setup.applications.add(8, folder="ready/applications/gone",
                                                  snapshot=False))  # fmt: skip
    data = setup.room.pipeline()
    assert data["applications"] == 2
    assert [c["id"] for c in data["contracts"]] == [
        "C1", "C2", "C3", "C4", "C5", "J7", "J8", "J1", "J2", "J3", "J4", "J5", "J6",
    ]  # fmt: skip
    first = data["contracts"][0]
    assert first["counts"] == {GREEN: 1, RED: 1} and first["status"] == RED
    assert data["contracts"][3]["counts"] == {GREY: 2}
    assert data["contracts"][4]["counts"] == {GREY: 2}
    assert [n["id"] for n in data["nodes"]][0] == "start"
    jobs, applications = data["rows"]
    assert [n["id"] for n in jobs["nodes"]] == [
        "job-boards", "prefilter", "prescreen", "selection", "assessment", "suggestions", "start",
        "job-learning",
    ]  # fmt: skip
    # the chain passes through a block of the next row and comes back to the job learning
    assert [n.get("elsewhere", False) for n in jobs["nodes"]][-3:] == [False, True, False]
    assert jobs["links"][-2:] == [
        {"from": "suggestions", "to": "start", "contracts": ["J7"]},
        {"from": "start", "to": "job-learning", "contracts": ["J8"]},
    ]
    assert next(k for k in jobs["links"] if k["from"] == "assessment")["contracts"] == [
        "J5", "J6",
    ]  # fmt: skip
    assert applications["nodes"] == data["nodes"]
    day = next(c for c in data["contracts"] if c["id"] == "J1")
    assert (day["subject"], day["status"], day["day"]) == ("day", GREY, None)
    rows = setup.room.listing("C1")
    assert [r["ticket"] for r in rows] == [8, 7]  # red first
    assert [r["state"]["contract"] for r in setup.room.reds()] == ["C1"]


def test_closed_applications_leave_the_pipeline_after_a_week(setup: Setup) -> None:
    setup.start(7)
    setup.rooms.observe([item(7, "Rejected")])
    assert setup.room.pipeline()["applications"] == 1
    setup.clock.forward(8 * 24 * 60)
    assert setup.room.pipeline()["applications"] == 0
    assert setup.room.contract("C1", 7)["state"]["status"] == GREEN  # still there to look at


def test_applications_from_before_the_room_are_registered_from_the_index(setup: Setup) -> None:
    setup.applications.add(3)
    setup.rooms.observe([item(3, "New")])
    assert setup.room.current("C1", 3).status == GREEN
    assert setup.room.store.subject(3).status == "New"  # type: ignore[union-attr]


def test_owner_comments_are_numbered_and_agent_comments_left_out() -> None:
    notes = [
        {"body": "Please stress the data platform work.", "createdAt": "2026-12-01T08:00:00Z"},
        {"body": f"Taken.\n{comments.marker('application-writer')}"},
        {"body": "  "},
        {"body": "Is the team remote?"},
    ]
    found = owner_comments(notes)
    assert [(c["n"], c["text"]) for c in found] == [
        (1, "Please stress the data platform work."),
        (2, "Is the team remote?"),
    ]


# -- API ----------------------------------------------------------------------------------------


def test_api_serves_the_pipeline_and_refuses_strangers(
    client: TestClient, anon: TestClient
) -> None:
    assert anon.get("/api/room/pipeline").status_code == 401
    data = client.get("/api/room/pipeline").json()
    assert data["circleEnabled"] is False
    assert len([c for c in data["contracts"] if c["id"].startswith("C")]) == 5
    assert client.get("/api/room/contracts/C9").status_code == 404
    assert client.get("/api/room/contracts/C1/5").status_code == 404
    answer = client.post("/api/room/repair", json={"action": "retry-freeze", "ticket": 5})
    assert answer.status_code == 404
