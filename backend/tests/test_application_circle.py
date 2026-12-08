"""The application circle: writer, editor and research in the ring, reader and manager in the
middle, limits, and resuming a broken run."""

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
from lifeos.modules.applications.circle import make_application_circle
from lifeos.modules.applications.circle_parts import (
    Assessment,
    Assignment,
    Brief,
    BulletEdit,
    Change,
    Edit,
    Fix,
    Followed,
    Reading,
    Verdict,
    Weak,
    WriterLetter,
    apply_edit,
    check_words,
    clockwise,
    count_words,
)
from lifeos.modules.applications.model import Letter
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
    TYPES,
    Check,
    State,
)
from lifeos.modules.room.service import CIRCLE, Room
from lifeos.modules.room.store import RoomStore

AGENTS = ("research", "writer", "editor")
ONE_PASS = ["research", "CvPart", "WriterLetter", "Edit", "Reading", "Verdict"]


def paragraphs(words: int, word: str) -> list[str]:
    third = words // 3
    return [" ".join([word] * n) for n in (third, third, words - 2 * third)]


def cv(feedback: list[FeedbackItem] | None = None) -> CvPart:
    return CvPart(language="de", cv=draft().cv, notes=EMPTY_NOTES, feedback=feedback or [])


def letter(words: int = 370, feedback: list[FeedbackItem] | None = None) -> WriterLetter:
    return WriterLetter(
        letter=Letter(recipient=["Beispiel AG"], subject="Bewerbung als Data Engineer",
                      salutation="Sehr geehrte Damen und Herren,",
                      paragraphs=paragraphs(words, "Wort")),
        notes=EMPTY_NOTES,
        feedback=feedback or [],
        plan="SQL-Modelle zuerst, dann Pipelines.",
    )  # fmt: skip


def edit(words: int = 370, word: str = "Satz", parts: int = 3,
         feedback: list[FeedbackItem] | None = None) -> Edit:  # fmt: skip
    return Edit(
        paragraphs=paragraphs(words, word)[:parts],
        headline="Data Engineering & Analytics",
        profile="Ingenieurin, die Daten verständlich macht.",
        bullets=[BulletEdit(base="acme-sql", text="SQL-Modelle für Analysen")],
        changes=[Change(where="CV, profile", before="mit Erfahrung in Daten",
                        after="die Daten verständlich macht", why="konkreter")],
        notes=EMPTY_NOTES,
        feedback=feedback or [],
    )  # fmt: skip


def reading(invite: int = 4, *weak: Weak) -> Reading:
    return Reading(impression="Solide Datenfrau.", strongest="SQL-Modelle", weak=list(weak),
                   questions=["Welche Modelle?"], invite=invite, why="passt")  # fmt: skip


def weak(kind: str = "content", where: str = "letter, paragraph 1") -> Weak:
    return Weak(where=where, quote="Wort Wort", problem="sagt nichts", kind=kind)  # type: ignore[arg-type]


def verdict(restart: str = "none", quality: int = 4, document: str = "both",
            followed: tuple[bool, ...] = (), **scores: int) -> Verdict:  # fmt: skip
    def fixes(a: str) -> list[Fix]:
        if scores.get(a, 5) >= 4:
            return []
        return [Fix(document=document, text=f"improve the {a}")]  # type: ignore[arg-type]

    assessments = [
        Assessment(agent=a, score=scores.get(a, 5), passed=scores.get(a, 5) >= 4,  # type: ignore[arg-type]
                   findings=[f"{a} is weak"] if scores.get(a, 5) < 4 else [], fixes=fixes(a))
        for a in AGENTS
    ]  # fmt: skip
    return Verdict(assessments=assessments, quality=quality, defensible=True,
                   summary="Stands well.", restart_from=restart,  # type: ignore[arg-type]
                   reader=[Followed(point=i, follow=f, why="ok")
                           for i, f in enumerate(followed, 1)])  # fmt: skip


def applied(number: int) -> FeedbackItem:
    return FeedbackItem(number=number, comment="kürzer", applied=True, understood="gekürzt",
                        general=False, proposal_title="", proposal_body="")  # fmt: skip


