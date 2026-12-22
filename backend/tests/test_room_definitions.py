"""The control room's definitions: read from the vault, the starter version where it has none."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.room.checks import CHECKS, criteria_of
from lifeos.modules.room.contracts import GREEN, RED, RUNNING, State
from lifeos.modules.room.definitions import (
    DEFINITIONS_DIR,
    Definitions,
    Invalid,
    default_files,
    defaults,
    placeholders,
    split,
    write_defaults,
)
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import RoomStore, Subject

ORDER = f"{DEFINITIONS_DIR}/Applications/Contracts/C2 Order for the circle.md"
WRITER = f"{DEFINITIONS_DIR}/Applications/Application circle/Blocks/Writer.md"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def forward(self, minutes: int) -> None:
        self.now += timedelta(minutes=minutes)


def edit(vault: Vault, rel: str, old: str, new: str) -> None:
    path = vault.root / rel
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def vault(vault_root: Path) -> Vault:
    found = Vault.open(vault_root)
    write_defaults(found)
    return found


def test_the_starter_version_is_valid_and_complete() -> None:
    base = defaults()
    assert {"C1", "C2", "C3", "C4", "C5", "research", "writer", "manager"} <= set(base.contracts)
    for contract in base.contracts.values():
        assert not contract.problems
        for criterion in criteria_of(contract):
            assert criterion.check in CHECKS and criterion.shown()
    assert {b.kind for b in base.blocks.values()} == {
        "source", "process", "dataset", "actionable",
    }  # fmt: skip
    # every prompt the code fills in is there, with the placeholders the code gives it
    prompts = {(b.id, name): text for b in base.blocks.values() for name, text in b.prompts.items()}
    assert set(prompts) == {
        ("applications-circle", "rules"), ("research", "main"), ("research", "facts"),
        ("research", "update"),
        ("writer", "cv"), ("writer", "letter"), ("manager", "main"), ("manager", "routing"),
        ("learning", "main"), ("learning", "method"), ("learning", "session"),
        ("pair-learning", "main"), ("talk-gardener", "main"),
        ("prescreen", "main"), ("assessment", "main"), ("assessment", "research"),
        ("daily-picks", "main"),
    }  # fmt: skip
    for name in ("cv", "letter"):
        assert placeholders(prompts["writer", name]) == {"rules", "agent", "knowledge", "places",
                                                         "master"}  # fmt: skip
    assert placeholders(prompts["manager", "main"]) == set()  # it reads with fresh eyes
    assert placeholders(prompts["learning", "main"]) == {"knowledge", "places", "application",
                                                         "method"}  # fmt: skip
    # what the agent and a session share, and the session's own course: read as they are
    assert placeholders(prompts["learning", "method"]) == set()
    assert placeholders(prompts["learning", "session"]) == set()
    assert placeholders(prompts["pair-learning", "main"]) == {"knowledge", "places"}
    assert placeholders(prompts["research", "main"]) == {"searches"}
    assert placeholders(prompts["assessment", "research"]) == {"searches"}
    assert placeholders(prompts["prescreen", "main"]) == {"wishes", "profiles"}
    assert placeholders(prompts["assessment", "main"]) == {
        "agent", "wishes", "guide", "master", "profiles", "overview", "skill_names",
    }  # fmt: skip


def test_the_chain_and_the_inside_come_from_the_files() -> None:
    d = Definitions()
    assert [b.id for b in d.chain("applications")] == [
        "start", "start-writing", "applications-circle", "review-and-send", "learning",
        "knowledge",
    ]  # fmt: skip
    assert [b.id for b in d.chain("jobs")] == [
        "job-boards", "prefilter", "prescreen", "selection", "assessment", "suggestions",
        "daily-picks",
    ]  # fmt: skip
    assert (d.block("learning").kind, d.block("knowledge").kind) == ("process", "dataset")  # type: ignore[union-attr]
    assert d.block("examples") is None
    assert [b.id for b in d.inside("applications-circle")] == ["research", "writer", "manager"]
    assert [
        (c.id, c.sender, c.receiver) for c in d.between("") if c.id.startswith("C")
    ] == [  # fmt: skip
        ("C1", "start", "start-writing"),
        ("C2", "start-writing", "applications-circle"),
        ("C3", "applications-circle", "review-and-send"),
        ("C4", "review-and-send", "learning"),
        ("C5", "learning", "knowledge"),
    ]
    assert [c.code for c in d.between("applications-circle")] == ["A1", "A2", "A3"]
    archive, learned = d.contract("C4"), d.contract("C5")
    assert archive is not None and learned is not None
    assert [f.key for f in archive.fields] == ["pdfs", "folder", "comments", "ticket"]
    comments = archive.fields[2]
    assert comments.reference and not comments.required
    assert learned.repair == "retry-learning" and learned.deadline_minutes == 240
    assert [f.key for f in learned.fields if f.required] == ["application", "learned", "ticket"]


def test_the_files_are_written_once_and_never_overwritten(vault: Vault) -> None:
    folder = vault.root / DEFINITIONS_DIR
    written = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.md"))
    assert written == sorted(default_files())
    edit(vault, ORDER, "deadline_minutes: 240", "deadline_minutes: 45")
    assert write_defaults(vault) == []  # nothing is missing, nothing is touched
    assert "deadline_minutes: 45" in (vault.root / ORDER).read_text(encoding="utf-8")
    # a file that was renamed is still found by its id, and not created a second time
    (vault.root / ORDER).rename(vault.root / DEFINITIONS_DIR / "Order.md")
    assert write_defaults(vault) == []
    assert Definitions(vault).contract("C2").deadline_minutes == 45  # type: ignore[union-attr]


def test_the_vault_drives_the_deadline_without_a_restart(vault: Vault) -> None:
    clock = Clock()
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=True, clock=clock,
                definitions=Definitions(vault))  # fmt: skip
    room.subject(Subject(7, "applications", "Nordwind"))
    assert room.kind("C2").doc.store == "vault"
    order = room.ordered(7, {"ticket": {"number": 7, "status": "Active"}})
    assert order.status == RUNNING and order.definition["path"] == ORDER
    edit(vault, ORDER, "deadline_minutes: 240", "deadline_minutes: 10")
    clock.forward(1)
    again = room.ordered(7, {"ticket": {"number": 7, "status": "Active"}})
    clock.forward(11)
    turned = room.sweep()
    assert [s.contract for s in turned] == ["C2"] and turned[0].status == RED
    assert turned[0].reason == "deadline passed: the circle did not start within 10 minutes"
    assert again.definition["rev"] != order.definition["rev"]  # which state applied is kept


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ("deadline_minutes: 240", "deadline_minutes: [30", "not valid YAML"),
        ("deadline_minutes: 240", "deadline_minutes: 0", "from 1 to 1440"),
        ("repair: restart-circle\nfix:", "repair: reboot\nfix:", "no repair `reboot`"),
        ("    check: taken", "    check: guessed", "no check `guessed`"),
        ("  - id: field-ticket", "  - id: field-nothing", "no field `nothing`"),
    ],
)
def test_a_broken_file_falls_back_and_says_why(vault: Vault, old: str, new: str,
                                               why: str) -> None:  # fmt: skip
    edit(vault, ORDER, old, new)
    d = Definitions(vault)
    loaded = d.load()
    assert len(loaded.problems) == 1 and why in loaded.problems[0] and ORDER in loaded.problems[0]
    order = loaded.contracts["C2"]
    assert order.doc.store == "code" and order.deadline_minutes == 240  # the starter version
    assert order.problems == loaded.problems  # said at the contract it concerns
    assert loaded.contracts["C1"].doc.store == "vault"  # every other file still counts
    assert d.contract_json(order)["problems"]


def test_windows_line_ends_and_a_second_file_with_the_same_id(vault: Vault) -> None:
    path = vault.root / ORDER
    path.write_bytes(path.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
    assert Definitions(vault).load().problems == ()
    copy = vault.root / DEFINITIONS_DIR / "Zweite.md"
    copy.write_bytes(path.read_bytes())
    problems = Definitions(vault).load().problems
    assert len(problems) == 1 and "defined in a second file" in problems[0]


def test_a_prompt_must_keep_the_placeholders_the_code_fills(vault: Vault) -> None:
    d = Definitions(vault)
    assert d.block("writer").doc.store == "vault"  # type: ignore[union-attr]
    edit(vault, WRITER, "{places}", "(none)")
    writer = d.block("writer")
    assert writer is not None and writer.doc.store == "code"  # the cache noticed the change
    assert "{places}" in d.prompt("writer", "cv")
    assert "`## Prompt: cv` must use exactly these placeholders" in writer.problems[0]
    # a change of the words is taken, at once
    edit(vault, WRITER, "(none)", "{places}")
    edit(
        vault, WRITER, "You write the CV for one job application", "Write the CV of one application"
    )
    assert d.prompt("writer", "cv").startswith("Write the CV of one application")
    assert d.load().problems == ()


def test_split_names_what_is_wrong() -> None:
    with pytest.raises(Invalid, match="no front matter"):
        split("# just a text\n")
    with pytest.raises(Invalid, match="not closed"):
        split("---\nroom: contract\n")
    data, body = split("---\nroom: block\nid: x\n---\n\n# X\n")
    assert data == {"room": "block", "id": "x"} and body == "# X\n"


def test_definitions_for_the_page() -> None:
    shown = Definitions().to_json()
    by_id = {c["id"]: c for c in shown["contracts"]}
    assert set(by_id) == {"C1", "C2", "C3", "C4", "C5", "research", "writer", "manager",
                          "J1", "J2", "J3", "J4", "J5", "J6", "J7", "J9"}  # fmt: skip
    assert by_id["J1"]["subject"] == "day" and by_id["J7"]["subject"] == "ticket"
    assert by_id["C5"]["senderLabel"] == "Learning"
    assert by_id["C5"]["receiverLabel"] == "Application knowledge"
    order = by_id["C2"]
    assert (
        order["senderLabel"] == "Start writing" and order["receiverLabel"] == "Application circle"
    )
    assert order["summary"] and order["trigger"] and "## Colours" in order["body"]
    assert [c["id"] for c in order["criteria"]] == ["field-ticket", "taken", "ran", "in-time"]
    assert "240 minutes" in order["criteria"][3]["text"] and order["criteria"][3]["fix"]
    assert by_id["writer"]["parent"] == "applications-circle" and by_id["writer"]["code"] == "A2"
    blocks = {b["id"]: b for b in shown["blocks"]}
    assert blocks["applications-circle"]["inside"] is True and blocks["start"]["inside"] is False
    assert blocks["writer"]["prompts"] == ["cv", "letter"]
    assert "examples" not in blocks and blocks["knowledge"]["kind"] == "dataset"
    assert blocks["learning"]["prompts"] == ["main", "method", "session"]
    assert blocks["learning"]["settings"] == {
        "model": "claude-opus-5-5", "effort": "high", "timeout_minutes": 60, "max_turns": 200,
        "max_words": 2500, "rederive_every": 5,
    }  # fmt: skip
    # where the agent works; without a vault nothing is resolved
    access = blocks["learning"]["access"]
    assert [(e["mode"], e["label"]) for e in access] == [
        ("always", "Career/Applications/START.md"),
        ("always", "Career/Applications/Knowledge/"),
        ("always", "Career/Applications/Master/cv.yaml"),
        ("always", "{application}/"),
        ("on_demand", "Career/Applications/Sent/"),
        ("on_demand", "Career/Applications/Drafts/"),
        ("on_demand", "Career/Applications/Archive/"),
        ("on_demand", "Career/Applications/AMS/"),
        ("on_demand", "Career/Applications/Pairs/"),
        ("write", "Career/Applications/Knowledge/"),
        ("write", "Career/Applications/START.md"),
        ("write", "{application}/Learned.md"),
    ]
    assert [e["kind"] for e in access[:4]] == ["file", "folder", "file", "pattern"]
    assert not any(e["exists"] for e in access) and all(e["note"] for e in access)
    assert set(access[0]) == {"mode", "label", "path", "kind", "exists", "knowledge", "children",
                              "more", "note"}  # fmt: skip
    assert blocks["start"]["access"] == []
    assert shown["vocabulary"]["statuses"]["grey"]["label"] == "Not yet"
    assert shown["vocabulary"]["repairs"]["resume-run"]["does"]


def test_a_stored_version_keeps_its_criteria(vault: Vault) -> None:
    room = Room(RoomStore(Database.for_vault(vault)), definitions=Definitions(vault))
    room.subject(Subject(7, "applications", "Nordwind"))
    state = room.started(7, {"snapshot": None, "company": "Nordwind", "folder": "",
                             "ticket": {"number": 7}})  # fmt: skip
    assert state.status == RED
    shown = room.state_json(room.store.current("C1", 7) or State("C1", 7))
    failed = {c["id"]: c for c in shown["criteria"] if c["status"] == "failed"}
    assert set(failed) == {"field-snapshot", "field-folder"} and shown["criteriaStored"] is True
    assert failed["field-snapshot"]["repair"] == "recreate-snapshot"
    assert "paste its text into Posting.md" in failed["field-snapshot"]["fix"]
    assert shown["missing"] == ["snapshot", "folder"]
    passed = [c["id"] for c in shown["criteria"] if c["status"] == "passed"]
    assert passed == ["field-company", "field-ticket", "ran"]
    assert next(c for c in shown["criteria"] if c["id"] == "field-ticket")["value"] == "#7"
    assert shown["definition"]["knowledge"].endswith("Contracts/C1 Application started.md")
    assert GREEN not in {shown["status"]}
