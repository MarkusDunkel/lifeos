"""The application circle: research and a writer, a reviewer in the middle that reads with
fresh eyes and rewrites, one revision on failed fixed checks, limits, and resuming a broken run."""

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
from lifeos.modules.applications.circle import (
    ACCEPTED,
    EDITED,
    KEPT,
    READ_TOOLS,
    READ_TURNS,
    make_application_circle,
)
from lifeos.modules.applications.circle_parts import (
    Answer,
    Assessment,
    Assignment,
    Brief,
    Point,
    Review,
    ReviewNotes,
    ReviewPoint,
    Revision,
    WriterLetter,
    check_fill,
    check_words,
    clockwise,
    count_words,
    review_markdown,
)
from lifeos.modules.applications.facts import Facts
from lifeos.modules.applications.model import Letter
from lifeos.modules.applications.profile import KNOWLEDGE_DIR, LESSONS_FILE
from lifeos.modules.applications.writer import CvPart, FeedbackItem, Usage
from lifeos.modules.room.applications import circle_repairs
from lifeos.modules.room.contracts import (
    GREEN,
    RED,
    REPAIR_RESTART,
    REPAIR_RESUME,
    TECHNICAL,
    Check,
    State,
)
from lifeos.modules.room.service import CIRCLE, Room
from lifeos.modules.room.store import RoomStore

ONE_PASS = ["research", "CvPart", "WriterLetter", "ReviewNotes", "Revision"]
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


def notes(*points: str, invite: int = 3) -> ReviewNotes:
    return ReviewNotes(
        invite=invite, judgement="Der Brief ist auf die Stelle geschrieben.",
        points=[ReviewPoint(point=p, why="der Leser stolpert")
                for p in (points or ("Einstieg konkreter",))],
    )  # fmt: skip


def fresh(words: int = 300, word: str = "Frisch", invite: int = 3, taken: bool = True,
          sheet: str = "") -> Revision:  # fmt: skip
    """The writer's revision after the review (the name is kept from the rewriting editor)."""
    return Revision(
        answers=[Answer(point=1, taken=taken, why="stimmt, der Einstieg war allgemein")],
        headline="Data Engineer – SQL und Python", profile="Baut Datenmodelle, die halten.",
        letter=letter(words, word=word).letter, project_sheet=sheet,
    )  # fmt: skip


def applied(number: int) -> FeedbackItem:
    return FeedbackItem(number=number, comment="kürzer", applied=True, understood="gekürzt",
                        general=False)  # fmt: skip


class Script:
    """A scripted model: one queue of answers per kind of call; the last answer of a queue
    is given again and again; an exception in a queue is raised once."""

    def __init__(self, **queues: list[Any]) -> None:
        self.queues: dict[str, list[Any]] = {
            "CvPart": [cv()], "WriterLetter": [letter()], "ReviewNotes": [notes()],
            "Revision": [fresh()],
            "Brief": [Brief(assignments=[])],
        } | queues  # fmt: skip
        self.calls: list[tuple[str, str, str]] = []
        self.images: dict[str, int] = {}
        self.talks: list[tuple[str, Any]] = []
        self.usage = Usage(0.05, 0)
        self.facts: list[Facts] = [Facts()]  # what the web holds; the last one stays
        self.lookups: list[str] = []

    def lookup(self, system: str, prompt: str, schema: type, max_searches: int, effort: str):
        assert schema is Facts and "{" not in system
        self.lookups.append(prompt)
        return self.facts.pop(0) if len(self.facts) > 1 else self.facts[0], Usage()

    def research(self, system: str, prompt: str, max_searches: int, effort: str):
        self.calls.append(("research", system, prompt))
        return "Beispiel AG builds data platforms.\n\nSources: https://example.org", Usage(0.05, 2)

    def parse(self, system: str, prompt: str, schema: type, effort: str, images=None,
              conversation=None):  # fmt: skip
        self.talks.append((schema.__name__, conversation))
        self.calls.append((schema.__name__, system, prompt))
        self.images[schema.__name__] = len(images or [])
        queue = self.queues[schema.__name__]
        out = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(out, Exception):
            raise out
        if conversation is not None:  # as the real models do: the conversation goes on
            conversation.turns += 1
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
              conversation=None, **given: Any):  # fmt: skip
        self.given.append((schema.__name__, given))
        return super().parse(system, prompt, schema, effort, images=images,
                             conversation=conversation)  # fmt: skip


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

    @property
    def report(self) -> str:
        """The full report, which the ticket only links."""
        return next(self.vault.root.rglob("Notes.md")).read_text(encoding="utf-8")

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