class Script:
    """A scripted model: one queue of answers per kind of call; the last answer of a queue
    is given again and again; an exception in a queue is raised once."""

    def __init__(self, **queues: list[Any]) -> None:
        self.queues: dict[str, list[Any]] = {
            "CvPart": [cv()], "WriterLetter": [letter()], "Edit": [edit()],
            "Reading": [reading()], "Verdict": [verdict()], "Brief": [Brief(assignments=[])],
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


# -- fixed checks -------------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "ok"), [(342, False), (350, True), (400, True), (412, False)])
def test_letter_body_must_have_350_to_400_words(words: int, ok: bool) -> None:
    text = letter(words).letter
    assert count_words(text) == words  # address, subject and greeting do not count
    problems = check_words(text)
    assert (problems == []) is ok
    if not ok:
        assert f"{words} words" in problems[0]


def test_the_editor_changes_language_and_nothing_else() -> None:
    before = draft()
    after, problems = apply_edit(before, edit(word="Satz"))
    assert problems == []
    assert after.letter.paragraphs[0].startswith("Satz")
    assert after.cv.profile == "Ingenieurin, die Daten verständlich macht."
    assert after.cv.positions[0].bullets[0].text == "SQL-Modelle für Analysen"
    # what is said and chosen stays: recipient, subject, entries and the points' sources
    assert after.letter.subject == before.letter.subject
    assert after.letter.recipient == before.letter.recipient
    assert [b.base for p in after.cv.positions for b in p.bullets] == ["acme-sql"]
    assert before.letter.paragraphs[0].startswith("Absatz")  # the writer's draft is untouched

    numbered = edit()
    numbered.paragraphs = [f"[{i}] Satz." for i in range(1, 4)]
    assert apply_edit(before, numbered)[0].letter.paragraphs == ["Satz."] * 3

    shorter, problems = apply_edit(before, edit(parts=2))
    assert shorter.letter.paragraphs == before.letter.paragraphs
    assert problems == ["letter: the edit has 2 paragraphs, the letter has 3; keep their number"]
    invented = edit()
    invented.bullets.append(BulletEdit(base="acme-kubernetes", text="Kubernetes"))
    assert apply_edit(before, invented)[1] == [
        "CV: the edit names points the CV does not show: acme-kubernetes"
    ]


def test_the_order_is_clockwise() -> None:
    assert clockwise("research") == ["research", "writer", "editor"]
    assert clockwise("writer") == ["writer", "editor"]
    assert clockwise("editor") == ["editor"]


# -- a run --------------------------------------------------------------------------------------


def test_three_agents_write_a_reader_reads_and_the_manager_accepts(world: World) -> None:
    llm = Script(Verdict=[verdict(followed=(True,))], Reading=[reading(4, weak("language"))])
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert world.gh.values(world.item) == {"Status": "In Review"}
    assert llm.kinds == ONE_PASS
    # the writer learns from the sent applications; so do the editor and the manager
    assert "<example_cvs>" in llm.system("CvPart")
    assert "<example_letters>" in llm.system("WriterLetter")
    assert "<example_letters>" in llm.system("Edit")
    manager = llm.system("Verdict")
    assert "<example_letters>" in manager and "<example_cvs>" in manager
    assert "<rubric_writer>" in manager and "<rubric_editor>" in manager
    assert "<reader>" in llm.prompts("Verdict")[0] and "<changes>" in llm.prompts("Verdict")[0]
    # the reader reads like the company: rendered pages, no master CV, no guide, no examples
    reader = llm.system("Reading") + llm.prompts("Reading")[0]
    assert "<master_cv>" not in reader and "<example_letters>" not in reader
    assert llm.images["Reading"] >= 2 and llm.images["Verdict"] >= 2
    # a run without comments writes afresh: no earlier draft to lean on
    assert "<previous_draft>" not in llm.prompts("WriterLetter")[0]

    run = world.last
    assert (run.outcome, run.stop_reason) == ("passed", "accepted")
    for step, agent in enumerate(AGENTS, start=1):
        state = world.now(agent)
        assert state.status == GREEN and state.read.reason == "Manager: score 5 of 5"
        assert world.now(agent, step).step == step  # as it was right after its own step
    writer, editor = world.now("writer"), world.now("editor")
    assert writer.fields["words"] == 370 and writer.fields["plan"].startswith("SQL")
    assert writer.fields["pages"] == {"letter": 1, "cv": 1}
    assert editor.fields["changed"] == 1 and editor.fields["changes"]["rev"]
    reader_state = world.now("reader")
    assert reader_state.status == GREEN and reader_state.fields["invite"] == 4
    assert reader_state.read.reason == "Manager follows 1 of 1 points"
    assert reader_state.fields["followed"][0]["follow"] is True
    assert world.now("manager").fields["decision"].startswith("accepted")
    assert world.now("manager").fields["goal"]["quality"] == 4
    assert world.now("manager").fields["rubrics"][0]["rev"]  # which state of the rubric

    order, result = world.room.current("C2", 1), world.room.current("C3", 1)
    assert order.status == GREEN and "taken by run 1" in order.read.reason
    assert result.status == GREEN and result.fields["outcome"] == "accepted"
    pdf = world.files.resolve(result.fields["cv_pdf"]["path"])
    assert pdf.read_bytes().startswith(b"%PDF") and "/runs/1/" in result.fields["cv_pdf"]["path"]

    folder = world.vault.resolve(FOLDER)
    assert (folder / "CV.md").is_file() and (folder / "review.yaml").is_file()
    assert not (folder / "Strategy.md").exists()
    sent = world.sent_draft()  # what goes to review is the edited draft
    assert sent["letter"]["paragraphs"][0].startswith("Satz")
    assert sent["cv"]["profile"] == "Ingenieurin, die Daten verständlich macht."
    report = world.gh.comments[-1][1]
    assert "accepted by the manager after 1 round" in report
    assert "reader would invite 4/5" in report and "as good as the sent ones 4/5" in report
    assert "Research 5 · Writer 5 · Editor 5" in report
    kinds = world.kinds()
    assert kinds[0] == "run_started" and kinds[-1] == "run_ended"
    assert kinds.count("step_started") == 5 and "tokens" in kinds


def test_writer_and_editor_correct_their_own_fixed_checks(world: World) -> None:
    llm = Script(WriterLetter=[letter(342), letter(370)], Edit=[edit(parts=2), edit()])
    world.run(llm)
    assert llm.kinds.count("WriterLetter") == 2 and llm.kinds.count("Edit") == 2
    assert "342 words" in llm.prompts("WriterLetter")[1]  # the second try is told what failed
    assert "keep their number" in llm.prompts("Edit")[1]
    assert llm.kinds.count("Verdict") == 1 and world.last.outcome == "passed"
    assert world.kinds().count("retry") == 2


def test_language_goes_back_to_the_editor_alone(world: World) -> None:
    llm = Script(Verdict=[verdict("editor", editor=3), verdict()],
                 Edit=[edit(word="Erst"), edit(word="Dann")])  # fmt: skip
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "Edit", "Reading", "Verdict"]
    second = llm.prompts("Edit")[1]
    assert "improve the editor" in second  # the manager's fix, word for word
    assert "Erst Erst" in second  # it works on from its own last edit
    judged = world.now("editor", 5)  # after the manager's first judgement
    assert (judged.status, judged.fault, judged.reason) == (RED, QUALITY, "Manager: editor is weak")
    assert judged.repair == REPAIR_RESUME
    assert world.now("writer").status == GREEN  # the writer's work stays
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Dann")
    assert "after 2 round" in world.gh.comments[-1][1]


