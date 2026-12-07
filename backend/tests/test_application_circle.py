"""The application circle: four agents, a manager, limits, and resuming a broken run."""

from __future__ import annotations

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
    CircleLetter,
    Coverage,
    Requirement,
    Strategy,
    Verdict,
    check_coverage,
    check_strategy,
    check_words,
    clockwise,
    count_words,
)
from lifeos.modules.applications.model import ChosenBullet, Letter
from lifeos.modules.applications.profile import load_profile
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
)
from lifeos.modules.room.service import CIRCLE, Room
from lifeos.modules.room.store import RoomStore

AGENTS = ("research", "strategy", "cv", "letter")


def strategy(evidence: tuple[str, ...] = ("acme-sql",), gap: bool = True) -> Strategy:
    requirements = [
        Requirement(rank=1, text="SQL-Modellierung", why="Kern der Stelle",
                    evidence=list(evidence), in_letter=True),
        Requirement(rank=2, text="Abschluss in Informatik", why="verlangt",
                    evidence=["tu-thesis"], in_letter=True),
        Requirement(rank=3, text="Cloud-Erfahrung", why="erwünscht", evidence=[], gap=gap,
                    handling="offen ansprechen" if gap else "", in_letter=False),
    ]  # fmt: skip
    return Strategy(core_message="Dateningenieurin, die SQL-Modelle baut.",
                    requirements=requirements, notes=EMPTY_NOTES)  # fmt: skip


def cv(bullet: str = "acme-sql", feedback: list[FeedbackItem] | None = None) -> CvPart:
    whole = draft(bullet=bullet)
    return CvPart(language="de", cv=whole.cv, notes=EMPTY_NOTES, feedback=feedback or [])


def letter(words: int = 370, coverage: bool = True) -> CircleLetter:
    third = words // 3
    paragraphs = [" ".join(["Wort"] * n) for n in (third, third, words - 2 * third)]
    covered = [Coverage(requirement=1, paragraph=1, evidence=["acme-sql"]),
               Coverage(requirement=2, paragraph=2, evidence=["tu-thesis"])]  # fmt: skip
    return CircleLetter(
        letter=Letter(recipient=["Beispiel AG"], subject="Bewerbung als Data Engineer",
                      salutation="Sehr geehrte Damen und Herren,", paragraphs=paragraphs),
        notes=EMPTY_NOTES,
        coverage=covered if coverage else [],
    )  # fmt: skip


def verdict(restart: str = "none", interview: int = 4, keep: tuple[str, ...] = (),
            **scores: int) -> Verdict:  # fmt: skip
    assessments = [
        Assessment(agent=a, score=scores.get(a, 5), passed=scores.get(a, 5) >= 4,  # type: ignore[arg-type]
                   findings=[f"{a} is weak"] if scores.get(a, 5) < 4 else [],
                   fixes=[f"improve the {a}"] if scores.get(a, 5) < 4 else [])
        for a in AGENTS
    ]  # fmt: skip
    return Verdict(assessments=assessments, interview=interview, defensible=True,
                   summary="Stands well.", restart_from=restart, keep=list(keep),  # type: ignore[arg-type]
                   keep_reason="does not use what changes" if keep else "")  # fmt: skip


def applied(number: int) -> FeedbackItem:
    return FeedbackItem(number=number, comment="kürzer", applied=True, understood="gekürzt",
                        general=False, proposal_title="", proposal_body="")  # fmt: skip


class Script:
    """A scripted model: one queue of answers per kind of call; the last answer of a queue
    is given again and again; an exception in a queue is raised once."""

    def __init__(self, **queues: list[Any]) -> None:
        self.queues: dict[str, list[Any]] = {
            "Strategy": [strategy()], "CvPart": [cv()], "CircleLetter": [letter()],
            "Verdict": [verdict()], "Brief": [Brief(assignments=[])],
        } | queues  # fmt: skip
        self.calls: list[tuple[str, str, str]] = []
        self.usage = Usage(0.05, 0)

    def research(self, system: str, prompt: str, max_searches: int, effort: str):
        self.calls.append(("research", system, prompt))
        return "Beispiel AG builds data platforms.\n\nSources: https://example.org", Usage(0.05, 2)

    def parse(self, system: str, prompt: str, schema: type, effort: str, images=None):
        self.calls.append((schema.__name__, system, prompt))
        queue = self.queues[schema.__name__]
        out = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(out, Exception):
            raise out
        return out, self.usage

    @property
    def kinds(self) -> list[str]:
        return [c[0] for c in self.calls]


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

    def now(self, contract: str, step: int | None = None):
        return self.room.store.current(contract, 1, self.last.number, step)

    @property
    def last(self):
        return self.room.store.runs(CIRCLE, 1)[0]

    def kinds(self) -> list[str]:
        return [e.kind for e in self.room.store.events(self.last.number)]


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