def test_research_writes_the_reviewer_gives_points_and_the_writer_weighs_them(world: World) -> None:
    llm = Script()
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert world.gh.values(world.item) == {"Status": "In Review"}
    assert llm.kinds == ONE_PASS
    # the writer reads the knowledge folder in full
    for kind in ("CvPart", "WriterLetter"):
        system = llm.system(kind)
        assert f'<knowledge>\n<file path="{KNOWLEDGE_DIR}/Applicant.md">' in system
        assert "Write concretely." in system
        places = system.split("<places>\n")[-1].split("</places>")[0]
        assert "This run has no file tools" in places and f"yours to change: `{FOLDER}`" in places
        assert "<earlier_comments>" not in llm.prompts(kind)[0]  # the owner said nothing yet
    # the reviewer reads as a stranger: the posting and the two documents, nothing else
    reviewer, given = llm.system("ReviewNotes"), llm.prompts("ReviewNotes")[0]
    assert "<knowledge>" not in reviewer and "Write concretely." not in reviewer
    assert "<master_cv>" not in reviewer and "<rubric" not in reviewer
    assert "<posting>" in given and "<cv>" in given and "<letter>" in given
    assert "<research>" not in given and "<owner_feedback>" not in given
    assert "Wort Wort" in given and llm.images["ReviewNotes"] == 0
    assert "<previous_draft>" not in llm.prompts("WriterLetter")[0]

    run = world.last
    assert (run.outcome, run.stop_reason) == ("passed", EDITED)
    assert world.now("research").status == GREEN and world.now("research", 1).step == 1
    writer = world.now("writer")
    assert writer.status == GREEN and writer.read.reason == "taken over by Reviewer"
    assert writer.fields["words"] == 370 and writer.fields["plan"].startswith("SQL")
    assert writer.fields["pages"] == {"letter": 1, "cv": 1} and writer.fields["fill"] is None
    reviewer_state = world.now("manager")
    assert reviewer_state.status == GREEN
    assert reviewer_state.fields["decision"] == f"{EDITED}: to the owner"
    assert reviewer_state.fields["goal"]["invite"] == 3
    for key in ("judgement", "cv", "letter"):
        assert reviewer_state.fields[key]["rev"]

    # what goes to the owner is the writer's revision: its letter and the head of the CV
    sent = world.sent_draft()
    assert sent["letter"]["paragraphs"][0].startswith("Frisch")
    assert sent["cv"]["headline"] == "Data Engineer – SQL und Python"
    assert sent["cv"]["profile"] == "Baut Datenmodelle, die halten."
    assert sent["cv"]["positions"] == json.loads(cv().cv.model_dump_json())["positions"]

    order, result = world.room.current("C2", 1), world.room.current("C3", 1)
    assert order.status == GREEN and "taken by run 1" in order.read.reason
    assert result.status == GREEN and result.fields["outcome"] == EDITED
    pdf = world.files.resolve(result.fields["cv_pdf"]["path"])
    assert pdf.read_bytes().startswith(b"%PDF") and "/runs/1/" in result.fields["cv_pdf"]["path"]

    folder = world.vault.resolve(FOLDER)
    assert (folder / "CV.md").is_file() and (folder / "review.yaml").is_file()
    assert (folder / "first-draft-letter.md").read_text(encoding="utf-8").count("Frisch") > 0
    report = world.report
    assert "1 point(s), the writer took 1" in report and "invited the draft 3/5" in report
    assert "Der Brief ist auf die Stelle geschrieben." in report
    assert "1. Einstieg konkreter → taken: stimmt, der Einstieg war allgemein" in report
    # the points go back to the same writer, in the conversation it wrote the letter in
    talks = dict(llm.talks)
    assert talks["WriterLetter"] is not None and talks["Revision"] is talks["WriterLetter"]
    assert talks["ReviewNotes"] is None and talks["Revision"].turns == 2
    ask = llm.prompts("Revision")[0]
    assert "<review>" in ask and "Einstieg konkreter" in ask and "<posting>" not in ask
    kinds = world.kinds()
    assert kinds[0] == "run_started" and kinds[-1] == "run_ended"
    assert kinds.count("step_started") == 3 and "tokens" in kinds