def test_content_goes_back_to_the_writer_and_then_the_editor(world: World) -> None:
    llm = Script(Verdict=[verdict("writer", document="letter", writer=2), verdict()])
    world.run(llm)
    # only the document the fix names is written again; the editor follows it
    assert llm.kinds == [*ONE_PASS, "WriterLetter", "Edit", "Reading", "Verdict"]
    assert "improve the writer" in llm.prompts("WriterLetter")[1]
    void = world.now("editor", 6)  # the draft changed: the edit built on it is void
    assert (void.status, void.note) == (GREY, "invalid since step 6")
    first, second = world.last.data["state"]["verdicts"]
    assert first["start"] == "writer" and first["scores"]["writer"] == 2
    assert second["start"] is None and world.last.outcome == "passed"


def test_a_missing_company_fact_goes_back_to_research(world: World) -> None:
    llm = Script(Verdict=[verdict("research", research=3), verdict()])
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "research", "CvPart", "WriterLetter", "Edit", "Reading",
                         "Verdict"]  # fmt: skip
    assert "<manager_findings>" in llm.prompts("research")[1]
    assert "improve the research" in llm.prompts("research")[1]


def test_the_reader_has_a_say_even_when_the_manager_accepts(world: World) -> None:
    llm = Script(Reading=[reading(3, weak("content")), reading(4)])
    world.run(llm)
    # the manager said "none", but the reader would not invite: back to the writer
    assert llm.kinds == [*ONE_PASS, "WriterLetter", "Edit", "Reading", "Verdict"]
    assert "the reader: letter, paragraph 1" in llm.prompts("WriterLetter")[1]
    assert world.last.data["state"]["verdicts"][0]["start"] == "writer"
    assert world.last.outcome == "passed"