def test_strategy_needs_evidence_from_the_master_or_a_named_gap(vault: Vault) -> None:  # noqa: F811
    master = load_profile(vault).master
    assert check_strategy(strategy(), master) == []
    silent = check_strategy(strategy(gap=False), master)
    assert silent == ["requirement 3 has no evidence and is not named as a gap"]
    invented = check_strategy(strategy(evidence=("acme-kubernetes",)), master)
    assert invented == ["requirement 1: evidence not in the master CV: acme-kubernetes"]


def test_letter_must_argue_every_requirement_marked_for_it() -> None:
    assert check_coverage(strategy(), letter()) == []
    missing = check_coverage(strategy(), letter(coverage=False))
    assert len(missing) == 2 and "requirement 1 (SQL-Modellierung) is not argued" in missing[0]


def test_the_order_is_clockwise_and_kept_agents_are_left_out() -> None:
    assert clockwise("research") == ["research", "strategy", "cv", "letter"]
    assert clockwise("cv") == ["cv", "letter"]
    assert clockwise("strategy", keep=["cv"]) == ["strategy", "letter"]


# -- a run --------------------------------------------------------------------------------------


def test_four_agents_write_and_the_manager_accepts(world: World) -> None:
    llm = Script()
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert world.gh.values(world.item) == {"Status": "In Review"}
    assert llm.kinds == ["research", "Strategy", "CvPart", "CircleLetter", "Verdict"]
    assert "<strategy>" in llm.calls[2][2] and "<strategy>" in llm.calls[3][2]
    assert "<rubric_strategy>" in llm.calls[4][1]

    run = world.last
    assert (run.outcome, run.stop_reason) == ("passed", "accepted")
    for step, agent in enumerate(AGENTS, start=1):
        state = world.now(agent)
        assert state.status == GREEN and state.read.reason == "Manager: score 5 of 5"
        assert world.now(agent, step).step == step  # as it was right after its own step
    assert world.now("letter").fields["words"] == 370
    assert world.now("manager").fields["decision"].startswith("accepted")
    assert world.now("manager").fields["rubrics"][0]["rev"]  # which state of the rubric

    order, result = world.room.current("C2", 1), world.room.current("C3", 1)
    assert order.status == GREEN and "taken by run 1" in order.read.reason
    assert result.status == GREEN and result.fields["outcome"] == "accepted"
    pdf = world.files.resolve(result.fields["cv_pdf"]["path"])
    assert pdf.read_bytes().startswith(b"%PDF") and "/runs/1/" in result.fields["cv_pdf"]["path"]

    folder = world.vault.resolve(FOLDER)
    assert "SQL-Modellierung" in (folder / "Strategy.md").read_text(encoding="utf-8")
    assert (folder / "CV.md").is_file() and (folder / "review.yaml").is_file()
    report = world.gh.comments[-1][1]
    assert "accepted by the manager after 1 round" in report and "interview 4/5" in report
    kinds = world.kinds()
    assert kinds[0] == "run_started" and kinds[-1] == "run_ended"
    assert kinds.count("step_started") == 5 and "tokens" in kinds


def test_an_agent_corrects_its_own_fixed_checks_before_handing_over(world: World) -> None:
    llm = Script(CircleLetter=[letter(342), letter(370)])
    world.run(llm)
    assert llm.kinds.count("CircleLetter") == 2 and llm.kinds.count("Verdict") == 1
    assert "342 words" in llm.calls[4][2]  # the second try is told what failed
    assert world.now("letter").status == GREEN and world.last.outcome == "passed"
    assert "retry" in world.kinds()


def test_the_manager_sends_back_to_the_cv_and_research_is_not_repeated(world: World) -> None:
    llm = Script(Verdict=[verdict("cv", interview=3, cv=2), verdict()])
    world.run(llm)
    assert llm.kinds == ["research", "Strategy", "CvPart", "CircleLetter", "Verdict",
                         "CvPart", "CircleLetter", "Verdict"]  # fmt: skip
    assert "improve the cv" in llm.calls[5][2]  # the manager's fix, word for word
    judged = world.now("cv", 5)  # after the manager's first judgement
    assert (judged.status, judged.fault, judged.reason) == (RED, QUALITY, "Manager: cv is weak")
    assert judged.repair == REPAIR_RESUME
    void = world.now("letter", 6)  # the CV changed: the letter built on it is void
    assert (void.status, void.note) == (GREY, "invalid since step 6")
    assert world.now("letter").status == GREEN and world.last.outcome == "passed"
    first, second = world.last.data["state"]["verdicts"]
    assert first["start"] == "cv" and first["scores"]["cv"] == 2 and second["start"] is None
    assert "after 2 round" in world.gh.comments[-1][1]


