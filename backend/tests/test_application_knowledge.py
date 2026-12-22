"""The knowledge about applications: where an agent works in the vault, the lessons file, the
owner's comments next to an application, the learning agent and the move to the new layout."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from lifeos.agents.assistant_work import changed_since, git_changes
from lifeos.agents.claude_code import FILE_TOOLS, SubscriptionLimit
from lifeos.agents.comments import marker
from lifeos.core.db import Database
from lifeos.core.vault import FEEDBACK, Vault
from lifeos.modules.applications.knowledge import NEW_LESSONS, add_lessons
from lifeos.modules.applications.learning import (
    OPEN_FILE,
    SESSION_CV,
    SESSION_LETTER,
    Learned,
    Learning,
    front_matter,
    split_front,
)
from lifeos.modules.applications.profile import (
    APPLICATIONS_DIR,
    DRAFTS_DIR,
    KNOWLEDGE_DIR,
    LESSONS_FILE,
    MASTER_FILE,
    SENT_DIR,
    START_FILE,
    is_application_folder,
)
from lifeos.modules.applications.restructure import index_folders, restructure
from lifeos.modules.applications.service import (
    INDEX_FILE,
    Applications,
    comments_markdown,
    move_application,
    write_comments,
)
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room import access
from lifeos.modules.room.contracts import GREEN, QUALITY, RED, REPAIR_LEARN, RUNNING, TECHNICAL
from lifeos.modules.room.definitions import BlockDef, Definitions
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import RoomStore, Subject
from lifeos.modules.workspaces.rounds import FeedbackRounds

NAME = "2026-01-01 Beispiel AG – Tester"
DRAFT = f"{DRAFTS_DIR}/{NAME}"
SENT = f"{SENT_DIR}/{NAME}"
CAREER = "ready/knowledge/Career"


def block(stated: Any) -> BlockDef:
    return BlockDef("agent", "Agent", "process", raw={"access": stated})


def write(vault: Vault, rel: str, text: str = "x\n") -> Path:
    path = vault.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def read(vault: Vault, rel: str) -> str:
    return (vault.root / rel).read_text(encoding="utf-8")


@pytest.fixture
def vault(vault_root: Path) -> Vault:
    return Vault.open(vault_root)


# -- where an agent works: access ---------------------------------------------------------------

STATED = {
    "write": ["{application}/", "Career/Applications/Knowledge/Lessons.md"],
    "always": [
        {"path": "Career/Applications/START.md", "note": "where everything lies"},
        "Career/Applications/Knowledge/",
    ],
    "on_demand": [{"path": "Career/Applications/Sent/", "note": "what he sent"}],
}


def test_places_come_in_the_order_always_on_demand_write() -> None:
    found = access.places(block(STATED))
    assert [(p.mode, p.label) for p in found] == [
        ("always", "Career/Applications/START.md"),
        ("always", "Career/Applications/Knowledge/"),
        ("on_demand", "Career/Applications/Sent/"),
        ("write", "{application}/"),
        ("write", "Career/Applications/Knowledge/Lessons.md"),
    ]
    assert found[0].note == "where everything lies" and found[1].note == ""
    assert (found[0].folder, found[1].folder, found[3].pattern) == (False, True, True)
    assert found[1].path() == f"{KNOWLEDGE_DIR}"  # below the knowledge hub, no trailing slash
    assert found[3].path(DRAFT) == DRAFT and found[3].path() == "{application}"
    assert [p.label for p in access.places(block(STATED), "on_demand")] == [
        "Career/Applications/Sent/"
    ]


def test_places_that_leave_the_hub_or_say_nothing_are_left_out() -> None:
    stated = {"always": ["../secrets.md", "/etc/passwd", "", None, {"note": "no path"},
                         "Career/a/../../b.md", " Career/ok.md "],
              "write": "not a list"}  # fmt: skip
    assert [p.label for p in access.places(block(stated))] == ["Career/ok.md"]
    assert access.places(block("everything")) == [] and access.places(block(None)) == []
    assert access.places(None) == []


def test_entries_for_the_page_are_resolved_against_the_vault(vault: Vault) -> None:
    write(vault, START_FILE)
    for i in range(1, 12):
        write(vault, f"{KNOWLEDGE_DIR}/Rule {i:02d}.md")
    write(vault, f"{KNOWLEDGE_DIR}/applicant.md")
    write(vault, f"{KNOWLEDGE_DIR}/.hidden.md")
    write(vault, f"{KNOWLEDGE_DIR}/Old/Deep.md")
    write(vault, f"{KNOWLEDGE_DIR}/Archive/Deep.md")
    stated = {
        "always": [{"path": "Career/Applications/START.md", "note": "the entry page"},
                   "Career/Applications/Knowledge/", "Career/Applications/Knowledge",
                   "Career/Applications/Missing.md", "Career/Applications/Sent/"],
        "write": ["{application}/Learned.md"],
    }  # fmt: skip
    file, folder, unmarked, missing, absent, pattern = access.entries_json(block(stated), vault)
    assert file == {
        "mode": "always", "label": "Career/Applications/START.md", "path": START_FILE,
        "kind": "file", "exists": True, "knowledge": "Career/Applications/START.md",
        "children": [], "more": 0, "note": "the entry page",
    }  # fmt: skip
    assert (folder["kind"], folder["exists"], folder["path"]) == ("folder", True, KNOWLEDGE_DIR)
    assert folder["knowledge"] == "Career/Applications/Knowledge"
    names = [c["name"] for c in folder["children"]]
    # folders first, then files, by name without regard to case; hidden files are not shown
    assert names[:4] == ["Archive", "Old", "applicant.md", "Rule 01.md"]
    assert len(names) == access.CHILDREN == 12 and folder["more"] == 2
    assert folder["children"][0] == {
        "name": "Archive", "kind": "folder", "knowledge": "Career/Applications/Knowledge/Archive",
    }  # fmt: skip
    assert folder["children"][2]["kind"] == "file"
    # a folder is shown as one even when the block states it without the slash
    assert (unmarked["kind"], unmarked["more"]) == ("folder", 2)
    assert missing["kind"] == "file" and absent["kind"] == "folder"
    for gone in (missing, absent, pattern):
        assert (gone["exists"], gone["knowledge"], gone["children"]) == (False, None, [])
    assert (pattern["mode"], pattern["kind"]) == ("write", "pattern")
    assert pattern["path"] == "{application}/Learned.md"
    # without a vault (the starter version) nothing is resolved
    assert not any(e["exists"] for e in access.entries_json(block(stated), None))


def test_knowledge_text_is_every_markdown_file_the_block_always_reads(vault: Vault) -> None:
    write(vault, START_FILE, "# Start\n\n")
    write(vault, f"{KNOWLEDGE_DIR}/Lessons.md", "- Kein Konjunktiv.\n")
    write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Sucht KI-Rollen.\n")
    write(vault, f"{KNOWLEDGE_DIR}/notes.txt", "not Markdown\n")
    write(vault, f"{KNOWLEDGE_DIR}/Old/Deep.md", "one level only\n")
    write(vault, MASTER_FILE, "positions: []\n")
    write(vault, f"{SENT}/Anschreiben.md", "a sent letter\n")
    stated = {
        "always": ["Career/Applications/START.md", "Career/Applications/Knowledge/",
                   "Career/Applications/Knowledge/Lessons.md", "Career/Applications/Master/cv.yaml",
                   "Career/Applications/Nothing.md", "{application}/"],
        "on_demand": ["Career/Applications/Sent/"],
    }  # fmt: skip
    files = access.knowledge_files(vault, block(stated))
    assert files == [START_FILE, f"{KNOWLEDGE_DIR}/Applicant.md", f"{KNOWLEDGE_DIR}/Lessons.md"]
    text = access.knowledge_text(vault, block(stated))
    assert text == (
        f'<file path="{START_FILE}">\n# Start\n</file>\n\n'
        f'<file path="{KNOWLEDGE_DIR}/Applicant.md">\nSucht KI-Rollen.\n</file>\n\n'
        f'<file path="{KNOWLEDGE_DIR}/Lessons.md">\n- Kein Konjunktiv.\n</file>'
    )
    assert access.knowledge_text(vault, block({"on_demand": ["Career/Applications/Sent/"]})) == (
        "(none)"
    )
    assert access.knowledge_text(vault, None) == "(none)"


def test_places_text_says_where_to_look_and_what_to_change() -> None:
    stated = block(STATED)
    assert access.places_text(stated, DRAFT) == (
        "Paths are relative to the vault root, your working directory.\n"
        f"- read when it helps: `{SENT_DIR}` – what he sent\n"
        f"- yours to change: `{DRAFT}`\n"
        f"- yours to change: `{LESSONS_FILE}`"
    )
    without = access.places_text(stated, tools=False)
    assert without.startswith("This run has no file tools: you cannot open these places now.\n")
    assert "- yours to change: `{application}`" in without  # no application: the pattern stays
    assert access.places_text(block({"always": ["Career/x.md"]})) == "(none)"
    assert access.places_text(None, DRAFT) == "(none)"


def test_may_write_only_inside_the_places_a_block_may_change() -> None:
    stated = block({
        "always": ["Career/Applications/Master/"],
        "write": ["Career/Applications/Knowledge/", "Career/Applications/START.md",
                  "{application}/Learned.md", "{application}/notes/"],
    })  # fmt: skip
    # a folder: everything inside, at any depth, and the folder itself
    assert access.may_write(stated, f"{KNOWLEDGE_DIR}/Lessons.md")
    assert access.may_write(stated, f"{KNOWLEDGE_DIR}/Old/Deep.md")
    assert access.may_write(stated, KNOWLEDGE_DIR)
    assert not access.may_write(stated, f"{KNOWLEDGE_DIR} old/Lessons.md")  # only a name alike
    # a single file: that file and nothing next to it
    assert access.may_write(stated, START_FILE)
    assert not access.may_write(stated, f"{START_FILE}/x.md")
    assert not access.may_write(stated, f"{APPLICATIONS_DIR}/OTHER.md")
    assert not access.may_write(stated, MASTER_FILE)  # read is not write
    # a pattern counts for the application of the run only
    assert access.may_write(stated, f"{SENT}/Learned.md", SENT)
    assert access.may_write(stated, f"{SENT}/notes/a.md", SENT)
    assert not access.may_write(stated, f"{SENT}/Anschreiben.md", SENT)
    assert not access.may_write(stated, f"{SENT}/Learned.md", DRAFT)
    assert not access.may_write(stated, f"{SENT}/Learned.md")
    assert not access.may_write(stated, "{application}/Learned.md")
    assert not access.may_write(None, START_FILE)


def test_the_starter_blocks_state_what_the_code_relies_on() -> None:
    d = Definitions()
    writer, learning = d.block("writer"), d.block("learning")
    assert access.may_write(writer, f"{DRAFT}/Lebenslauf.md", DRAFT)
    assert access.may_write(writer, LESSONS_FILE) and access.may_write(writer, MASTER_FILE)
    assert not access.may_write(writer, f"{KNOWLEDGE_DIR}/Applicant.md")
    assert access.may_write(learning, f"{KNOWLEDGE_DIR}/Applicant.md")
    assert access.may_write(learning, START_FILE)
    assert access.may_write(learning, f"{SENT}/Learned.md", SENT)
    assert not access.may_write(learning, f"{SENT}/Anschreiben.md", SENT)
    assert not access.may_write(learning, MASTER_FILE)
    assert not access.may_write(learning, f"{SENT_DIR}/Other AG/Learned.md", SENT)


def test_an_application_folder_lies_one_level_below_a_stage() -> None:
    assert is_application_folder(DRAFT) and is_application_folder(f"/{SENT}/")
    assert is_application_folder(f"{APPLICATIONS_DIR}/Archive/{NAME}")
    for other in (f"{APPLICATIONS_DIR}/{NAME}", DRAFTS_DIR, f"{DRAFT}/deeper",
                  f"{KNOWLEDGE_DIR}/Lessons.md", f"{APPLICATIONS_DIR}/Master/cv.yaml"):  # fmt: skip
        assert not is_application_folder(other), other


# -- the lessons file ---------------------------------------------------------------------------

LESSONS = f"""# Lessons