def test_language_points_of_the_reader_go_to_the_editor(world: World) -> None:
    llm = Script(Reading=[reading(3, weak("language")), reading(4)])
    world.run(llm)
    assert llm.kinds == [*ONE_PASS, "Edit", "Reading", "Verdict"]
    assert "the reader: letter, paragraph 1" in llm.prompts("Edit")[1]


def test_a_draft_weaker_than_the_sent_ones_is_not_accepted(world: World) -> None:
    llm = Script(Verdict=[verdict(quality=3), verdict()], Reading=[reading(4, weak("content"))])
    world.run(llm)
    assert llm.kinds.count("Verdict") == 2 and world.last.number == 1
    assert world.last.data["state"]["verdicts"][0]["start"] == "writer"


def test_the_circle_stops_after_three_rounds_and_still_goes_to_review(world: World) -> None:
    llm = Script(Verdict=[verdict("editor", quality=2, editor=2),
                          verdict("editor", quality=3, editor=3),
                          verdict("editor", quality=3, editor=2, writer=3)])  # fmt: skip
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert world.gh.values(world.item) == {"Status": "In Review"}
    assert llm.kinds.count("Verdict") == 3
    run = world.last
    assert (run.outcome, run.stop_reason) == ("red", "limit of 3 rounds reached")
    manager = world.now("manager")
    assert manager.status == RED and "open at Writer, Editor" in manager.reason
    result = world.room.current("C3", 1)
    assert result.status == GREEN and "open findings" in result.note  # handed over anyway
    report = world.gh.comments[-1][1]
    assert "stopped with open findings (limit of 3 rounds reached)" in report
    assert "Editor: improve the editor" in report


def test_the_circle_stops_when_a_round_brings_no_improvement(world: World) -> None:
    llm = Script(Verdict=[verdict("editor", quality=3, editor=3)])
    world.run(llm)
    assert llm.kinds.count("Verdict") == 2
    assert world.last.stop_reason == "no improvement over the round before"


def test_the_best_draft_goes_to_review_when_a_later_round_is_worse(world: World) -> None:
    llm = Script(Verdict=[verdict("editor", quality=4, editor=3), verdict("editor", quality=2)],
                 Edit=[edit(word="Gut"), edit(word="Schlechter")])  # fmt: skip
    world.run(llm)
    assert world.last.stop_reason == "no improvement over the round before"
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Gut")
    assert world.last.data["state"]["best"]["round"] == 1


def test_the_circle_stops_at_the_budget_counted_at_list_price(world: World) -> None:
    llm = Script(Verdict=[verdict("editor", quality=3, editor=3)])
    llm.usage = Usage(0.0, 0, 1000, list_usd=2.0)  # the subscription bills nothing
    world.run(llm)
    assert llm.kinds.count("Verdict") == 1
    assert world.last.stop_reason == "budget of 5.00 € reached"
    assert world.last.cost_eur > 5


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
    assert revised.kinds == ["Brief", "CvPart", "WriterLetter", "Edit", "Reading", "Verdict"]
    assert "<previous_draft>" in revised.prompts("WriterLetter")[0]
    assert "<previous_draft>" in revised.prompts("Edit")[0]  # the editor keeps what was read
    assert world.now("research").note == "taken over from the previous run"