def test_back_to_the_strategy_keeps_what_the_manager_says_stays_valid(world: World) -> None:
    llm = Script(Verdict=[verdict("strategy", interview=3, keep=("cv",), strategy=3), verdict()])
    world.run(llm)
    assert llm.kinds[5:] == ["Strategy", "CircleLetter", "Verdict"]  # no research, no CV
    kept = world.now("cv", 6)
    assert kept.status == GREEN and "kept by the manager although Strategy changes" in kept.note


def test_the_circle_stops_after_three_rounds_and_still_goes_to_review(world: World) -> None:
    llm = Script(Verdict=[verdict("letter", interview=2, letter=2),
                          verdict("letter", interview=3, letter=3),
                          verdict("letter", interview=3, letter=2, cv=3)])  # fmt: skip
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert world.gh.values(world.item) == {"Status": "In Review"}
    assert llm.kinds.count("Verdict") == 3
    run = world.last
    assert (run.outcome, run.stop_reason) == ("red", "limit of 3 rounds reached")
    manager = world.now("manager")
    assert manager.status == RED and "open at CV, Cover letter" in manager.reason
    result = world.room.current("C3", 1)
    assert result.status == GREEN and "open findings" in result.note  # handed over anyway
    report = world.gh.comments[-1][1]
    assert "stopped with open findings (limit of 3 rounds reached)" in report
    assert "Cover letter: improve the letter" in report


def test_the_circle_stops_when_a_round_brings_no_improvement(world: World) -> None:
    llm = Script(Verdict=[verdict("letter", interview=3, letter=3)])
    world.run(llm)
    assert llm.kinds.count("Verdict") == 2
    assert world.last.stop_reason == "no improvement over the round before"


def test_the_circle_stops_at_the_budget_counted_at_list_price(world: World) -> None:
    llm = Script(Verdict=[verdict("letter", interview=3, letter=3)])
    llm.usage = Usage(0.0, 0, 1000, list_usd=2.0)  # the subscription bills nothing
    world.run(llm)
    assert llm.kinds.count("Verdict") == 1
    assert world.last.stop_reason == "budget of 5.00 € reached"
    assert world.last.cost_eur > 5


# -- the owner's comments -----------------------------------------------------------------------


def test_each_comment_goes_to_exactly_one_agent_and_a_revision_starts_there(world: World) -> None:
    world.run(Script())
    world.gh.add_comment("I1", "Die Einleitung bitte kürzer.")
    world.gh.values(world.item)["Status"] = "Active"
    brief = Brief(assignments=[Assignment(number=1, agent="letter", why="about the letter")])
    answered = letter()
    answered.feedback = [applied(1)]
    llm = Script(Brief=[brief], CircleLetter=[answered])
    world.run(llm)
    assert llm.kinds == ["Brief", "CircleLetter", "Verdict"]  # research, strategy, CV stay
    assert "these are yours to apply: 1" in llm.calls[1][2]
    assert world.now("cv").note == "taken over from the previous run"
    rows = world.now("manager").fields["comments"]
    assert rows == [{"n": 1, "text": "Die Einleitung bitte kürzer.", "agent": "Cover letter",
                     "applied": True}]  # fmt: skip
    assert world.now("letter").fields["comments"][0]["understood"] == "gekürzt"
    assert world.last.number == 2 and world.last.outcome == "passed"


def test_a_comment_nobody_applied_sends_the_work_back_without_asking_the_model(
    world: World,
) -> None:
    world.gh.add_comment("I1", "Betone SQL stärker.")
    brief = Brief(assignments=[Assignment(number=1, agent="strategy", why="focus")])
    heard = strategy()
    heard.feedback = [applied(1)]
    llm = Script(Brief=[brief], Strategy=[strategy(), heard])
    world.run(llm)
    assert llm.kinds[:6] == ["Brief", "research", "Strategy", "CvPart", "CircleLetter", "Strategy"]
    assert "comment 1 of the owner was not applied" in llm.calls[5][2]
    assert world.last.data["state"]["verdicts"][0]["fixed"] == {
        "strategy": ["comment 1 of the owner was not applied"]
    }
    assert world.last.outcome == "passed"