Intro.

{NEW_LESSONS}

(leer)

## Anschreiben

- Kein Konjunktiv im Schlusssatz.
"""


def test_a_lesson_is_appended_under_the_heading_for_new_ones(vault: Vault) -> None:
    write(vault, LESSONS_FILE, LESSONS)
    assert add_lessons(vault, [("Nie ein\n Gehalt   nennen.", "board#1 · comment 2"),
                               ("  ", "board#1 · comment 3")]) == [LESSONS_FILE]  # fmt: skip
    assert read(vault, LESSONS_FILE) == LESSONS.replace(
        "(leer)", "- Nie ein Gehalt nennen. (Herkunft: board#1 · comment 2)"
    )  # the placeholder goes, the later section stays where it is
    # a second lesson follows the first; one that is there word for word is not added again
    again = [("Nie ein Gehalt nennen.", "board#9 · comment 1"), ("Firma konkret nennen.", "b#9")]
    assert add_lessons(vault, again) == [LESSONS_FILE]
    text = read(vault, LESSONS_FILE)
    waiting = text.split(NEW_LESSONS)[1].split("\n## ")[0].strip().splitlines()
    assert waiting == ["- Nie ein Gehalt nennen. (Herkunft: board#1 · comment 2)",
                       "- Firma konkret nennen. (Herkunft: b#9)"]  # fmt: skip
    assert text.endswith("## Anschreiben\n\n- Kein Konjunktiv im Schlusssatz.\n")
    assert add_lessons(vault, again) == [] and read(vault, LESSONS_FILE) == text
    # what the knowledge says already, in any section, is not noted again
    assert add_lessons(vault, [("Kein Konjunktiv im Schlusssatz.", "b#9")]) == []
    assert add_lessons(vault, []) == [] and add_lessons(vault, [("", "b#9")]) == []


def test_the_heading_and_the_file_are_created_when_missing(vault: Vault) -> None:
    assert not (vault.root / LESSONS_FILE).exists()
    assert add_lessons(vault, [("Firma konkret nennen.", "b#1")]) == [LESSONS_FILE]
    assert read(vault, LESSONS_FILE) == (
        f"# Lessons\n\n{NEW_LESSONS}\n\n- Firma konkret nennen. (Herkunft: b#1)\n"
    )
    write(vault, LESSONS_FILE, "# Lessons\n\n## Lebenslauf\n\n- Zwei Seiten.\n")
    add_lessons(vault, [("Firma konkret nennen.", "b#1")])
    assert read(vault, LESSONS_FILE) == (
        "# Lessons\n\n## Lebenslauf\n\n- Zwei Seiten.\n\n"
        f"{NEW_LESSONS}\n\n- Firma konkret nennen. (Herkunft: b#1)\n"
    )


# -- an application folder: moving it, the owner's comments -------------------------------------

PACKAGE = {"title": "Beispiel AG", "documents": [
    {"label": "Anschreiben", "source": "Anschreiben.md",
     "view": {"type": "pdf-generated", "generator": "application-letter", "input": "draft.json"}},
    {"label": "Lebenslauf", "source": "Lebenslauf.md",
     "view": {"type": "pdf-generated", "generator": "application-cv", "input": "draft.json"}},
]}  # fmt: skip


def application(vault: Vault, folder: str, comment: str = "") -> str:
    """An application folder with a review package; ``comment``: a sealed round on the letter.
    Returns the id of that round."""
    write(vault, f"{folder}/Application.md", "# Application\n\n## History\n\n- new\n")
    write(
        vault, f"{folder}/Anschreiben.md", "Sehr geehrte Damen und Herren,\n\nich bewerbe mich.\n"
    )
    write(vault, f"{folder}/Lebenslauf.md", "# Lebenslauf\n")
    write(vault, f"{folder}/review.yaml", yaml.safe_dump(PACKAGE))
    if not comment:
        return ""
    rounds = FeedbackRounds(vault)
    source = f"{folder}/Anschreiben.md"
    rid = rounds.start(source)["round"]
    rounds.add_item(source, rid, start_line=3, end_line=3, scope="blocks", feedback=comment)
    rounds.seal(source, rid)
    return rid


def test_the_feedback_rounds_move_with_the_application(vault: Vault) -> None:
    rid = application(vault, DRAFT, "Zu\nallgemein.")
    paths = move_application(vault, DRAFT, SENT)
    assert paths == [DRAFT, SENT, f"{FEEDBACK}/{DRAFT}", f"{FEEDBACK}/{SENT}"]
    assert not (vault.root / DRAFT).exists() and not (vault.root / FEEDBACK / DRAFT).exists()
    assert read(vault, f"{SENT}/Lebenslauf.md") == "# Lebenslauf\n"
    sealed = FeedbackRounds(vault).sealed(f"{SENT}/Anschreiben.md", rid)
    assert [i.feedback for i in sealed.items] == ["Zu\nallgemein."]
    # an application nobody commented on has no rounds to move
    other = f"{DRAFTS_DIR}/2026-02-02 Muster GmbH – Analyst"
    application(vault, other)
    target = other.replace(DRAFTS_DIR, f"{APPLICATIONS_DIR}/Archive")
    assert move_application(vault, other, target) == [other, target]
    assert (vault.root / target / "Application.md").is_file()


def test_comments_file_holds_the_ticket_comments_and_the_sealed_rounds(vault: Vault) -> None:
    application(vault, DRAFT, "Zu\nallgemein.")
    text = comments_markdown(vault, DRAFT, ["Betone  SQL\nstärker.", "  ", "Kürzer."])
    assert text.startswith("# The owner's review comments\n\nEvery comment of the owner")
    assert "## On the ticket\n\n1. Betone SQL stärker.\n2. Kürzer.\n\n## Anschreiben\n\n" in text
    assert "### Round of 20" in text and "“ich bewerbe mich.” → Zu allgemein." in text
    assert "## Lebenslauf" not in text and text.endswith("Zu allgemein.\n")
    assert write_comments(vault, DRAFT, ["Betone SQL stärker."]) == [f"{DRAFT}/Comments.md"]
    first = read(vault, f"{DRAFT}/Comments.md")
    assert "1. Betone SQL stärker.\n\n## Anschreiben" in first and "Kürzer" not in first
    # the ticket is not at hand (None): its section stays as the file holds it
    assert write_comments(vault, DRAFT) == [f"{DRAFT}/Comments.md"]
    assert read(vault, f"{DRAFT}/Comments.md") == first
    assert comments_markdown(vault, DRAFT, None) == first
    # an empty list says: there is nothing on the ticket
    assert "## On the ticket" not in comments_markdown(vault, DRAFT, [])


def test_without_a_comment_no_comments_file_is_written(vault: Vault) -> None:
    application(vault, DRAFT)
    assert comments_markdown(vault, DRAFT) == "" and write_comments(vault, DRAFT, []) == []
    assert not (vault.root / DRAFT / "Comments.md").exists()
    # only the ticket: no review package is needed for that
    bare = f"{DRAFTS_DIR}/2026-02-02 Muster GmbH – Analyst"
    (vault.root / bare).mkdir(parents=True)
    assert write_comments(vault, bare, ["Kürzer."]) == [f"{bare}/Comments.md"]
    assert read(vault, f"{bare}/Comments.md").endswith("## On the ticket\n\n1. Kürzer.\n")


# -- the learning agent -------------------------------------------------------------------------

TOUCH = Callable[[Path], Any]
ANSWER: dict[str, Any] = {
    "summary": "Der Einstieg war zu allgemein.",
    "lessons": [
        {"lesson": "Der erste Satz nennt die Firma.", "scope": "general",
         "source": "owner-words", "quote": "Firma zuerst nennen.",
         "evidence": "Kommentar zur Einleitung", "where": "Knowledge/Lessons.md, Anschreiben"},
        {"lesson": "Hier ohne Gehaltsangabe.", "scope": "here", "evidence": "Inserat",
         "where": ""},
    ],
    "reworked": ["Lessons.md: zwei Regeln zusammengelegt"],
    "master_cv": ["Die Stelle bei der Beispiel AG endete 2025."],
    "open": ["Gilt die Regel auch für Initiativbewerbungen?"],
}  # fmt: skip


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    return done.stdout.decode("utf-8")


class FakeClaude:
    """Stands in for Claude Code: ``touch`` changes files in the vault as the agent's tools
    would, then the scripted answer is returned. Every file ``touch`` changed is reported as
    a use of the Write tool; ``meanwhile`` changes files as another process would."""

    def __init__(self, touch: TOUCH, structured: Any = None, error: Exception | None = None,
                 meanwhile: TOUCH | None = None):  # fmt: skip
        self.touch, self.structured, self.error = touch, structured, error
        self.meanwhile = meanwhile
        self.seconds: list[int] = []
        self.calls: list[dict[str, Any]] = []

    def __call__(self, seconds: int) -> FakeClaude:
        self.seconds.append(seconds)
        return self

    def call(self, **kw: Any) -> Any:
        self.calls.append(kw)
        root: Path = kw["workdir"]
        before = git_changes(root)
        self.touch(root)
        uses = [{"name": "Write", "input": {"file_path": str(root / rel)}}
                for rel in changed_since(before, git_changes(root))]  # fmt: skip
        if self.meanwhile is not None:
            self.meanwhile(root)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(structured=self.structured, tokens=1234, tool_uses=uses)


class School:
    """A vault under git with one sent application whose learning (C5) is due."""

    def __init__(self, vault: Vault, folder: str = SENT) -> None:
        self.vault, self.root, self.folder = vault, vault.root, folder
        write(vault, ".gitignore", "/.lifeos/\n")
        write(vault, START_FILE, "# Start\n")
        write(vault, LESSONS_FILE, LESSONS)
        write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Sucht KI-Rollen.\n")
        write(vault, MASTER_FILE, "positions: []\n")
        application(vault, folder, "Zu allgemein.")
        write_comments(vault, folder, ["Firma zuerst nennen."])
        entry = {"folder": folder, "company": "Beispiel AG", "title": "Tester",
                 "issue_id": "I7", "issue_url": "https://example.test/issues/7"}  # fmt: skip
        write(vault, INDEX_FILE, json.dumps({"7": entry}))
        git(self.root, "init", "--quiet")
        for key, value in (("user.name", "Test"), ("user.email", "test@example.test"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):  # fmt: skip
            git(self.root, "config", key, value)
        git(self.root, "add", "-A")
        git(self.root, "commit", "--quiet", "-m", "start")
        self.room = Room(RoomStore(Database.for_vault(vault)))
        self.room.subject(Subject(7, "applications", "Beispiel AG", "Tester", folder))
        self.ticket = {"number": 7, "url": "https://example.test/issues/7", "status": "Sent"}
        self.room.learn_due(7, {"application": folder, "ticket": self.ticket})
        self.commits: list[tuple[list[str], str]] = []
        self.comments: list[tuple[str, str]] = []

    def run(self, claude: FakeClaude) -> list[str]:
        applications = Applications(self.vault, JobStore(self.vault), None, None, None)
        learning = Learning(
            self.vault, self.room, applications, claude,  # type: ignore[arg-type]
            commit=lambda paths, message: self.commits.append((paths, message)),
            comment=lambda issue, body: self.comments.append((issue, body)),
        )  # fmt: skip
        return learning.run_due()

    def changes(self) -> list[str]:
        """What differs from the last commit, as git sees it."""
        lines = git(self.root, "-c", "core.quotepath=false", "status", "--porcelain",
                    "--untracked-files=all").splitlines()  # fmt: skip
        return sorted(line[3:].strip('"') for line in lines)

    @property
    def closed(self) -> str | None:
        subject = self.room.store.subject(7)
        assert subject is not None
        return subject.closed


@pytest.fixture
def school(vault: Vault) -> School:
    return School(vault)


def test_the_learning_agent_reworks_the_knowledge_and_closes_the_application(
    school: School,
) -> None:
    vault = school.vault
    reworked = LESSONS.replace("(leer)\n\n", "").replace(
        "- Kein Konjunktiv", "- Der erste Satz nennt die Firma.\n- Kein Konjunktiv"
    )

    def touch(root: Path) -> None:
        write(vault, LESSONS_FILE, reworked)  # its place: a tracked file
        write(vault, f"{KNOWLEDGE_DIR}/Passages.md", "> Ich bewerbe mich.\n")  # a new one
        write(vault, START_FILE, "# Start\n\nPassages.md: approved passages.\n")
        write(vault, MASTER_FILE, "positions: [invented]\n")  # not its place
        write(vault, f"{SENT}/Anschreiben.md", "rewritten after sending\n")  # frozen
        write(vault, f"{SENT}/Notes of the agent.md", "scratch\n")  # only Learned.md is its own
        write(vault, "ready/knowledge/Kosten.md", "# Kosten\n\nchanged\n")  # far away

    claude = FakeClaude(touch, ANSWER)
    events = school.run(claude)
    assert events == ["#7 learning: 2 lesson(s), 3 knowledge file(s) changed; C5 is green"]

    # what the agent was given
    assert claude.seconds == [3600]
    [call] = claude.calls
    assert call["tools"] == FILE_TOOLS and call["workdir"] == school.root
    assert (call["model"], call["effort"], call["max_turns"]) == ("claude-opus-5-5", "high", 200)
    assert call["schema"] == Learned.model_json_schema()
    system = call["system"]
    assert f"sent the application in `{SENT}`" in system
    assert f'<file path="{LESSONS_FILE}">\n# Lessons' in system and "Sucht KI-Rollen." in system
    assert f"- yours to change: `{KNOWLEDGE_DIR}`" in system
    assert f"- yours to change: `{SENT}/Learned.md`" in system
    assert "{knowledge}" not in system and "{places}" not in system
    assert call["prompt"].startswith(f"Learn from the sent application in `{SENT}`.")
    assert "`Anschreiben.md`, `Application.md`, `Comments.md`" in call["prompt"]

    # its places keep the changes; everything else is as it was committed
    changed = [f"{KNOWLEDGE_DIR}/Lessons.md", f"{KNOWLEDGE_DIR}/Passages.md", START_FILE]
    refused = [MASTER_FILE, f"{SENT}/Anschreiben.md", f"{SENT}/Notes of the agent.md",
               "ready/knowledge/Kosten.md"]  # fmt: skip
    assert read(vault, LESSONS_FILE) == reworked
    assert read(vault, MASTER_FILE) == "positions: []\n"
    assert read(vault, f"{SENT}/Anschreiben.md").startswith("Sehr geehrte")
    assert not (school.root / SENT / "Notes of the agent.md").exists()
    assert "changed" not in read(vault, "ready/knowledge/Kosten.md")
    assert school.changes() == sorted([*changed, f"{SENT}/Learned.md", OPEN_FILE])

    # the report next to the application
    head, report = split_front(read(vault, f"{SENT}/Learned.md"))
    assert head["by"] == "agent" and head["mode"] == "rework" and head["at"]
    assert report.startswith(f"# Learned from {NAME}\n\nDer Einstieg war zu allgemein.\n")
    general = (
        "- **every application:** Der erste Satz nennt die Firma. → "
        "`Knowledge/Lessons.md, Anschreiben`\n  - Source: his words: “Firma zuerst nennen.”\n"
        "  - Evidence: Kommentar zur Einleitung"
    )
    assert general in report
    assert ("- **only this application:** Hier ohne Gehaltsangabe.\n"
            "  - Source: a conclusion, not his word\n  - Evidence: Inserat") in report  # fmt: skip
    # what only the owner can answer waits for the next session
    assert read(vault, OPEN_FILE).endswith(
        f"## For the owner\n\n- ({NAME}) Gilt die Regel auch für Initiativbewerbungen?\n\n"
        "## About the writing\n"
    )
    assert "## Knowledge reworked\n\n- Lessons.md: zwei Regeln zusammengelegt" in report
    assert "## Files changed\n\n" + "\n".join(f"- `{c}`" for c in changed) in report
    assert "## For the master CV (not changed by the agent)\n\n- Die Stelle bei" in report
    assert "## For the owner to decide\n\n- Gilt die Regel" in report
    taken_back = "\n".join(f"- `{r}`" for r in sorted(refused))
    assert f"## Changes outside the agent's places, taken back\n\n{taken_back}\n" in report

    # one commit of exactly its changes and the report
    [(paths, message)] = school.commits
    assert paths == [*changed, f"{SENT}/Learned.md", OPEN_FILE]
    assert message == (
        f"agent(application-learning): learned from {NAME}\n\nDer Einstieg war zu allgemein.\n"
    )

    # C5 is green, which ends the application
    state = school.room.current("C5", 7)
    assert state.status == GREEN and state.fields["application"] == SENT
    assert state.fields["learned"]["path"] == f"{SENT}/Learned.md"
    assert len(state.fields["learned"]["rev"]) == 12
    assert state.fields["knowledge"] == changed and state.fields["refused"] == sorted(refused)
    assert (state.fields["lessons"], state.fields["tokens"]) == (2, 1234)
    assert state.fields["ticket"] == school.ticket
    assert school.closed is not None and school.room.learning_due() == []

    # the owner reads it on the ticket
    [(issue, body)] = school.comments
    assert issue == "I7" and "**Learned from this application**" in body
    assert "- Der erste Satz nennt die Firma. (`Knowledge/Lessons.md, Anschreiben`)" in body
    assert "**Kept for this application only**\n- Hier ohne Gehaltsangabe." in body
    assert "**For the master CV (please confirm)**\n- Die Stelle bei" in body
    assert f"Taken back (outside my places): `{MASTER_FILE}`" in body
    assert f"Full report: `{SENT}/Learned.md`." in body
    assert body.endswith(marker("application-learning"))

    assert school.run(FakeClaude(touch, ANSWER)) == []  # nothing waits any more


def test_an_answer_that_does_not_fit_undoes_every_change_and_c5_is_red(school: School) -> None:
    vault = school.vault

    def touch(root: Path) -> None:
        write(vault, LESSONS_FILE, "# Lessons\n\nhalf a rework\n")
        write(vault, f"{KNOWLEDGE_DIR}/Passages.md", "> Ich bewerbe mich.\n")
        write(vault, MASTER_FILE, "positions: [invented]\n")

    claude = FakeClaude(touch, {"summary": "Der Einstieg war zu allgemein."})  # no lessons
    [event] = school.run(claude)
    assert event.startswith("#7 learning failed: RuntimeError: the answer did not match the "
                            "expected format: ")  # fmt: skip
    assert " failed: " in event and "lessons" in event  # what the worker job looks for
    # without a report nobody could follow the changes: none is kept
    assert read(vault, LESSONS_FILE) == LESSONS
    assert not (school.root / KNOWLEDGE_DIR / "Passages.md").exists()
    assert read(vault, MASTER_FILE) == "positions: []\n"
    assert not (school.root / SENT / "Learned.md").exists()
    assert school.changes() == [] and school.commits == [] and school.comments == []
    state = school.room.current("C5", 7)
    assert (state.status, state.fault, state.repair) == (RED, TECHNICAL, REPAIR_LEARN)
    assert "did not match the expected format" in state.error
    assert state.fields["application"] == SENT  # the order stays readable
    assert school.closed is None
    assert school.room.learning_due() == []  # red waits for "Run the learning again"

    # the repair makes it due again, and a valid answer then turns it green
    school.room.learn_due(7, {"application": SENT, "ticket": school.ticket})
    [event] = school.run(FakeClaude(lambda root: None, ANSWER))
    assert event == "#7 learning: 2 lesson(s), 0 knowledge file(s) changed; C5 is green"
    assert [s.status for s in school.room.store.history("C5", 7)] == [RUNNING, RED, RUNNING, GREEN]
    assert "## Files changed" not in read(vault, f"{SENT}/Learned.md")
    assert school.commits[0][0] == [f"{SENT}/Learned.md", OPEN_FILE]


def test_what_a_broken_run_left_in_the_knowledge_is_gone_before_the_next_one(
    school: School,
) -> None:
    vault = school.vault
    # a run that was cut off: half a rework, never committed
    write(vault, LESSONS_FILE, "# Lessons\n\nhalf a rework\n")
    write(vault, f"{KNOWLEDGE_DIR}/Half.md", "begun\n")
    write(vault, START_FILE, "# Start\n\nhalf\n")
    # not the agent's places: somebody else's work in progress stays
    write(vault, MASTER_FILE, "positions: [edited by the owner]\n")
    write(vault, f"{DRAFT}/Anschreiben.md", "a draft in work\n")
    seen: dict[str, Any] = {}

    def touch(root: Path) -> None:
        seen["lessons"] = read(vault, LESSONS_FILE)
        seen["start"] = read(vault, START_FILE)
        seen["half"] = (root / KNOWLEDGE_DIR / "Half.md").exists()
        write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Sucht KI-Rollen in Graz.\n")

    claude = FakeClaude(touch, ANSWER)
    [event] = school.run(claude)
    assert event == "#7 learning: 2 lesson(s), 1 knowledge file(s) changed; C5 is green"
    # the agent started from the committed knowledge
    assert seen == {"lessons": LESSONS, "start": "# Start\n", "half": False}
    assert f'<file path="{LESSONS_FILE}">\n# Lessons\n\nIntro.' in claude.calls[0]["system"]
    assert "half a rework" not in claude.calls[0]["system"]
    assert read(vault, LESSONS_FILE) == LESSONS and read(vault, START_FILE) == "# Start\n"
    assert not (school.root / KNOWLEDGE_DIR / "Half.md").exists()
    # what lay outside its places before the run is neither taken back nor committed
    assert read(vault, MASTER_FILE) == "positions: [edited by the owner]\n"
    assert read(vault, f"{DRAFT}/Anschreiben.md") == "a draft in work\n"
    assert school.commits[0][0] == [f"{KNOWLEDGE_DIR}/Applicant.md", f"{SENT}/Learned.md",
                                    OPEN_FILE]  # fmt: skip
    assert school.room.current("C5", 7).fields["refused"] is None


def test_what_another_process_wrote_during_the_run_is_left_alone(school: School) -> None:
    vault = school.vault

    def touch(root: Path) -> None:
        write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Sucht KI-Rollen in Graz.\n")

    def meanwhile(root: Path) -> None:  # a new application was started, a draft was edited
        write(vault, f"{DRAFT}/Anschreiben.md", "a draft in work\n")
        write(vault, MASTER_FILE, "positions: [edited by the owner]\n")

    [event] = school.run(FakeClaude(touch, ANSWER, meanwhile=meanwhile))
    assert event == "#7 learning: 2 lesson(s), 1 knowledge file(s) changed; C5 is green"
    assert read(vault, f"{DRAFT}/Anschreiben.md") == "a draft in work\n"
    assert read(vault, MASTER_FILE) == "positions: [edited by the owner]\n"
    assert school.commits[0][0] == [f"{KNOWLEDGE_DIR}/Applicant.md", f"{SENT}/Learned.md",
                                    OPEN_FILE]  # fmt: skip
    assert school.room.current("C5", 7).fields["refused"] is None


def test_a_usage_limit_leaves_nothing_behind_and_the_learning_keeps_waiting(
    school: School,
) -> None:
    def touch(root: Path) -> None:
        write(school.vault, LESSONS_FILE, "# Lessons\n\nhalf a rework\n")
        write(school.vault, f"{KNOWLEDGE_DIR}/Half.md", "begun\n")

    claude = FakeClaude(touch, error=SubscriptionLimit("usage limit reached, resets 14:00"))
    assert school.run(claude) == ["#7 learning: waiting: usage limit reached, resets 14:00"]
    assert school.changes() == [] and school.commits == [] and school.comments == []
    assert school.room.current("C5", 7).status == RUNNING and school.closed is None
    assert [s.ticket for s in school.room.learning_due()] == [7]  # the next round tries again


def test_an_application_that_is_not_in_sent_is_not_learned_from(vault: Vault) -> None:
    school = School(vault, folder=DRAFT)
    claude = FakeClaude(lambda root: None, ANSWER)
    assert school.run(claude) == ["#7 learning: no sent application to learn from"]
    assert claude.calls == [] and school.commits == [] and school.comments == []
    state = school.room.current("C5", 7)
    assert (state.status, state.fault) == (RED, QUALITY)
    assert state.reason == "no sent application to learn from" and school.closed is None


def test_the_oldest_waiting_application_is_taken_first(school: School) -> None:
    other = f"{SENT_DIR}/2026-02-02 Muster GmbH – Analyst"
    application(school.vault, other)
    index = json.loads(read(school.vault, INDEX_FILE))
    index["8"] = {"folder": other, "company": "Muster GmbH", "title": "Analyst"}
    write(school.vault, INDEX_FILE, json.dumps(index))
    git(school.root, "add", "-A")
    git(school.root, "commit", "--quiet", "-m", "second")
    school.room.subject(Subject(8, "applications", "Muster GmbH", "Analyst", other))
    school.room.learn_due(8, {"application": other, "ticket": {"number": 8, "status": "Sent"}})
    assert [s.ticket for s in school.room.learning_due()] == [7, 8]
    claude = FakeClaude(lambda root: None, ANSWER)
    assert school.run(claude)[0].startswith("#7 learning: ")  # one application per round
    assert school.run(claude)[0].startswith("#8 learning: ")
    assert school.comments[1:] == [] and len(school.comments) == 1  # #8 has no issue id stored
    assert school.run(claude) == []


# -- the move to the layout of 2026-12-10 -------------------------------------------------------

OLD_SENT = f"{APPLICATIONS_DIR}/2026-01-01 Beispiel AG – Tester"
OLD_DRAFT = f"{APPLICATIONS_DIR}/2026-02-02 Muster GmbH – Analyst"
EARLIER = "2025-05-05 Vorbild KG – Entwickler"  # sent before there were folders: examples only


def old_layout(vault: Vault) -> str:
    """A vault as it lay before; returns the id of the feedback round on the sent letter."""
    rid = application(vault, OLD_SENT, "Zu allgemein.")
    write(vault, f"{OLD_SENT}/sent.yaml", "sent: 2026-01-03\ncompany: Beispiel AG\n")
    application(vault, OLD_DRAFT)
    application(vault, f"{APPLICATIONS_DIR}/Archive/2025-01-01 Fern AG – Admin")
    write(vault, f"{CAREER}/CV/cv.yaml", "positions: []\n")
    write(vault, f"{CAREER}/CV/personal.yaml", "name: Erika Muster\n")
    write(vault, f"{CAREER}/CV/portrait.jpg", "jpg")
    examples = f"{APPLICATIONS_DIR}/Examples"
    write(vault, f"{examples}/{NAME}.md", "a copy of the sent letter\n")
    write(vault, f"{examples}/CV/{NAME}.md", "a copy of the sent CV\n")
    write(vault, f"{examples}/{EARLIER}.md", "an earlier letter\n")
    write(vault, f"{examples}/CV/{EARLIER}.md", "an earlier CV\n")
    write(vault, f"{examples}/README.txt", "not an example\n")
    write(vault, f"{CAREER}/Application-Guide.md", "# Guide\n")
    index = {"1": {"folder": OLD_SENT}, "2": {"folder": OLD_DRAFT},
             "3": {"folder": f"{APPLICATIONS_DIR}/2024-01-01 Weg GmbH – Niemand"},
             "4": {"folder": f"{APPLICATIONS_DIR}/Archive/2025-01-01 Fern AG – Admin"}}  # fmt: skip
    write(vault, INDEX_FILE, json.dumps(index))
    return rid


def tree(vault: Vault) -> dict[str, str]:
    return {p.relative_to(vault.root).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(vault.root.rglob("*")) if p.is_file()}  # fmt: skip


def test_restructure_moves_the_old_layout_into_place(vault: Vault) -> None:
    rid = old_layout(vault)
    write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Sucht KI-Rollen.\n")  # the guide's new home
    moved = dict(restructure(vault))
    sent, draft = f"{SENT_DIR}/{NAME}", f"{DRAFTS_DIR}/2026-02-02 Muster GmbH – Analyst"
    master = f"{APPLICATIONS_DIR}/Master"

    # application folders: by whether they were sent
    assert moved[OLD_SENT] == sent and moved[OLD_DRAFT] == draft
    assert read(vault, f"{sent}/sent.yaml").startswith("sent: 2026-01-03")
    assert (vault.root / draft / "Application.md").is_file()
    assert not (vault.root / OLD_SENT).exists() and not (vault.root / OLD_DRAFT).exists()
    assert (vault.root / APPLICATIONS_DIR / "Archive/2025-01-01 Fern AG – Admin").is_dir()
    assert not (vault.root / DRAFTS_DIR / "Archive").exists()  # a stage is not an application
    # the feedback rounds moved along, and the comments are readable next to the documents
    assert FeedbackRounds(vault).sealed(f"{sent}/Anschreiben.md", rid).items
    assert not (vault.root / FEEDBACK / OLD_SENT).exists()
    assert "## Anschreiben" in read(vault, f"{sent}/Comments.md")
    assert "→ Zu allgemein." in read(vault, f"{sent}/Comments.md")
    assert not (vault.root / draft / "Comments.md").exists()  # nobody commented there

    # the master CV and what lay next to it
    assert moved[f"{CAREER}/CV/cv.yaml"] == f"{master}/cv.yaml" == MASTER_FILE
    assert read(vault, f"{master}/personal.yaml") == "name: Erika Muster\n"
    assert (vault.root / master / "portrait.jpg").is_file()
    assert not (vault.root / CAREER / "CV").exists()

    # the examples: a sent application without a folder gets one, the copies of the others go
    examples = f"{APPLICATIONS_DIR}/Examples"
    assert moved[f"{examples}/{EARLIER}.md"] == f"{SENT_DIR}/{EARLIER}/Anschreiben.md"
    assert moved[f"{examples}/CV/{EARLIER}.md"] == f"{SENT_DIR}/{EARLIER}/Lebenslauf.md"
    assert read(vault, f"{SENT_DIR}/{EARLIER}/Anschreiben.md") == "an earlier letter\n"
    assert read(vault, f"{SENT_DIR}/{EARLIER}/Lebenslauf.md") == "an earlier CV\n"
    assert moved[f"{examples}/{NAME}.md"] == "" and moved[f"{examples}/CV/{NAME}.md"] == ""
    assert read(vault, f"{sent}/Anschreiben.md").startswith("Sehr geehrte")  # not the copy
    assert moved[examples] == "" and not (vault.root / examples).exists()

    # the guide went into the knowledge folder before: its file goes
    assert moved[f"{CAREER}/Application-Guide.md"] == ""
    assert not (vault.root / CAREER / "Application-Guide.md").exists()

    # the index says where each ticket's folder lies now
    assert index_folders(vault) == {
        1: sent, 2: draft, 3: f"{APPLICATIONS_DIR}/2024-01-01 Weg GmbH – Niemand",
        4: f"{APPLICATIONS_DIR}/Archive/2025-01-01 Fern AG – Admin",
    }  # fmt: skip
    for folder in (sent, draft, f"{SENT_DIR}/{EARLIER}"):
        assert is_application_folder(folder)

    # safe to run again: nothing moves, nothing changes
    before = tree(vault)
    assert restructure(vault) == [] and tree(vault) == before


def test_restructure_keeps_the_guide_until_the_knowledge_folder_is_there(vault: Vault) -> None:
    old_layout(vault)
    restructure(vault)
    assert read(vault, f"{CAREER}/Application-Guide.md") == "# Guide\n"
    write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Sucht KI-Rollen.\n")
    assert restructure(vault) == [(f"{CAREER}/Application-Guide.md", "")]


def test_restructure_never_overwrites_what_is_in_place(vault: Vault) -> None:
    old_layout(vault)
    write(vault, f"{SENT_DIR}/{NAME}/Anschreiben.md", "already there\n")
    write(vault, f"{APPLICATIONS_DIR}/Master/cv.yaml", "positions: [kept]\n")
    moved = dict(restructure(vault))
    assert OLD_SENT not in moved and (vault.root / OLD_SENT / "sent.yaml").is_file()
    assert read(vault, f"{SENT_DIR}/{NAME}/Anschreiben.md") == "already there\n"
    assert read(vault, MASTER_FILE) == "positions: [kept]\n"
    assert read(vault, f"{CAREER}/CV/cv.yaml") == "positions: []\n"  # left for a look by hand
    assert index_folders(vault)[1] == OLD_SENT  # the folder is still where the index says


def test_restructure_of_an_empty_vault_does_nothing(vault: Vault) -> None:
    assert restructure(vault) == []
    assert index_folders(vault) == {}


def test_the_learning_agent_rederives_when_asked_and_removes_merged_files(school: School) -> None:
    vault = school.vault
    school.room.learn_due(7, {"application": SENT, "ticket": school.ticket, "rederive": True})

    def touch(root: Path) -> None:
        write(vault, f"{KNOWLEDGE_DIR}/Principles.md", "# Prinzipien\n\nDie Firma zuerst.\n")

    answer = ANSWER | {"delete": [LESSONS_FILE, MASTER_FILE]}  # the master is not its place
    claude = FakeClaude(touch, answer)
    [event] = school.run(claude)
    assert event == "#7 learning: 2 lesson(s), 2 knowledge file(s) changed; C5 is green"
    assert "Mode: rederive." in claude.calls[0]["prompt"]
    assert "at most 2500 words" in claude.calls[0]["prompt"]
    assert not (school.root / LESSONS_FILE).exists()
    assert read(vault, MASTER_FILE) == "positions: []\n"  # outside its places: never removed
    [(paths, _)] = school.commits
    assert sorted(paths[:-2]) == sorted([LESSONS_FILE, f"{KNOWLEDGE_DIR}/Principles.md"])
    assert "written anew from every sent application" in read(vault, f"{SENT}/Learned.md")
    assert "written anew from every sent application" in school.comments[0][1]
    assert school.room.current("C5", 7).fields["mode"] == "rederive"


def test_every_nth_sent_application_rederives(school: School) -> None:
    claude = FakeClaude(lambda root: None, ANSWER)
    school.run(claude)
    assert "Mode: rework." in claude.calls[0]["prompt"]  # the first of five
    for n in range(3):  # three more were learned from before
        write(school.vault, f"{SENT_DIR}/2026-02-0{n + 1} Firma {n} – Rolle/Learned.md", "x\n")
    school.room.learn_due(7, {"application": SENT, "ticket": school.ticket})
    school.run(claude)  # its own Learned.md counts too: this is the fifth
    assert "Mode: rederive." in claude.calls[1]["prompt"]


def test_knowledge_over_its_word_limit_is_shortened_once_and_reported(school: School) -> None:
    vault = school.vault

    def touch(root: Path) -> None:
        if not (root / KNOWLEDGE_DIR / "Long.md").exists():
            write(vault, f"{KNOWLEDGE_DIR}/Long.md", "Wort " * 3000 + "\n")

    claude = FakeClaude(touch, ANSWER)
    [event] = school.run(claude)
    assert event.endswith("C5 is green") and len(claude.calls) == 2
    assert "the limit is 2500" in claude.calls[1]["prompt"]
    report = read(vault, f"{SENT}/Learned.md")
    assert "above its limit of 2500" in report  # it stayed too long: the owner sees it
    assert report.count("Lessons.md: zwei Regeln zusammengelegt") == 2  # both answers count


# -- a session with the owner learned from the application before it was sent -------------------


def after_session(school: School) -> None:
    """The session left its report and the documents as they stood at its end."""
    vault = school.vault
    head = front_matter("session", at="2026-01-01T10:00:00+00:00")
    write(vault, f"{SENT}/Learned.md", head + "\n# Learned from x\n\nIm Gespräch.\n")
    write(vault, f"{SENT}/{SESSION_LETTER}", read(vault, f"{SENT}/Anschreiben.md"))
    write(vault, f"{SENT}/{SESSION_CV}", read(vault, f"{SENT}/Lebenslauf.md"))


def test_after_a_session_the_agent_does_not_run_and_c5_is_green(school: School) -> None:
    after_session(school)
    claude = FakeClaude(lambda root: None, ANSWER)
    assert school.run(claude) == ["#7 learning: learned in a session with the owner; C5 is green"]
    assert claude.calls == [] and school.commits == []
    state = school.room.current("C5", 7)
    assert state.status == GREEN and state.fields["by"] == "session"
    assert state.fields["learned"]["path"] == f"{SENT}/Learned.md"
    assert school.closed is not None
    [(issue, body)] = school.comments
    assert issue == "I7" and "**Learned in a session with the owner**" in body
    assert body.endswith(marker("application-learning"))
    assert "Im Gespräch." in read(school.vault, f"{SENT}/Learned.md")  # the report is untouched


def test_documents_changed_after_the_session_are_learned_from_and_added(school: School) -> None:
    vault = school.vault
    after_session(school)
    write(vault, f"{SENT}/Anschreiben.md", "Sehr geehrte Damen und Herren,\n\nanders.\n")
    claude = FakeClaude(lambda root: None, ANSWER)
    [event] = school.run(claude)
    assert event.endswith("C5 is green")
    prompt = claude.calls[0]["prompt"]
    assert "A session with the owner already learned from this application" in prompt
    assert f"`{SESSION_LETTER}` and `{SESSION_CV}` are what the session left" in prompt
    head, report = split_front(read(vault, f"{SENT}/Learned.md"))
    assert head["by"] == "session" and head["at"] == "2026-01-01T10:00:00+00:00"
    assert head["agent_at"]  # so a later round does not take it for a session alone
    assert report.startswith("# Learned from x\n\nIm Gespräch.\n\n")
    assert "# After the session: what the sent documents add\n\nDer Einstieg war" in report
    assert school.room.current("C5", 7).fields["by"] == "session, then agent"


def test_the_method_of_the_block_is_part_of_the_agents_prompt(school: School) -> None:
    claude = FakeClaude(lambda root: None, ANSWER)
    school.run(claude)
    system = claude.calls[0]["system"]
    assert "An inference never changes the context." in system and "{method}" not in system