def test_the_writer_corrects_its_own_fixed_checks(world: World) -> None:
    llm = Script(WriterLetter=[letter(142), letter(370)])
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "WriterLetter", "WriterLetter", *ONE_PASS[3:]]
    assert "142 words" in llm.prompts("WriterLetter")[1]  # the second try is told what failed
    assert world.last.outcome == "passed" and world.kinds().count("retry") == 1


def test_the_reviewer_corrects_its_own_fixed_checks(world: World) -> None:
    llm = Script(Revision=[fresh(142), fresh()])
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "Revision"]
    second = llm.prompts("Revision")[1]
    assert "142 words" in second and "<review>" not in second  # same conversation: only the news
    assert (world.last.outcome, world.last.stop_reason) == ("passed", EDITED)
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Frisch")


def test_a_fresh_read_that_keeps_failing_leaves_the_writers_draft(world: World) -> None:
    llm = Script(Revision=[fresh(142)])
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "Revision", "Revision"]  # three tries
    assert (world.last.outcome, world.last.stop_reason) == ("passed", KEPT)
    sent = world.sent_draft()
    assert sent["letter"]["paragraphs"][0].startswith("Wort")  # the writer's letter
    assert sent["cv"]["headline"] == cv().cv.headline
    assert world.now("manager").status == GREEN
    assert "142 words" in world.now("manager").fields["decision"]
    assert "the writer's revision failed the fixed" in world.report


def test_a_thin_second_page_is_corrected_by_the_writer(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=1)
    llm = Script()
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "CvPart", "WriterLetter", "ReviewNotes", "Revision"]
    assert "the second page is filled only 20% down" in llm.prompts("CvPart")[1]
    assert world.last.outcome == "passed"


def test_what_the_writer_cannot_fix_goes_back_once_and_ends_red(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=100)
    llm = Script()
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]  # it still goes to the owner
    # three tries, then back to the writer once, which tries three times again; nobody reads
    # a draft that fails the fixed checks
    assert llm.kinds == ["research", "CvPart", "CvPart", "CvPart", "WriterLetter",
                         "CvPart", "CvPart", "CvPart"]  # fmt: skip
    assert FILL in llm.prompts("CvPart")[3]
    run = world.last
    assert (run.outcome, run.stop_reason) == (
        "red",
        "the fixed checks still fail after the revision",
    )
    reviewer = world.now("manager")
    assert reviewer.status == RED and FILL in reviewer.reason
    result = world.room.current("C3", 1)
    assert result.status == GREEN and "open findings" in result.note  # handed over anyway
    report = world.report
    assert "stopped with open findings (the fixed checks still fail after the revision)" in report
    assert "**Still open**" in report and FILL in report


def test_the_budget_stops_before_the_revision(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=100)
    llm = Script()
    llm.usage = Usage(0.0, 0, 1000, list_usd=2.0)  # the subscription bills nothing
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "CvPart", "CvPart", "WriterLetter"]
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
    # research stays
    assert revised.kinds == ["Brief", "CvPart", "WriterLetter", "ReviewNotes", "Revision"]
    assert "<previous_draft>" in revised.prompts("WriterLetter")[0]
    # the reviewer knows what the owner asked for, so it does not argue against it
    given = revised.prompts("ReviewNotes")[0]
    assert "Betone SQL stärker." in given and "the owner's own comments" in given
    assert "<previous_draft>" not in given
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
    assert llm.kinds == ["Brief", "research", "CvPart", "WriterLetter", "ReviewNotes", "Revision"]
    assert "these are yours to apply: 1" in llm.prompts("research")[0]