# -- breaking and resuming ----------------------------------------------------------------------


def test_a_broken_run_is_red_where_it_broke_and_continues_there(world: World) -> None:
    llm = Script(CircleLetter=[RuntimeError("usage limit reached"), letter()])
    events = world.run(llm)
    assert "error" in events[0]
    assert world.gh.values(world.item)["AI"] == "blocked"
    broken = world.now("letter")
    assert (broken.status, broken.fault, broken.repair) == (RED, TECHNICAL, REPAIR_RESUME)
    assert "usage limit reached" in broken.error and broken.step == 4
    assert world.last.outcome == "error"
    assert world.now("cv").status == GREEN  # what was done stays

    circle_repairs(world.room, lambda: world.gh, "someone/4")
    done = world.room.repair(REPAIR_RESUME, 1, requested_by="LifeOS manager")
    assert done["state"] == "done" and "run 1 continues at letter" in done["result"]
    assert "AI" not in world.gh.values(world.item)  # the ticket is free: the team takes it
    again = Script()
    world.run(again)
    assert again.kinds == ["CircleLetter", "Verdict"]  # nothing is done twice
    assert world.last.number == 1 and world.last.outcome == "passed"
    assert world.now("letter").status == GREEN
    assert [s.status for s in world.room.store.history("letter", 1, 1)][:2] == [RED, GREEN]
    assert "run_resumed" in world.kinds()


def test_restarting_the_circle_begins_a_new_run(world: World) -> None:
    world.run(Script(CircleLetter=[RuntimeError("timeout"), letter()]))
    circle_repairs(world.room, lambda: world.gh, "someone/4")
    done = world.room.repair(REPAIR_RESTART, 1)
    assert "begins a new run" in done["result"]
    again = Script()
    world.run(again)
    assert again.kinds == ["research", "Strategy", "CvPart", "CircleLetter", "Verdict"]
    assert world.last.number == 2 and world.last.outcome == "passed"


def test_cv_evidence_of_the_strategy_must_be_shown(world: World) -> None:
    other = cv()
    other.cv.positions[0].bullets = [ChosenBullet(base="acme-pipelines", text="Pipelines")]
    llm = Script(CvPart=[other, cv()])
    world.run(llm)
    assert llm.kinds.count("CvPart") == 2
    assert "evidence of the strategy is not in the CV: acme-sql" in llm.calls[3][2]
    assert world.now("cv").fields["evidence"] == {"shown": 2, "missing": []}


def test_the_switch_chooses_between_writer_and_circle(tmp_path: Path) -> None:
    from lifeos.agents.workflows import build_workflows

    (tmp_path / "vault" / "ready").mkdir(parents=True)
    base = {"vault_root": tmp_path / "vault", "session_secret": "x" * 40,
            "files_dir": tmp_path / "files"}  # fmt: skip
    off = build_workflows(Settings(**base))["application-writer"]
    on = build_workflows(Settings(**base, application_circle=True))["application-writer"]
    assert "make_application_writer" in off.__qualname__
    assert "make_application_circle" in on.__qualname__


def test_a_run_can_be_looked_at_as_it_was_after_any_step(world: World) -> None:
    llm = Script(Verdict=[verdict("cv", interview=3, cv=2), verdict()])
    llm.usage = Usage(0.05, 0, 1200)
    world.run(llm)
    view = world.room.run_view(1)
    assert [(s["step"], s["agent"]) for s in view["steps"]] == [
        (1, "research"), (2, "strategy"), (3, "cv"), (4, "letter"), (5, "manager"),
        (6, "cv"), (7, "letter"), (8, "manager"),
    ]  # fmt: skip
    assert view["live"] is False and view["working"] is None and view["lastStep"] == 8
    assert view["steps"][5]["rework"] is True and view["steps"][4]["decision"].startswith("back")
    assert view["run"]["outcome"] == "passed" and view["run"]["rounds"] == 2
    assert [r["scores"]["cv"] for r in view["rounds"]] == [2, 5]

    then = world.room.run_view(1, step=3)
    assert set(then["contracts"]) == {"research", "strategy", "cv", "manager"}  # no letter yet
    assert then["contracts"]["cv"]["status"] == GREEN and then["rounds"] == []
    assert then["tokens"] < view["tokens"]
    after = world.room.run_view(1, step=5)
    assert after["contracts"]["cv"]["status"] == RED
    assert after["decisions"][0]["start"] == "cv"
    assert world.room.runs(1)[0]["number"] == 1
