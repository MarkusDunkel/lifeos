"""A session with the owner on one application: show, edit, learned (the half-automatic
learning), and the fixed check for dashes in running text."""

from __future__ import annotations

import json
from typing import Any

import pytest
from test_application_candidates import (  # noqa: F401 - fixtures
    both,
    pairs,
    summary,
    world,
)
from test_application_circle import World
from test_application_writer import FOLDER
from test_application_writer import vault as vault  # noqa: F401 - the writer's vault fixture

from lifeos.core.vault import Vault
from lifeos.modules.applications.candidates import Candidates, read_choice
from lifeos.modules.applications.circle_parts import check_dashes
from lifeos.modules.applications.learning import (
    OPEN_FILE,
    SESSION_CV,
    SESSION_LETTER,
    add_open,
    session_record,
    split_front,
    unchanged_since_session,
)
from lifeos.modules.applications.service import comments_markdown
from lifeos.modules.applications.session import Session, SessionError
from lifeos.modules.reviews.service import ReviewService

NAME = FOLDER.rsplit("/", 1)[-1]
NAMES = {"draft": "draft.json", "letter_text": "Cover-Letter.md", "cv_text": "CV.md"}
REPORT: dict[str, Any] = {
    "summary": "Der Brief nannte die Lücke zu früh.",
    "lessons": [
        {"lesson": "Die Lücke steht hier erst am Schluss.", "scope": "here",
         "source": "owner-words", "quote": "Das will ich nicht gleich  am Anfang lesen.",
         "evidence": "erster Absatz", "where": ""},
    ],
    "open": ["Gilt das für jede Stelle mit einer Lücke im Kern?"],
    "pairs": ["Beide Kandidaten begannen mit der Lücke."],
    "changed": ["ready/knowledge/Career/Applications/Knowledge/Applicant.md"],
    "choice_reason": "Der zweite  klingt nach mir.",
}  # fmt: skip


def text(vault: Vault, rel: str) -> str:  # noqa: F811
    return vault.resolve(rel).read_text(encoding="utf-8")


class Desk:
    """An application of which the owner chose candidate 2, and a session on it."""

    def __init__(self, world: World) -> None:  # noqa: F811
        world.run(both())
        self.vault = world.vault
        page = Candidates(self.vault)
        page.rate(FOLDER, "1", 3)
        page.rate(FOLDER, "2", 5)
        page.choose(FOLDER, "2", "close")
        self.commits: list[tuple[list[str], str]] = []
        commit = lambda paths, message: self.commits.append((paths, message))  # noqa: E731
        self.reviews = ReviewService(self.vault, files=world.files, committer=commit)
        self.session = Session(self.vault, lambda: {"1": {"folder": FOLDER}}, self.reviews,
                               commit=commit)  # fmt: skip

    def draft(self) -> dict[str, Any]:
        return json.loads(text(self.vault, f"{FOLDER}/draft.json"))


@pytest.fixture
def desk(world: World) -> Desk:  # noqa: F811
    return Desk(world)


def test_a_session_needs_a_chosen_candidate(world: World) -> None:  # noqa: F811
    world.run(both())
    session = Session(world.vault, lambda: {"1": {"folder": FOLDER}},
                      ReviewService(world.vault, files=world.files))  # fmt: skip
    with pytest.raises(SessionError, match="chooses one of the two candidates"):
        session.show(1)
    with pytest.raises(SessionError, match="no application for ticket #9"):
        session.show(9)


def test_show_says_where_the_application_stands_and_what_can_change(desk: Desk) -> None:
    shown = desk.session.show(1)
    assert shown["folder"] == FOLDER and shown["sent"] is False and shown["frozen"] is False
    assert shown["choice"]["chosen"] == "2" and shown["choice"]["margin"] == "close"
    assert shown["learned"] is None
    letter = {b["field"]: b["text"] for b in shown["documents"]["letter"]}
    paragraphs = desk.draft()["letter"]["paragraphs"]
    assert letter["letter.paragraphs[0]"] == paragraphs[0]
    assert any(b["field"] == "cv.profile" for b in shown["documents"]["cv"])
    assert shown["letter_words"] == sum(len(p.split()) for p in paragraphs)
    assert shown["principles_limit"] == 900 and shown["knowledge_limit"] == 2500


def test_an_edit_changes_the_documents_and_keeps_the_owners_reason(desk: Desk) -> None:
    new = "Ich habe vier Jahre lang Software entwickelt."
    done = desk.session.edit(1, {"edits": [
        {"field": "letter.paragraphs[0]", "text": new, "reason": "Der Einstieg  war zu lang."},
    ]})  # fmt: skip
    assert done["changed"] == 1
    assert desk.draft()["letter"]["paragraphs"][0] == new
    assert new in text(desk.vault, f"{FOLDER}/Cover-Letter.md")
    assert desk.commits and desk.commits[-1][1].startswith("review: edited")
    # the reason reaches Comments.md the way an edit on the review page does
    desk.reviews.feedback.seal_edits(f"{FOLDER}/Cover-Letter.md")
    comments = comments_markdown(desk.vault, FOLDER)
    assert f"the owner rewrote it as: “{new}” (reason: Der Einstieg war zu lang.)" in comments

    with pytest.raises(SessionError, match="not a text of the letter or the CV"):
        desk.session.edit(1, {"edits": [{"field": "notes.text", "text": "x"}]})
    with pytest.raises(SessionError, match="nothing to change"):
        desk.session.edit(1, {})