def test_a_comment_on_language_starts_the_revision_at_the_editor(world: World) -> None:
    world.run(Script())
    world.gh.add_comment("I1", "Das Wort 'spannend' bitte streichen.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="editor", why="a word")])
    llm = Script(Brief=[brief], Edit=[edit(feedback=[applied(1)])])
    world.run(llm)
    assert llm.kinds == ["Brief", "Edit", "Reading", "Verdict"]  # research and writer stay
    assert "these are yours to apply: 1" in llm.prompts("Edit")[0]
    assert world.now("writer").note == "taken over from the previous run"
    rows = world.now("manager").fields["comments"]
    assert rows == [{"n": 1, "text": "Das Wort 'spannend' bitte streichen.", "agent": "Editor",
                     "applied": True}]  # fmt: skip
    assert world.now("editor").fields["comments"][0]["understood"] == "gekürzt"
    assert world.last.number == 2 and world.last.outcome == "passed"


def test_a_comment_nobody_applied_sends_the_work_back_without_asking_the_model(
    world: World,
) -> None:
    world.gh.add_comment("I1", "Betone SQL stärker.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="focus")])
    llm = Script(Brief=[brief], WriterLetter=[letter(), letter(feedback=[applied(1)])])
    world.run(llm)
    # the reader does not read and the manager does not judge while a fixed check fails
    assert llm.kinds == ["Brief", "research", "CvPart", "WriterLetter", "Edit",
                         "CvPart", "WriterLetter", "Edit", "Reading", "Verdict"]  # fmt: skip
    assert "comment 1 of the owner was not applied" in llm.prompts("WriterLetter")[1]
    assert world.last.data["state"]["verdicts"][0]["fixed"] == {
        "writer": ["comment 1 of the owner was not applied"]
    }
    assert world.now("reader", 5) is None  # nothing was read in the first pass
    assert world.last.outcome == "passed"


# -- breaking and resuming ----------------------------------------------------------------------


def test_a_broken_run_is_red_where_it_broke_and_continues_there(world: World) -> None:
    llm = Script(Edit=[RuntimeError("usage limit reached"), edit()])
    events = world.run(llm)
    assert "error" in events[0]
    assert world.gh.values(world.item)["AI"] == "blocked"
    broken = world.now("editor")
    assert (broken.status, broken.fault, broken.repair) == (RED, TECHNICAL, REPAIR_RESUME)
    assert "usage limit reached" in broken.error and broken.step == 3
    assert world.last.outcome == "error"
    assert world.now("writer").status == GREEN  # what was done stays

    circle_repairs(world.room, lambda: world.gh, "someone/4")
    done = world.room.repair(REPAIR_RESUME, 1, requested_by="LifeOS manager")
    assert done["state"] == "done" and "run 1 continues at editor" in done["result"]
    assert "AI" not in world.gh.values(world.item)  # the ticket is free: the team takes it
    again = Script()
    world.run(again)
    assert again.kinds == ["Edit", "Reading", "Verdict"]  # nothing is done twice
    assert world.last.number == 1 and world.last.outcome == "passed"
    assert world.now("editor").status == GREEN
    assert [s.status for s in world.room.store.history("editor", 1, 1)][:2] == [RED, GREEN]
    assert "run_resumed" in world.kinds()


def test_restarting_the_circle_begins_a_new_run(world: World) -> None:
    world.run(Script(Edit=[RuntimeError("timeout"), edit()]))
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
    llm = Script(Verdict=[verdict("editor", editor=2), verdict()])
    llm.usage = Usage(0.05, 0, 1200)
    world.run(llm)
    view = world.room.run_view(1)
    assert view["ring"] == ["research", "writer", "editor"]
    assert view["center"] == ["reader", "manager"]
    assert [(s["step"], s["agent"]) for s in view["steps"]] == [
        (1, "research"), (2, "writer"), (3, "editor"), (4, "reader"), (5, "manager"),
        (6, "editor"), (7, "reader"), (8, "manager"),
    ]  # fmt: skip
    assert view["live"] is False and view["working"] is None and view["lastStep"] == 8
    assert view["steps"][5]["rework"] is True and view["steps"][4]["decision"].startswith("back")
    assert view["run"]["outcome"] == "passed" and view["run"]["rounds"] == 2
    assert view["run"]["interview"] == 4
    assert [r["scores"]["editor"] for r in view["rounds"]] == [2, 5]

    then = world.room.run_view(1, step=3)
    assert set(then["contracts"]) == {"research", "writer", "editor", "manager"}  # not read yet
    assert then["contracts"]["editor"]["status"] == GREEN and then["rounds"] == []
    assert then["tokens"] < view["tokens"]
    after = world.room.run_view(1, step=5)
    assert after["contracts"]["editor"]["status"] == RED
    assert after["contracts"]["reader"]["fields"]["invite"] == 4
    assert after["decisions"][0]["start"] == "editor"
    assert world.room.runs(1)[0]["number"] == 1


def test_a_run_of_the_earlier_circle_is_still_shown_with_its_four_agents(world: World) -> None:
    store = world.room.store
    run = store.start_run(CIRCLE, 1, world.room.now(), {})
    for step, agent in enumerate(("research", "strategy", "cv", "letter"), start=1):
        store.add_event(1, "step_started", world.room.now(), run=run.number, step=step,
                        agent=agent, detail={})  # fmt: skip
        world.room.put(State(agent, 1, written=Check(GREEN), run=run.number, step=step),
                       fulfilled=True, kind=TYPES[agent])  # fmt: skip
    view = world.room.run_view(run.number)
    assert view["ring"] == ["research", "strategy", "cv", "letter"]
    assert view["center"] == ["manager"]
    assert view["contracts"]["strategy"]["status"] == GREEN
    assert TYPES["strategy"].label == "Strategy (earlier circle)"
