"""The application circle: research and a writer, a reviewer in the middle, one revision,
limits, and resuming a broken run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_agents import FakeGit, mirrored, team
from test_application_writer import EMPTY_NOTES, FOLDER, CommentingGitHub
from test_application_writer import vault as vault  # noqa: F401 - the writer's vault fixture
from test_applications_render import draft

from lifeos.core.config import Settings
from lifeos.core.db import Database
from lifeos.core.files import FileStore
from lifeos.core.vault import Vault
from lifeos.modules.applications import circle as circle_module
from lifeos.modules.applications.circle import READ_TOOLS, READ_TURNS, make_application_circle
from lifeos.modules.applications.circle_parts import (
    Assessment,
    Assignment,
    Brief,
    Point,
    Review,
    WriterLetter,
    check_fill,
    check_words,
    clockwise,
    count_words,
    review_markdown,
)
from lifeos.modules.applications.model import Letter
from lifeos.modules.applications.profile import KNOWLEDGE_DIR, LESSONS_FILE
from lifeos.modules.applications.writer import CvPart, FeedbackItem, Usage
from lifeos.modules.room.applications import circle_repairs
from lifeos.modules.room.contracts import (
    GREEN,
    GREY,
    QUALITY,
    RED,
    REPAIR_RESTART,
    REPAIR_RESUME,
    TECHNICAL,
    Check,
    State,
)
from lifeos.modules.room.service import CIRCLE, Room
from lifeos.modules.room.store import RoomStore

ONE_PASS = ["research", "CvPart", "WriterLetter", "Review"]
FILL = "CV: the second page is filled only 20% down (at least 50%): choose more"


def paragraphs(words: int, word: str) -> list[str]:
    third = words // 3
    return [" ".join([word] * n) for n in (third, third, words - 2 * third)]


def cv(feedback: list[FeedbackItem] | None = None) -> CvPart:
    return CvPart(language="de", cv=draft().cv, notes=EMPTY_NOTES, feedback=feedback or [])


def letter(words: int = 370, feedback: list[FeedbackItem] | None = None,
           word: str = "Wort") -> WriterLetter:  # fmt: skip
    return WriterLetter(
        letter=Letter(recipient=["Beispiel AG"], subject="Bewerbung als Data Engineer",
                      salutation="Sehr geehrte Damen und Herren,",
                      paragraphs=paragraphs(words, word)),
        notes=EMPTY_NOTES,
        feedback=feedback or [],
        plan="SQL-Modelle zuerst, dann Pipelines.",
    )  # fmt: skip


def point(document: str = "letter", n: int = 1, view: str = "owner") -> Point:
    return Point(document=document, where=f"paragraph {n}", quote="Wort Wort",  # type: ignore[arg-type]
                 problem="sagt nichts", change=f"nenne das SQL-Modell {n}", view=view)  # type: ignore[arg-type]  # fmt: skip


def review(*points: Point, research: tuple[str, ...] = (), not_defensible: tuple[str, ...] = (),
           limits: tuple[str, ...] = (), writer: int = 4, quality: int = 4,
           invite: int = 4) -> Review:  # fmt: skip
    return Review(
        defensible=not not_defensible, not_defensible=list(not_defensible), points=list(points),
        research=list(research), limits=list(limits),
        assessments=[Assessment(agent="research", score=4, findings=[]),
                     Assessment(agent="writer", score=writer,
                                findings=["der Einstieg ist allgemein"] if writer < 4 else [])],
        quality=quality, invite=invite, summary="Steht gut da.",
    )  # fmt: skip


def applied(number: int) -> FeedbackItem:
    return FeedbackItem(number=number, comment="kürzer", applied=True, understood="gekürzt",
                        general=False)  # fmt: skip


class Script:
    """A scripted model: one queue of answers per kind of call; the last answer of a queue
    is given again and again; an exception in a queue is raised once."""

    def __init__(self, **queues: list[Any]) -> None:
        self.queues: dict[str, list[Any]] = {
            "CvPart": [cv()], "WriterLetter": [letter()], "Review": [review()],
            "Brief": [Brief(assignments=[])],
        } | queues  # fmt: skip
        self.calls: list[tuple[str, str, str]] = []
        self.images: dict[str, int] = {}
        self.usage = Usage(0.05, 0)

    def research(self, system: str, prompt: str, max_searches: int, effort: str):
        self.calls.append(("research", system, prompt))
        return "Beispiel AG builds data platforms.\n\nSources: https://example.org", Usage(0.05, 2)

    def parse(self, system: str, prompt: str, schema: type, effort: str, images=None):
        self.calls.append((schema.__name__, system, prompt))
        self.images[schema.__name__] = len(images or [])
        queue = self.queues[schema.__name__]
        out = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(out, Exception):
            raise out
        return out, self.usage

    @property
    def kinds(self) -> list[str]:
        return [c[0] for c in self.calls]

    def prompts(self, kind: str) -> list[str]:
        return [c[2] for c in self.calls if c[0] == kind]

    def system(self, kind: str) -> str:
        return next(c[1] for c in self.calls if c[0] == kind)


class ReadingScript(Script):
    """A scripted model that can look into the vault itself, as Claude Code does."""

    reads_files = True

    def __init__(self, **queues: list[Any]) -> None:
        super().__init__(**queues)
        self.given: list[tuple[str, dict[str, Any]]] = []  # (kind, what the call may use)

    def parse(self, system: str, prompt: str, schema: type, effort: str, images=None,
              **given: Any):  # fmt: skip
        self.given.append((schema.__name__, given))
        return super().parse(system, prompt, schema, effort, images=images)


class World:
    def __init__(self, vault: Vault, tmp_path: Path) -> None:  # noqa: F811
        self.vault = vault
        self.gh = CommentingGitHub()
        self.gh.add_project(4, ["New", "Active", "In Review"])
        self.gh.add_project(3, ["Todo"])
        self.room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=True)
        self.files = FileStore.open(tmp_path / "files")
        mirrored(self.gh, vault)
        self.item = self.gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")

    def run(self, llm: Script) -> list[str]:
        workflow = make_application_circle(None, self.room, self.files, lambda agent: llm)
        return team(self.gh, self.vault, "apps", {"application-writer": workflow},
                    git=FakeGit()).poll()  # fmt: skip

    def again(self) -> None:
        """The owner moves the ticket back to Active."""
        self.gh.values(self.item)["Status"] = "Active"

    def now(self, contract: str, step: int | None = None):
        return self.room.store.current(contract, 1, self.last.number, step)

    @property
    def last(self):
        return self.room.store.runs(CIRCLE, 1)[0]

    def kinds(self) -> list[str]:
        return [e.kind for e in self.room.store.events(self.last.number)]

    def sent_draft(self) -> dict[str, Any]:
        return json.loads(self.vault.resolve(f"{FOLDER}/draft.json").read_text(encoding="utf-8"))


@pytest.fixture
def world(vault: Vault, tmp_path: Path) -> World:  # noqa: F811
    return World(vault, tmp_path)


def thin_second_page(monkeypatch: pytest.MonkeyPatch, times: int) -> list[int]:
    """The second CV page is too empty in the first ``times`` measurements (the test CV has
    one page, so the measurement is stood in for)."""
    calls: list[int] = []

    def fake(pages: int | None, fill: float, least: float = 0.5) -> list[str]:
        calls.append(1)
        return [FILL] if len(calls) <= times else []

    monkeypatch.setattr(circle_module, "check_fill", fake)
    return calls


# -- fixed checks -------------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "ok"), [(142, False), (150, True), (480, True), (492, False)])
def test_letter_body_stays_within_the_safety_net_of_150_to_480_words(words: int, ok: bool) -> None:
    text = letter(words).letter
    assert count_words(text) == words  # address, subject and greeting do not count
    problems = check_words(text)
    assert (problems == []) is ok
    if not ok:
        assert f"{words} words" in problems[0]


def test_a_second_cv_page_is_filled_at_least_half() -> None:
    assert check_fill(1, 0.1) == []  # one page: nothing to fill
    assert check_fill(2, 0.6) == []
    problem = check_fill(2, 0.19)
    assert problem[0].startswith("CV: the second page is filled only 19% down (at least 50%)")
    assert "shorten the CV to one page" in problem[0]


def test_the_order_is_clockwise() -> None:
    assert clockwise("research") == ["research", "writer"]
    assert clockwise("writer") == ["writer"]


def test_the_reviewers_judgement_reads_well() -> None:
    text = review_markdown(review(point("cv", 1, "company"), limits=("keine RAG-Erfahrung",)))
    assert "Defensible: yes · as good as the sent ones: 4 of 5 · would invite: 4 of 5" in text
    assert "1. CV, paragraph 1 (company): „Wort Wort“: sagt nichts" in text
    assert "→ nenne das SQL-Modell 1" in text and "## Limits (for the owner)" in text


# -- a run --------------------------------------------------------------------------------------


def test_research_writes_the_reviewer_has_no_point_and_it_goes_to_the_owner(
    world: World,
) -> None:
    llm = Script(Review=[review(limits=("keine RAG-Erfahrung",))])
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert world.gh.values(world.item) == {"Status": "In Review"}
    assert llm.kinds == ONE_PASS
    # the writer and the reviewer read the knowledge folder in full
    reviewer = llm.system("Review")
    for system in (llm.system("CvPart"), llm.system("WriterLetter"), reviewer):
        assert f'<knowledge>\n<file path="{KNOWLEDGE_DIR}/Applicant.md">' in system
        assert "Write concretely." in system
        assert "<example_cvs>" not in system and "<example_letters>" not in system
    # this model has no file tools: the writer is told that it cannot open the other folders
    for kind in ("CvPart", "WriterLetter"):
        places = llm.system(kind).split("<places>\n")[-1].split("</places>")[0]
        assert "This run has no file tools" in places and f"yours to change: `{FOLDER}`" in places
        assert "<earlier_comments>" not in llm.prompts(kind)[0]  # the owner said nothing yet
    assert "<rubric_writer>" in reviewer and "<rubric_research>" in reviewer
    assert "<master_cv>" in reviewer
    # what the code measured stands next to the images, so pages are not miscounted
    measured = llm.prompts("Review")[0]
    assert "<measured>" in measured and "Cover letter: 1 page(s). CV: 1 page(s)." in measured
    assert "first the cover letter (1), then the CV (1)" in measured
    assert llm.images["Review"] == 2
    # a run without comments writes afresh: no earlier draft to lean on
    assert "<previous_draft>" not in llm.prompts("WriterLetter")[0]

    run = world.last
    assert (run.outcome, run.stop_reason) == ("passed", "accepted")
    assert world.now("research").status == GREEN and world.now("research", 1).step == 1
    writer = world.now("writer")
    assert writer.status == GREEN and writer.read.reason == "Reviewer: score 4 of 5"
    assert writer.fields["words"] == 370 and writer.fields["plan"].startswith("SQL")
    assert writer.fields["pages"] == {"letter": 1, "cv": 1} and writer.fields["fill"] is None
    reviewer_state = world.now("manager")
    assert reviewer_state.fields["decision"] == "accepted: no point for the writer"
    assert reviewer_state.fields["goal"]["quality"] == 4
    assert reviewer_state.fields["goal"]["limits"] == ["keine RAG-Erfahrung"]
    assert reviewer_state.fields["judgement"]["rev"] and reviewer_state.fields["points"] is None
    assert reviewer_state.fields["rubrics"][0]["rev"]  # which state of the rubric

    order, result = world.room.current("C2", 1), world.room.current("C3", 1)
    assert order.status == GREEN and "taken by run 1" in order.read.reason
    assert result.status == GREEN and result.fields["outcome"] == "accepted"
    pdf = world.files.resolve(result.fields["cv_pdf"]["path"])
    assert pdf.read_bytes().startswith(b"%PDF") and "/runs/1/" in result.fields["cv_pdf"]["path"]

    folder = world.vault.resolve(FOLDER)
    assert (folder / "CV.md").is_file() and (folder / "review.yaml").is_file()
    report = world.gh.comments[-1][1]
    assert "the reviewer had no point to change · would invite 4/5" in report
    assert "as good as the sent ones 4/5" in report and "Research 4 · Writer 4" in report
    assert "keine RAG-Erfahrung" in report  # a limit goes to the owner, not to the writer
    kinds = world.kinds()
    assert kinds[0] == "run_started" and kinds[-1] == "run_ended"
    assert kinds.count("step_started") == 3 and "tokens" in kinds


def test_the_writer_corrects_its_own_fixed_checks(world: World) -> None:
    llm = Script(WriterLetter=[letter(142), letter(370)])
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "WriterLetter", "WriterLetter", "Review"]
    assert "142 words" in llm.prompts("WriterLetter")[1]  # the second try is told what failed
    assert world.last.outcome == "passed" and world.kinds().count("retry") == 1


def test_points_on_the_letter_are_revised_once_without_a_second_review(world: World) -> None:
    llm = Script(Review=[review(point("letter", 1), point("letter", 2), writer=3)],
                 WriterLetter=[letter(word="Erst"), letter(word="Dann")])  # fmt: skip
    world.run(llm)
    # only the letter is written again, and nobody reviews the revision: the owner decides
    assert llm.kinds == [*ONE_PASS, "WriterLetter"]
    second = llm.prompts("WriterLetter")[1]
    assert "paragraph 1: „Wort Wort“ – sagt nichts Direction: nenne das SQL-Modell 1" in second
    assert "nenne das SQL-Modell 2" in second and "Erst Erst" in second  # on its own draft
    judged = world.now("writer", 3)  # as the review left it
    assert (judged.status, judged.fault) == (RED, QUALITY)
    assert judged.read.reason == "Reviewer: der Einstieg ist allgemein"
    assert world.now("writer").status == GREEN  # the revision
    run = world.last
    assert (run.outcome, run.stop_reason) == ("passed", "revised once after the review")
    assert world.now("manager").fields["decision"] == "revised once after the review: to the owner"
    assert world.room.current("C3", 1).fields["outcome"] == "revised once after the review"
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Dann")
    report = world.gh.comments[-1][1]
    assert "revised once after 2 point(s) of the reviewer" in report
    assert "- Letter, paragraph 1: sagt nichts → nenne das SQL-Modell 1" in report
    assert world.last.data["state"]["result"]["revised"] is True


def test_points_on_both_documents_rewrite_both(world: World) -> None:
    llm = Script(Review=[review(point("cv", 1), point("letter", 2))])
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "CvPart", "WriterLetter"]
    assert "nenne das SQL-Modell 1" in llm.prompts("CvPart")[1]
    assert "nenne das SQL-Modell 1" not in llm.prompts("WriterLetter")[1]
    assert "nenne das SQL-Modell 2" in llm.prompts("WriterLetter")[1]


def test_the_writer_gets_at_most_five_points(world: World) -> None:
    llm = Script(Review=[review(*(point("letter", n) for n in range(1, 8)))])
    world.run(llm)
    revision = llm.prompts("WriterLetter")[1]
    assert "nenne das SQL-Modell 5" in revision and "nenne das SQL-Modell 6" not in revision
    assert len(world.now("manager", 3).fields["points"]) == 5


def test_a_claim_that_is_not_defensible_goes_to_the_writer(world: World) -> None:
    llm = Script(Review=[review(not_defensible=("Absatz 2: 'leitete das Team' steht nicht im "
                                                "Master",))])  # fmt: skip
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "CvPart", "WriterLetter"]  # "both": both documents
    assert "not defensible: Absatz 2" in llm.prompts("WriterLetter")[1]
    assert world.now("manager", 3).fields["goal"]["defensible"] is False


def test_a_missing_company_fact_is_looked_up_before_the_revision(world: World) -> None:
    llm = Script(Review=[review(research=("Welche Datenplattform nutzt Beispiel AG?",))])
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "research", "WriterLetter"]
    assert "<reviewer_findings>" in llm.prompts("research")[1]
    assert "Welche Datenplattform" in llm.prompts("research")[1]
    assert "the research notes were completed" in llm.prompts("WriterLetter")[1]
    void = world.now("writer", 4)  # the research changed: the draft built on it is void
    assert (void.status, void.note) == (GREY, "invalid since step 4")
    assert world.last.outcome == "passed"


def test_a_thin_second_page_is_corrected_by_the_writer(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=1)
    llm = Script()
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "CvPart", "WriterLetter", "Review"]
    assert "the second page is filled only 20% down" in llm.prompts("CvPart")[1]
    assert "Fixed checks still open" not in llm.prompts("Review")[0]
    assert world.last.outcome == "passed"


def test_what_the_writer_cannot_fix_reaches_the_reviewer_and_ends_red(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=100)
    llm = Script()
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]  # it still goes to the owner
    # three tries, then the reviewer sees it as a measured fact; the revision tries again
    assert llm.kinds == ["research", "CvPart", "CvPart", "CvPart", "WriterLetter", "Review",
                         "CvPart", "CvPart", "CvPart"]  # fmt: skip
    measured = llm.prompts("Review")[0]
    assert "Fixed checks still open after the writer's own corrections:" in measured
    assert FILL in measured
    run = world.last
    assert (run.outcome, run.stop_reason) == (
        "red",
        "the fixed checks still fail after the revision",
    )
    reviewer = world.now("manager")
    assert reviewer.status == RED and FILL in reviewer.reason
    result = world.room.current("C3", 1)
    assert result.status == GREEN and "open findings" in result.note  # handed over anyway
    report = world.gh.comments[-1][1]
    assert "stopped with open findings (the fixed checks still fail after the revision)" in report
    assert "**Still open**" in report and FILL in report


def test_the_budget_stops_before_the_revision(world: World) -> None:
    llm = Script(Review=[review(point())])
    llm.usage = Usage(0.0, 0, 1000, list_usd=2.0)  # the subscription bills nothing
    world.run(llm)
    assert llm.kinds == ONE_PASS
    assert world.last.stop_reason == "budget of 5.00 € reached" and world.last.cost_eur > 5
    assert world.now("manager").status == RED


# -- the owner's comments -----------------------------------------------------------------------


def test_a_new_run_without_comments_writes_afresh_and_a_revision_sees_the_draft(
    world: World,
) -> None:
    world.run(Script())
    world.again()
    fresh = Script()
    world.run(fresh)
    assert fresh.kinds == ONE_PASS and world.last.number == 2
    assert "<previous_draft>" not in fresh.prompts("WriterLetter")[0]

    world.gh.add_comment("I1", "Betone SQL stärker.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="emphasis")])
    revised = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])])
    world.run(revised)
    assert revised.kinds == ["Brief", "CvPart", "WriterLetter", "Review"]  # research stays
    assert "<previous_draft>" in revised.prompts("WriterLetter")[0]
    assert "<previous_draft>" in revised.prompts("Review")[0]
    assert "these are yours to apply: 1" in revised.prompts("WriterLetter")[0]
    assert world.now("research").note == "taken over from the previous run"
    rows = world.now("manager").fields["comments"]
    assert rows == [{"n": 1, "text": "Betone SQL stärker.", "agent": "Writer", "applied": True}]
    assert world.last.number == 3 and world.last.outcome == "passed"


def test_a_question_of_fact_starts_the_revision_at_research(world: World) -> None:
    world.run(Script())
    world.gh.add_comment("I1", "Wer ist die Ansprechperson?")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="research", why="a fact")])
    llm = Script(Brief=[brief])
    world.run(llm)
    assert llm.kinds == ["Brief", "research", "CvPart", "WriterLetter", "Review"]
    assert "these are yours to apply: 1" in llm.prompts("research")[0]


def test_a_comment_nobody_applied_is_a_point_for_the_revision(world: World) -> None:
    world.gh.add_comment("I1", "Betone SQL stärker.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="focus")])
    llm = Script(Brief=[brief], WriterLetter=[letter(), letter(feedback=[applied(1)])])
    world.run(llm)
    # the reviewer sees it as a fixed check; the writer gets it in the revision
    assert llm.kinds == ["Brief", "research", "CvPart", "WriterLetter", "Review",
                         "CvPart", "WriterLetter"]  # fmt: skip
    assert "comment 1 of the owner was not applied" in llm.prompts("Review")[0]
    assert "comment 1 of the owner was not applied" in llm.prompts("WriterLetter")[1]
    assert world.last.outcome == "passed"


def test_a_model_with_file_tools_may_read_the_vault_while_it_writes(world: World) -> None:
    llm = ReadingScript()
    world.run(llm)
    assert [kind for kind, _ in llm.given] == ["CvPart", "WriterLetter", "Review"]
    reading = {"tools": READ_TOOLS, "workdir": world.vault.root, "max_turns": READ_TURNS}
    assert llm.given[0][1] == reading and llm.given[1][1] == reading
    assert READ_TOOLS == ("Read", "Glob", "Grep")  # nothing that writes
    assert llm.given[2][1] == {}  # the reviewer judges what it is given
    for kind in ("CvPart", "WriterLetter"):
        places = llm.system(kind).split("<places>\n")[-1].split("</places>")[0]
        assert "Paths are relative to the vault root, your working directory." in places
        assert "read when it helps: `ready/knowledge/Career/Applications/Sent`" in places
        assert "no file tools" not in places
    assert world.last.outcome == "passed"


def test_the_knowledge_folder_is_read_anew_for_every_run(world: World) -> None:
    rule = world.vault.resolve(f"{KNOWLEDGE_DIR}/Cover letter.md")
    rule.write_text("Kein Konjunktiv im Schlusssatz.\n", encoding="utf-8")
    (rule.parent / "portrait.txt").write_text("not Markdown\n", encoding="utf-8")
    (rule.parent / "Old").mkdir()
    (rule.parent / "Old" / "Deep.md").write_text("zu tief\n", encoding="utf-8")
    llm = Script()
    world.run(llm)
    for kind in ("CvPart", "WriterLetter", "Review"):
        system = llm.system(kind)
        assert f'<file path="{KNOWLEDGE_DIR}/Cover letter.md">\nKein Konjunktiv' in system
        assert "not Markdown" not in system and "zu tief" not in system  # one level, Markdown
    rule.write_text("Der Schlusssatz nennt den Starttermin.\n", encoding="utf-8")
    world.again()
    fresh = Script()
    world.run(fresh)
    assert "nennt den Starttermin" in fresh.system("WriterLetter")
    assert "Kein Konjunktiv" not in fresh.system("WriterLetter")


def test_what_the_owner_said_before_is_kept_and_reaches_the_next_run(world: World) -> None:
    world.gh.add_comment("I1", "Betone SQL stärker.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="focus")])
    first = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])])
    world.run(first)
    assert "<earlier_comments>" not in first.prompts("WriterLetter")[0]
    said = world.vault.resolve(f"{FOLDER}/Comments.md").read_text(encoding="utf-8")
    assert said.startswith("# The owner's review comments\n")
    assert "## On the ticket\n\n1. Betone SQL stärker." in said

    world.again()
    second = Script()
    world.run(second)
    for kind in ("CvPart", "WriterLetter"):
        prompt = second.prompts(kind)[0]
        earlier = prompt.split("<earlier_comments>")[1].split("</earlier_comments>")[0]
        assert "1. Betone SQL stärker." in earlier
        assert "<owner_feedback>" not in prompt  # nothing new this time
    assert "<earlier_comments>, when given" in second.system("WriterLetter")  # the rule for it
    # a run without a new comment keeps what the file holds
    kept = world.vault.resolve(f"{FOLDER}/Comments.md").read_text(encoding="utf-8")
    assert "1. Betone SQL stärker." in kept


def test_a_general_comment_becomes_a_lesson_not_a_proposal(world: World) -> None:
    world.gh.add_comment("I1", "Generell: nie das Gehalt nennen.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="a rule")])
    lesson = "Nie ein Gehalt nennen, außer das Inserat verlangt es."
    read = FeedbackItem(number=1, comment="nie das Gehalt", applied=True, general=True,
                        understood="gilt künftig immer", lesson=lesson, keep=True)  # fmt: skip
    llm = Script(Brief=[brief], WriterLetter=[letter(feedback=[read])])
    world.run(llm)
    assert world.last.outcome == "passed"
    lessons = world.vault.resolve(LESSONS_FILE).read_text(encoding="utf-8")
    assert "## Neu, noch nicht eingeordnet\n\n" in lessons
    assert f"- {lesson} (Herkunft: someone/board#1 · " in lessons
    report = world.gh.comments[-1][1]
    assert f"**Noted for every future application** (`{LESSONS_FILE}`)\n- {lesson}" in report
    assert "Proposals in the inbox" not in report
    assert [i["title"] for i in world.gh.issues.values()] == ["Beispiel AG – Data Engineer"]
    # the next run has it in its knowledge and does not write it down twice
    world.gh.add_comment("I1", "Schluss kürzer.")
    world.again()
    again = Script(Brief=[brief], WriterLetter=[letter(feedback=[read])])
    world.run(again)
    assert lesson in again.system("CvPart") and lesson in again.system("Review")
    assert world.vault.resolve(LESSONS_FILE).read_text(encoding="utf-8").count(lesson) == 1
    assert "Noted for every future application" not in world.gh.comments[-1][1]


# -- breaking and resuming ----------------------------------------------------------------------


def test_a_broken_run_is_red_where_it_broke_and_continues_there(world: World) -> None:
    llm = Script(Review=[RuntimeError("usage limit reached"), review()])
    events = world.run(llm)
    assert "error" in events[0]
    assert world.gh.values(world.item)["AI"] == "blocked"
    broken = world.now("manager")
    assert (broken.status, broken.fault, broken.repair) == (RED, TECHNICAL, REPAIR_RESUME)
    assert "usage limit reached" in broken.error and broken.step == 3
    assert world.last.outcome == "error"
    assert world.now("writer").status == GREEN  # what was done stays

    circle_repairs(world.room, lambda: world.gh, "someone/4")
    done = world.room.repair(REPAIR_RESUME, 1, requested_by="LifeOS manager")
    assert done["state"] == "done" and "run 1 continues at the manager" in done["result"]
    assert "AI" not in world.gh.values(world.item)  # the ticket is free: the team takes it
    again = Script()
    world.run(again)
    assert again.kinds == ["Review"]  # nothing is done twice
    assert world.last.number == 1 and world.last.outcome == "passed"
    assert "run_resumed" in world.kinds()


def test_a_run_broken_in_the_writer_continues_at_the_writer(world: World) -> None:
    world.run(Script(WriterLetter=[RuntimeError("timeout"), letter()]))
    broken = world.now("writer")
    assert (broken.status, broken.fault) == (RED, TECHNICAL)
    circle_repairs(world.room, lambda: world.gh, "someone/4")
    assert "continues at writer" in world.room.repair(REPAIR_RESUME, 1)["result"]
    again = Script()
    world.run(again)
    assert again.kinds == ["CvPart", "WriterLetter", "Review"]
    assert [s.status for s in world.room.store.history("writer", 1, 1)][:2] == [RED, GREEN]


def test_restarting_the_circle_begins_a_new_run(world: World) -> None:
    world.run(Script(WriterLetter=[RuntimeError("timeout"), letter()]))
    circle_repairs(world.room, lambda: world.gh, "someone/4")
    done = world.room.repair(REPAIR_RESTART, 1)
    assert "begins a new run" in done["result"]
    again = Script()
    world.run(again)
    assert again.kinds == ONE_PASS
    assert world.last.number == 2 and world.last.outcome == "passed"


def test_the_switch_chooses_between_writer_and_circle(tmp_path: Path) -> None:
    from lifeos.agents.workflows import build_workflows

    (tmp_path / "vault" / "ready").mkdir(parents=True)
    base = {"vault_root": tmp_path / "vault", "session_secret": "x" * 40,
            "files_dir": tmp_path / "files"}  # fmt: skip
    off = build_workflows(Settings(**base))["application-writer"]
    on = build_workflows(Settings(**base, application_circle=True))["application-writer"]
    assert "make_application_writer" in off.__qualname__
    assert "make_application_circle" in on.__qualname__


# -- looking at a run ---------------------------------------------------------------------------


def test_a_run_can_be_looked_at_as_it_was_after_any_step(world: World) -> None:
    llm = Script(Review=[review(point("letter"), writer=3)])
    llm.usage = Usage(0.05, 0, 1200)
    world.run(llm)
    view = world.room.run_view(1)
    assert view["ring"] == ["research", "writer"] and view["center"] == ["manager"]
    assert [(s["step"], s["agent"]) for s in view["steps"]] == [
        (1, "research"), (2, "writer"), (3, "manager"), (4, "writer"), (5, "manager"),
    ]  # fmt: skip
    assert view["live"] is False and view["working"] is None and view["lastStep"] == 5
    assert view["steps"][3]["rework"] is True and view["steps"][2]["decision"].startswith("back")
    assert view["run"]["outcome"] == "passed" and view["run"]["interview"] == 4
    assert [r["scores"]["writer"] for r in view["rounds"]] == [3]  # one review
    assert view["rounds"][0]["quality"] == 4

    then = world.room.run_view(1, step=2)
    # the agents' contracts (the order, not judged), and the two of the chain that lead in and out
    assert set(then["contracts"]) == {"research", "writer", "manager", "C2", "C3"}
    assert then["contracts"]["C2"]["status"] == GREEN and then["contracts"]["C3"]["status"] != GREEN
    assert then["contracts"]["writer"]["status"] == GREEN and then["rounds"] == []
    assert then["tokens"] < view["tokens"]
    after = world.room.run_view(1, step=3)
    assert after["contracts"]["writer"]["status"] == RED
    assert after["decisions"][0]["start"] == "writer"
    assert world.room.runs(1)[0]["number"] == 1


def test_runs_of_the_earlier_circles_are_still_shown(world: World) -> None:
    store = world.room.store

    def old_run(agents: tuple[str, ...], state: dict[str, Any] | None = None) -> int:
        run = store.start_run(CIRCLE, 1, world.room.now(), {"state": state} if state else {})
        for step, agent in enumerate(agents, start=1):
            store.add_event(1, "step_started", world.room.now(), run=run.number, step=step,
                            agent=agent, detail={})  # fmt: skip
            world.room.put(State(agent, 1, written=Check(GREEN), run=run.number, step=step),
                           fulfilled=True, kind=world.room.kind(agent))  # fmt: skip
        return run.number

    first = world.room.run_view(old_run(("research", "strategy", "cv", "letter")))
    assert first["ring"] == ["research", "strategy", "cv", "letter"]
    assert first["center"] == ["manager"] and first["contracts"]["strategy"]["status"] == GREEN
    # the circle of 2026-12-08 stored its ring, not its middle
    ring = ["research", "writer", "editor"]
    second = world.room.run_view(old_run(("research", "writer", "editor", "reader"),
                                         {"ring": ring}))  # fmt: skip
    assert second["ring"] == ring and second["center"] == ["reader", "manager"]
    assert second["contracts"]["reader"]["status"] == GREEN


# -- criteria and definitions (r45) ----------------------------------------------------------------


def criteria(world: World, contract: str) -> dict[str, dict[str, Any]]:
    shown = world.room.state_json(world.now(contract))
    return {c["id"]: c for c in shown["criteria"]}


def test_a_green_draft_says_why_it_is_green(world: World) -> None:
    world.run(Script())
    draft = criteria(world, "writer")
    assert {c["status"] for c in draft.values()} == {"passed"}
    assert draft["letter-words"]["text"] == (
        "The body of the cover letter has between 150 and 480 words (a safety net, not a target)."
    )
    assert draft["letter-words"]["value"] == "370" and draft["renders"]["value"]
    stored = draft["field-cv"]["value"]
    assert stored.startswith("applications/") and "state" in stored
    assert draft["reviewer-score"]["value"] == "score 4 of 5"
    notes = criteria(world, "research")
    assert notes["sources"]["status"] == "passed" and notes["sources"]["value"] == "1"
    reviewer = world.room.state_json(world.now("manager"))
    assert [d["path"] for d in reviewer["fields"]["definitions"]] == [
        "defaults/Applications/Application circle/Blocks/Research.md",
        "defaults/Applications/Application circle/Blocks/Writer.md",
        "defaults/Applications/Application circle/Blocks/Reviewer.md",
        "defaults/Applications/Blocks/Application circle.md",
    ]
    assert reviewer["fields"]["rubrics"][1]["path"].endswith("Contracts/A2 Draft.md")


def test_a_red_contract_names_the_criterion_and_what_to_do(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=100)
    world.run(Script())
    draft = criteria(world, "writer")
    assert draft["cv-fill"]["status"] == "failed" and draft["cv-fill"]["detail"] == FILL
    assert draft["cv-fill"]["repair"] == "restart-circle" and "comment" in draft["cv-fill"]["fix"]
    assert draft["letter-words"]["status"] == "passed"  # the other checks say they passed
    reviewer = criteria(world, "manager")
    assert (
        reviewer["checks-closed"]["status"] == "failed"
        and FILL in reviewer["checks-closed"]["detail"]
    )
    assert reviewer["budget"]["status"] == "passed"
    assert world.now("manager").repair == "restart-circle"  # the failed criterion's repair


def test_the_budget_is_a_criterion_of_the_reviewers_contract(world: World) -> None:
    llm = Script(Review=[review(point())])
    llm.usage = Usage(0.0, 0, 1000, list_usd=2.0)
    world.run(llm)
    reviewer = criteria(world, "manager")
    assert (
        reviewer["budget"]["status"] == "failed"
        and "budget of 5.00 €" in reviewer["budget"]["detail"]
    )
    assert "budget_eur" in reviewer["budget"]["fix"]


def test_thresholds_prompts_and_rubrics_come_from_the_vault(world: World) -> None:
    from lifeos.modules.room.definitions import DEFINITIONS_DIR, Definitions, write_defaults

    write_defaults(world.vault)
    inside = world.vault.root / DEFINITIONS_DIR / "Applications" / "Application circle"

    def edit(rel: str, old: str, new: str) -> None:
        path = inside / rel
        text = path.read_text(encoding="utf-8")
        assert old in text
        path.write_text(text.replace(old, new), encoding="utf-8")

    edit("Contracts/A2 Draft.md", "params: {min: 150, max: 480}", "params: {min: 300, max: 330}")
    first = "- After the first paragraph it is clear"
    edit("Contracts/A2 Draft.md", first, f"- Der erste Absatz sagt, warum.\n{first}")
    edit("Blocks/Research.md", "You research a company for a job application",
         "Look the company up for a job application")  # fmt: skip
    edit("Blocks/Reviewer.md", "model:\n", "model: test-reviewer-model\n")
    world.room.definitions = Definitions(world.vault)
    models: list[str] = []
    llm = Script(WriterLetter=[letter(320)])

    def make(agent: Any) -> Script:
        models.append(agent.model)
        return llm

    workflow = make_application_circle(None, world.room, world.files, make)
    team(world.gh, world.vault, "apps", {"application-writer": workflow}, git=FakeGit()).poll()
    assert llm.kinds == ONE_PASS  # 320 words pass now: the limits of the vault count
    assert "under 300 or over 330 words" in llm.prompts("WriterLetter")[0]
    assert llm.system("research").startswith("Look the company up")
    assert "Der erste Absatz sagt, warum." in llm.system("Review")
    assert "test-reviewer-model" in models
    draft = criteria(world, "writer")
    assert draft["letter-words"]["text"] == (
        "The body of the cover letter has between 300 and 330 words (a safety net, not a target)."
    )
    stored = world.now("writer").definition
    assert stored["store"] == "vault" and stored["knowledge"].endswith("Contracts/A2 Draft.md")