def test_the_whole_body_can_be_given_with_fewer_paragraphs(desk: Desk) -> None:
    old = desk.draft()["letter"]["paragraphs"]
    same = [*old[:-1], old[-1] + " Über ein Gespräch freue ich mich."]
    assert desk.session.edit(1, {"paragraphs": same, "reason": "Schluss"})["changed"] == 1
    assert desk.draft()["letter"]["paragraphs"] == same  # same number: edits, one by one

    shorter = ["Erster Absatz, neu.", "Zweiter und letzter Absatz."]
    done = desk.session.edit(1, {"paragraphs": shorter, "reason": "Zu lang, ein Thema weniger."})
    assert done["changed"] == 1 and done["letter_words"] == 7
    assert desk.draft()["letter"]["paragraphs"] == shorter
    letter = text(desk.vault, f"{FOLDER}/Cover-Letter.md")
    assert "Zweiter und letzter Absatz." in letter and old[0] not in letter
    paths, message = desk.commits[-1]
    assert f"{FOLDER}/draft.json" in paths and f"{FOLDER}/Cover-Letter.md" in paths
    assert "The owner's reason: Zu lang, ein Thema weniger." in message
    with pytest.raises(SessionError, match="without empty paragraphs"):
        desk.session.edit(1, {"paragraphs": ["a", " "]})


def test_learned_writes_the_report_and_keeps_the_documents_of_the_session(desk: Desk) -> None:
    vault = desk.vault  # noqa: F811
    done = desk.session.learned(1, REPORT)
    assert done["learned"] == f"{FOLDER}/Learned.md" and done["lessons"] == 1
    assert "move the ticket to Sent" in done["next"]

    head, body = split_front(text(vault, f"{FOLDER}/Learned.md"))
    assert head["by"] == "session" and head["mode"] == "rework" and head["at"]
    assert body.startswith(f"# Learned from {NAME}\n\nDer Brief nannte die Lücke zu früh.\n")
    assert "Learned in a session with the owner." in body
    assert ("- **only this application:** Die Lücke steht hier erst am Schluss.\n"
            "  - Source: his words: “Das will ich nicht gleich am Anfang lesen.”\n"
            "  - Evidence: erster Absatz") in body  # fmt: skip
    assert (
        "## Files changed\n\n- `ready/knowledge/Career/Applications/Knowledge/Applicant.md`" in body
    )
    assert "## About the writing (for the pairs)\n\n- Beide Kandidaten begannen" in body

    # the documents as the session left them: what C5 compares with
    assert session_record(vault, FOLDER) == head
    assert text(vault, f"{FOLDER}/{SESSION_LETTER}") == text(vault, f"{FOLDER}/Cover-Letter.md")
    assert text(vault, f"{FOLDER}/{SESSION_CV}") == text(vault, f"{FOLDER}/CV.md")
    assert unchanged_since_session(vault, FOLDER, NAMES) is True
    desk.session.edit(1, {"edits": [{"field": "letter.paragraphs[0]", "text": "Anders."}]})
    assert unchanged_since_session(vault, FOLDER, NAMES) is False

    assert read_choice(vault, FOLDER)["reason"] == "Der zweite klingt nach mir."
    questions = text(vault, OPEN_FILE)
    assert f"- ({NAME}) Gilt das für jede Stelle mit einer Lücke im Kern?" in questions
    assert f"- ({NAME}) Beide Kandidaten begannen mit der Lücke." in questions
    paths, message = desk.commits[0]  # the edit above came after it
    assert paths == [f"{FOLDER}/Learned.md", f"{FOLDER}/{SESSION_LETTER}",
                     f"{FOLDER}/{SESSION_CV}", f"{FOLDER}/choice.yaml", OPEN_FILE]  # fmt: skip
    assert message.startswith(f"agent(application-learning): session – learned from {NAME}\n")

    # a second session adds to the report instead of replacing it
    desk.session.learned(1, {"summary": "Noch ein Punkt.", "lessons": []})
    again = text(vault, f"{FOLDER}/Learned.md")
    assert again.startswith("---\nby: session\n") and "Der Brief nannte die Lücke" in again
    assert "\n# Session of " in again and "Noch ein Punkt." in again


def test_a_conclusion_that_changed_the_context_is_named(desk: Desk) -> None:
    lesson = {"lesson": "Er mag kurze Briefe.", "scope": "general", "source": "inference",
              "evidence": "er kürzte", "where": "Knowledge/Applicant.md"}  # fmt: skip
    done = desk.session.learned(1, {"summary": "x", "lessons": [lesson]})
    assert done["notes"] == ["lesson 1: a conclusion without his word must not change the "
                             "context; make it a question under `open`"]  # fmt: skip
    with pytest.raises(SessionError, match="does not have the expected form"):
        desk.session.learned(1, {"lessons": []})


def test_open_questions_are_collected_per_kind(vault: Vault) -> None:  # noqa: F811
    assert add_open(vault, "A", [], [" "]) is None
    assert add_open(vault, "A", ["Gilt  das immer?"], []) == OPEN_FILE
    add_open(vault, "B", ["Und hier?"], ["Zu lang."])
    lines = text(vault, OPEN_FILE).split("\n")
    assert lines[0] == "# Open questions"
    owner, writing = lines.index("## For the owner"), lines.index("## About the writing")
    assert lines[owner + 2 : owner + 4] == ["- (A) Gilt das immer?", "- (B) Und hier?"]
    assert lines[writing + 2 :] == ["- (B) Zu lang.", ""]


def test_dashes_in_running_text_are_found_but_ranges_are_not() -> None:
    found = check_dashes(["Ich baue Software – seit vier Jahren.", "Von 2021 – 2025 in Wien.",
                          "Ein Satz ohne alles.", "KI\u2014ein Werkzeug."])  # fmt: skip
    assert len(found) == 1 and found[0].startswith('letter: a dash in the running text ("Software')
    assert check_dashes(["Ein Weg – mein Weg"], "CV profile")[0].startswith("CV profile: a dash")