def test_a_comment_nobody_applied_is_a_point_for_the_revision(world: World) -> None:
    world.gh.add_comment("I1", "Betone SQL stärker.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="focus")])
    llm = Script(Brief=[brief], WriterLetter=[letter(), letter(feedback=[applied(1)])])
    world.run(llm)
    # it goes back to the writer once before anybody reads the draft
    assert llm.kinds == ["Brief", "research", "CvPart", "WriterLetter",
                         "CvPart", "WriterLetter", "ReviewNotes", "Revision"]  # fmt: skip
    assert "comment 1 of the owner was not applied" in llm.prompts("WriterLetter")[1]
    assert world.last.outcome == "passed"


def test_a_model_with_file_tools_may_read_the_vault_while_it_writes(world: World) -> None:
    llm = ReadingScript()
    world.run(llm)
    assert [kind for kind, _ in llm.given] == ["CvPart", "WriterLetter", "ReviewNotes", "Revision"]
    reading = {"tools": READ_TOOLS, "workdir": world.vault.root, "max_turns": READ_TURNS}
    assert llm.given[0][1] == reading and llm.given[1][1] == reading
    assert READ_TOOLS == ("Read", "Glob", "Grep")  # nothing that writes
    assert llm.given[2][1] == {}  # the reviewer reads only what it is given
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
    assert "Kein Konjunktiv" not in llm.system("ReviewNotes")  # the reviewer has no knowledge
    for kind in ("CvPart", "WriterLetter"):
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
    report = world.report
    assert f"**Noted for every future application** (`{LESSONS_FILE}`)\n- {lesson}" in report
    assert "Proposals in the inbox" not in report
    assert [i["title"] for i in world.gh.issues.values()] == ["Beispiel AG – Data Engineer"]
    # the next run has it in its knowledge and does not write it down twice
    world.gh.add_comment("I1", "Schluss kürzer.")
    world.again()
    again = Script(Brief=[brief], WriterLetter=[letter(feedback=[read])])
    world.run(again)
    assert lesson in again.system("CvPart") and lesson not in again.system("ReviewNotes")
    assert world.vault.resolve(LESSONS_FILE).read_text(encoding="utf-8").count(lesson) == 1
    assert "Noted for every future application" not in world.report


# -- breaking and resuming ----------------------------------------------------------------------


def test_a_broken_run_is_red_where_it_broke_and_continues_there(world: World) -> None:
    llm = Script(Revision=[RuntimeError("usage limit reached"), fresh()])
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
    assert again.kinds == ["ReviewNotes", "Revision"]  # the writer's work is not done twice
    # the writer's conversation is gone after the break: it gets its task and its version again
    ask = again.prompts("Revision")[0]
    assert "<your_version>" in ask and "<posting>" in ask and "<review>" in ask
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
    assert again.kinds == ["CvPart", "WriterLetter", "ReviewNotes", "Revision"]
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


def test_a_run_can_be_looked_at_as_it_was_after_any_step(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=3)  # the first CV fails, the revision passes
    llm = Script()
    llm.usage = Usage(0.05, 0, 1200)
    world.run(llm)
    view = world.room.run_view(1)
    assert view["ring"] == ["research", "writer"] and view["center"] == ["manager"]
    assert [(s["step"], s["agent"]) for s in view["steps"]] == [
        (1, "research"), (2, "writer"), (3, "manager"), (4, "writer"), (5, "manager"),
    ]  # fmt: skip
    assert view["live"] is False and view["working"] is None and view["lastStep"] == 5
    assert view["steps"][3]["rework"] is True and view["steps"][2]["decision"].startswith("back")
    assert view["run"]["outcome"] == "passed" and view["run"]["interview"] == 3
    assert [r["start"] for r in view["rounds"]] == ["writer", None]

    then = world.room.run_view(1, step=2)
    # the agents' contracts (the order, not judged), and the two of the chain that lead in and out
    assert set(then["contracts"]) == {"research", "writer", "manager", "C2", "C3"}
    assert then["contracts"]["C2"]["status"] == GREEN and then["contracts"]["C3"]["status"] != GREEN
    assert then["contracts"]["writer"]["status"] == RED and then["rounds"] == []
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
    assert "reviewer-score" not in draft  # the reviewer does not score any more
    notes = criteria(world, "research")
    assert notes["sources"]["status"] == "passed" and notes["sources"]["value"] == "1"
    reviewer = world.room.state_json(world.now("manager"))
    assert [d["path"] for d in reviewer["fields"]["definitions"]] == [
        "defaults/Applications/Application circle/Blocks/Research.md",
        "defaults/Applications/Application circle/Blocks/Writer.md",
        "defaults/Applications/Application circle/Blocks/Reviewer.md",
        "defaults/Applications/Blocks/Application circle.md",
    ]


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


def test_the_budget_is_a_criterion_of_the_reviewers_contract(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thin_second_page(monkeypatch, times=100)
    llm = Script()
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
    edit("Blocks/Research.md", "You research a company for a job application",
         "Look the company up for a job application")  # fmt: skip
    edit("Blocks/Reviewer.md", "model:\n", "model: test-reviewer-model\n")
    edit("Blocks/Reviewer.md", "Would you invite him for this posting?", "Würdest du ihn einladen?")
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
    assert "Würdest du ihn einladen?" in llm.system("ReviewNotes")
    assert "test-reviewer-model" in models
    draft = criteria(world, "writer")
    assert draft["letter-words"]["text"] == (
        "The body of the cover letter has between 300 and 330 words (a safety net, not a target)."
    )
    stored = world.now("writer").definition
    assert stored["store"] == "vault" and stored["knowledge"].endswith("Contracts/A2 Draft.md")


def test_the_writer_may_decline_a_point(world: World) -> None:
    llm = Script(ReviewNotes=[notes("Masterarbeit als Python-Beleg")],
                 Revision=[fresh(370, word="Wort", taken=False)])  # fmt: skip
    world.run(llm)
    assert (world.last.outcome, world.last.stop_reason) == ("passed", EDITED)
    report = world.report
    assert "the writer took 0" in report and "1. Masterarbeit als Python-Beleg → declined" in report
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Wort")


def test_without_points_the_writers_draft_goes_out_as_it_is(world: World) -> None:
    llm = Script(ReviewNotes=[ReviewNotes(invite=5, judgement="Würde ich einladen.", points=[])])
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "WriterLetter", "ReviewNotes"]
    assert (world.last.outcome, world.last.stop_reason) == ("passed", ACCEPTED)
    assert world.sent_draft()["cv"]["headline"] == cv().cv.headline


def test_a_line_that_breaks_badly_is_asked_about_once_and_never_fails(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    lonely = 'CV: a text breaks badly, its last line holds only "Docker" (…mit / Docker)'
    monkeypatch.setattr(circle_module, "check_lines", lambda found: [lonely])
    llm = Script()
    world.run(llm)
    assert llm.kinds == ["research", "CvPart", "CvPart", "WriterLetter", "ReviewNotes",
                         "Revision", "Revision"]  # fmt: skip
    assert lonely in llm.prompts("CvPart")[1] and lonely in llm.prompts("Revision")[1]
    assert (world.last.outcome, world.last.stop_reason) == ("passed", EDITED)


def test_the_revision_may_change_cv_points_and_names_what_it_cut(world: World) -> None:
    first = cv().cv.positions[0]
    point = first.bullets[0].model_copy(update={"text": "Mitarbeit an der KI-Governance"})
    changed = first.model_copy(update={"bullets": [point, *first.bullets[1:]]})
    revision = fresh().model_copy(
        update={"positions": [changed], "cut": ["den SQL-Satz: Platz für den neuen Absatz"]}
    )
    llm = Script(Revision=[revision])
    world.run(llm)
    assert "<cv_selection>" in llm.prompts("Revision")[0]
    sent = world.sent_draft()
    assert sent["cv"]["positions"][0]["bullets"][0]["text"] == "Mitarbeit an der KI-Governance"
    assert [p["id"] for p in sent["cv"]["positions"]] == [p.id for p in cv().cv.positions]
    report = world.report
    assert "What the writer cut without a point" in report
    assert "- den SQL-Satz: Platz für den neuen Absatz" in report
