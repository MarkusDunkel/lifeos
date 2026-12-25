"""Two pairs write every application; the owner compares the candidates blind and chooses."""

from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_application_circle import (
    ONE_PASS,
    Script,
    World,
    applied,
    cv,
    fresh,
    letter,
)
from test_application_writer import FOLDER
from test_application_writer import vault as vault  # noqa: F401 - the writer's vault fixture

from lifeos.core.vault import Vault
from lifeos.modules.applications import circle as circle_module
from lifeos.modules.applications.candidates import (
    CHOICE_FILE,
    INVITED,
    NO_ANSWER,
    CandidateError,
    Candidates,
    candidate_rel,
    kept_share,
    lots_left,
    outcome_of,
    read_choice,
    set_outcome,
    votes,
)
from lifeos.modules.applications.circle import EDITED
from lifeos.modules.applications.circle_parts import Assignment, Brief
from lifeos.modules.applications.pairs import PAIRS_DIR, active_pairs, bump, load_pairs
from lifeos.modules.applications.router import build_router
from lifeos.modules.applications.service import NOT_CHOSEN, Applications
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.applications import ApplicationRoom
from lifeos.modules.room.definitions import Definitions

TWO = ["research", *ONE_PASS[1:], *ONE_PASS[1:]]
SHEETS = "ready/knowledge/Career/Project-Sheets"


def write(vault: Vault, rel: str, text: str) -> None:  # noqa: F811
    path = vault.resolve(rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def pair(vault: Vault, key: str, version: int = 1, editor: str = "") -> str:  # noqa: F811
    """A pair whose prompts begin with its own mark, so a test can tell who wrote."""
    defs = Definitions(vault)
    writer, reviewer = defs.block("writer"), defs.block("manager")
    assert writer is not None and reviewer is not None
    folder = f"{PAIRS_DIR}/Pair {key}"
    mark = f"PAIR-{key}"
    head = f'---\npair: "{key}"\nversion: {version}\nlabel: Pair {key}\n---\n'
    write(vault, f"{folder}/Pair.md", f"{head}# Pair {key}\n")
    write(vault, f"{folder}/Principles.md", f"# Principles\n\n- Principle of {mark}.\n")
    access = ("access:\n  always:\n    - Career/Applications/Knowledge/\n"
              f'    - "Career/Applications/Pairs/Pair {key}/Principles.md"\n')  # fmt: skip
    prompts = "\n\n".join(f"## Prompt: {name}\n\n```text\n{mark} {writer.prompts[name]}\n```"
                          for name in ("cv", "letter"))  # fmt: skip
    write(vault, f"{folder}/Writer.md", f"---\neffort: high\n{access}---\n# Writer\n\n{prompts}\n")
    body = editor or f"{mark} {reviewer.prompts['main']}"
    write(vault, f"{folder}/Editor.md",
          f"---\neffort: high\n---\n# Editor\n\n## Prompt\n\n```text\n{body}\n```\n")  # fmt: skip
    return folder


@pytest.fixture(autouse=True)
def summary(vault: Vault) -> None:  # noqa: F811
    """The application's own page, as "Apply" writes it."""
    write(vault, f"{FOLDER}/Application.md",
          "---\ncompany: Beispiel AG\nposition: Data Engineer\n---\n\n# Application\n")  # fmt: skip


@pytest.fixture
def pairs(vault: Vault, monkeypatch: pytest.MonkeyPatch) -> Vault:  # noqa: F811
    """A vault with two pairs; the lot always gives candidate 1 to pair 1."""
    pair(vault, "1")
    pair(vault, "2")
    monkeypatch.setattr(circle_module.random, "sample", lambda seq, k: list(seq)[:k])
    return vault


@pytest.fixture
def world(pairs: Vault, tmp_path: Path) -> World:
    return World(pairs, tmp_path)


def text(vault: Vault, rel: str) -> str:  # noqa: F811
    return vault.resolve(rel).read_text(encoding="utf-8")


def marks(llm: Script, kind: str) -> list[str]:
    return [c[1].split(" ", 1)[0] for c in llm.calls if c[0] == kind]


def both() -> Script:
    """Each pair's writer revises into a letter of its own."""
    return Script(Revision=[fresh(word="Eins"), fresh(word="Zwei")])


# -- pairs ------------------------------------------------------------------------------------


def test_a_pair_is_a_writer_and_an_editor_with_a_version(pairs: Vault) -> None:
    found, problems = load_pairs(pairs, Definitions(pairs))
    assert [(p.key, p.version, p.label) for p in found] == [("1", 1, "Pair 1"), ("2", 1, "Pair 2")]
    assert problems == []
    one = found[0]
    assert one.writer.prompts["cv"].startswith("PAIR-1 ")
    assert one.editor.prompts["main"].startswith("PAIR-1 ")
    assert "routing" in one.editor.prompts  # what a pair leaves open comes from the block
    assert one.writer.doc.path == f"{PAIRS_DIR}/Pair 1/Writer.md" and one.writer.doc.rev


def test_a_pair_whose_prompt_does_not_fit_is_named_and_left_out(pairs: Vault) -> None:
    pair(pairs, "2", editor="Read {posting} and decide.")  # nothing the code fills in
    found, problems = load_pairs(pairs, Definitions(pairs))
    assert [p.key for p in found] == ["1"]
    assert problems == [f"{PAIRS_DIR}/Pair 2: `## Prompt` uses a placeholder the code cannot "
                        "fill: {posting}"]  # fmt: skip


def test_a_new_version_is_counted_and_logged(pairs: Vault) -> None:
    one = load_pairs(pairs, Definitions(pairs))[0][0]
    version, rel = bump(pairs, one, "2026-12-20", "The writer names the motive first.",
                        "Its drafts were marked low for motive.")  # fmt: skip
    assert version == 2 and rel == f"{PAIRS_DIR}/Pair 1/Pair.md"
    written = text(pairs, rel)
    assert "version: 2" in written
    assert ("## Changes\n\n- v2 (2026-12-20): The writer names the motive first. Why: Its "
            "drafts were marked low for motive.") in written  # fmt: skip
    assert load_pairs(pairs, Definitions(pairs))[0][0].version == 2


def test_the_step_from_draft_to_final_is_measured() -> None:
    before = letter(300).letter
    assert kept_share(before, before) == 1.0
    assert kept_share(before, fresh().letter) == 0.0


# -- two candidates -----------------------------------------------------------------------------


def test_two_pairs_write_two_candidates_and_nothing_tells_them_apart(world: World) -> None:
    llm = both()
    events = world.run(llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert llm.kinds == TWO  # research once, then each pair's writer and its editor
    assert marks(llm, "CvPart") == ["PAIR-1", "PAIR-2"]
    assert marks(llm, "WriterLetter") == ["PAIR-1", "PAIR-2"]
    assert marks(llm, "ReviewNotes") == ["PAIR-1", "PAIR-2"]
    # each writer reads what is shared and what is its pair's, never the other pair's
    first, second = (c[1] for c in llm.calls if c[0] == "WriterLetter")
    assert "Write concretely." in first and "Write concretely." in second
    assert "Principle of PAIR-1." in first and "Principle of PAIR-2." not in first
    assert "Principle of PAIR-2." in second and "Principle of PAIR-1." not in second

    vault = world.vault  # noqa: F811
    for key, word in (("1", "Eins"), ("2", "Zwei")):
        draft = json.loads(text(vault, candidate_rel(FOLDER, key, "draft.json")))
        final = json.loads(text(vault, candidate_rel(FOLDER, key, "final.json")))
        assert draft["letter"]["paragraphs"][0].startswith("Wort")  # the writer's
        assert final["letter"]["paragraphs"][0].startswith(word)  # its editor's
        assert text(vault, candidate_rel(FOLDER, key, "final-letter.md")).count(word) > 100
        assert "## " in text(vault, candidate_rel(FOLDER, key, "draft-cv.md"))
    # no documents of the application before the owner chose
    assert not vault.resolve(f"{FOLDER}/draft.json").exists()
    assert not vault.resolve(f"{FOLDER}/Cover-Letter.md").exists()
    assert vault.resolve(f"{FOLDER}/review.yaml").is_file()

    choice = read_choice(vault, FOLDER)
    assert choice["counts"] is True and "chosen" not in choice
    assert {k: (c["pair"], c["version"]) for k, c in choice["candidates"].items()} == {
        "1": ("1", 1), "2": ("2", 1)}  # fmt: skip
    assert choice["candidates"]["1"]["kept"] == 0.0 and choice["candidates"]["1"]["invite"] == 3
    assert choice["candidates"]["2"]["words"] == {"draft": 370, "final": 300}

    report = text(vault, f"{FOLDER}/Notes.md")
    assert "2 candidates are written" in report
    assert "Pair" not in report and "would have invited" not in report  # blind
    run = world.last
    assert (run.outcome, run.stop_reason) == ("passed", EDITED)
    result = world.room.current("C3", 1)
    assert result.status == "green"
    assert result.fields["outcome"] == "2 candidates wait for the owner's choice"
    assert [c["pair"] for c in run.data["state"]["result"]["candidates"]] == ["1", "2"]
    assert world.kinds().count("candidate_done") == 2


def test_the_choice_keeps_how_well_the_posting_fits(world: World) -> None:
    from lifeos.modules.applications.service import INDEX_FILE
    from lifeos.modules.career.matcher import save_record

    vault = world.vault
    index = vault.resolve(INDEX_FILE)
    data = json.loads(index.read_text(encoding="utf-8"))
    data["1"]["posting"] = "devjobs:abc"
    index.write_text(json.dumps(data), encoding="utf-8")
    record = {"assessment": {"recommendation": "maybe", "fit": 62, "summary": "KI-Rolle.",
                             "strengths": [], "gaps": [], "red_flags": []}}  # fmt: skip
    save_record(JobStore(vault), "devjobs:abc", record)
    world.run(both())
    assert read_choice(vault, FOLDER)["fit"] == {"fit": 62, "recommendation": "maybe"}
    assert [v["fit"] for v in votes(vault)] == [{"fit": 62, "recommendation": "maybe"}]


def test_the_lot_decides_which_pair_is_which_candidate(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(circle_module.random, "sample", lambda seq, k: list(reversed(seq))[:k])
    llm = both()
    world.run(llm)
    assert marks(llm, "WriterLetter") == ["PAIR-2", "PAIR-1"]
    named = read_choice(world.vault, FOLDER)["candidates"]
    assert (named["1"]["pair"], named["2"]["pair"]) == ("2", "1")


def compared(vault: Vault, number: int, first: str, **more: object) -> None:  # noqa: F811
    """An earlier application whose candidate 1 was written by pair ``first``."""
    second = "2" if first == "1" else "1"
    choice = {"created": "2026-12-19", "counts": True,
              "candidates": {"1": {"pair": first}, "2": {"pair": second}}} | more  # fmt: skip
    write(vault, f"{FOLDER.rsplit('/', 1)[0]}/Earlier {number}/{CHOICE_FILE}", json.dumps(choice))


def test_among_four_comparisons_each_pair_is_the_first_one_twice(pairs: Vault) -> None:
    rng = random.Random(3)
    drawn: list[str] = []
    for number in range(40):
        one, two = lots_left(pairs, ("1", "2"))
        drawn.append(rng.choice(["1"] * one + ["2"] * two))
        compared(pairs, number, drawn[-1])
    blocks = [drawn[i : i + 4] for i in range(0, 40, 4)]
    assert all(b.count("1") == 2 for b in blocks)
    assert len({tuple(b) for b in blocks}) > 2  # balanced, but not a pattern


def test_the_lot_counts_only_comparisons_of_these_two_pairs(pairs: Vault) -> None:
    compared(pairs, 1, "1")
    compared(pairs, 2, "1", counts=False)  # never stood side by side
    compared(pairs, 3, "1", candidates={"1": {"pair": "1"}, "2": {"pair": "3"}})
    assert lots_left(pairs, ("1", "2")) == (1, 2)
    folder = f"{FOLDER.rsplit('/', 1)[0]}/Earlier 1"
    assert lots_left(pairs, ("1", "2"), but=folder) == (2, 2)
    for number in (4, 5, 6):  # out of balance, as after a removed one: it is evened out
        compared(pairs, number, "1")
    assert lots_left(pairs, ("1", "2")) == (0, 4)


def test_the_circle_draws_from_the_lots_that_are_left(world: World) -> None:
    compared(world.vault, 1, "1")
    compared(world.vault, 2, "1")
    world.run(both())
    named = read_choice(world.vault, FOLDER)["candidates"]
    assert (named["1"]["pair"], named["2"]["pair"]) == ("2", "1")


def test_without_two_pairs_the_circle_writes_one_candidate_as_before(
    vault: Vault,
    tmp_path: Path,  # noqa: F811
) -> None:
    pair(vault, "1")
    world = World(vault, tmp_path)  # noqa: F811
    llm = Script()
    world.run(llm)
    assert llm.kinds == ONE_PASS and marks(llm, "WriterLetter") == ["PAIR-1"]
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Frisch")
    assert not vault.resolve(f"{FOLDER}/{CHOICE_FILE}").exists()


def test_an_application_begun_before_is_finished_as_one(
    vault: Vault,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    world = World(vault, tmp_path)  # noqa: F811
    world.run(Script())  # written before there were pairs
    pair(vault, "1")
    pair(vault, "2")
    world.gh.add_comment("I1", "Betone SQL stärker.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="emphasis")])
    llm = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])])
    world.run(llm)
    assert llm.kinds == ["Brief", "CvPart", "WriterLetter", "ReviewNotes", "Revision"]
    assert marks(llm, "WriterLetter") == ["PAIR-1"]  # the first pair is the state of before
    assert not vault.resolve(f"{FOLDER}/{CHOICE_FILE}").exists()


def test_a_candidate_that_cannot_be_shown_leaves_the_other_alone(world: World) -> None:
    broken = cv()
    broken.cv.positions[0].id = "gone"  # not in the master CV: the CV cannot be rendered
    llm = Script(CvPart=[cv(), broken], Revision=[fresh(word="Eins")])
    world.run(llm)
    assert marks(llm, "CvPart")[:2] == ["PAIR-1", "PAIR-2"]
    vault = world.vault  # noqa: F811
    choice = read_choice(vault, FOLDER)
    assert choice["counts"] is False and choice["chosen"] == "1" and choice["auto"] is True
    assert choice["candidates"]["2"]["usable"] is False
    assert not vault.resolve(candidate_rel(FOLDER, "2", "final.json")).exists()
    # the one that can be shown is the application at once
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Eins")
    assert "nothing to compare" in text(vault, f"{FOLDER}/Notes.md")
    assert world.last.outcome == "red"
    state = Candidates(vault).state(FOLDER)
    assert state["compare"] is False and state["chosen"] == "1"


# -- the owner's marks and choice ---------------------------------------------------------------


def test_the_owner_marks_the_drafts_then_chooses_and_sees_who_wrote(world: World) -> None:
    world.run(both())
    vault = world.vault  # noqa: F811
    page = Candidates(vault)
    state = page.state(FOLDER)
    assert state["compare"] is True and state["rated"] is False and state["chosen"] is None
    assert [set(c) for c in state["candidates"]] == [
        {"key", "draft", "final", "sheet", "rating", "edited"}] * 2  # fmt: skip
    assert page.view(FOLDER, "1", "final", "letter").startswith(b"%PDF")
    assert page.view(FOLDER, "2", "draft", "cv").startswith(b"%PDF")

    with pytest.raises(CandidateError, match="mark both writer's drafts first"):
        page.choose(FOLDER, "2", "clear")
    page.rate(FOLDER, "1", 4, "Das bin ich.")
    state = page.rate(FOLDER, "2", 2, "Zu  glatt.")
    assert state["rated"] is True
    assert state["candidates"][1]["rating"]["note"] == "Zu glatt."
    with pytest.raises(CandidateError, match="clear or close"):
        page.choose(FOLDER, "2", "maybe")

    state = page.choose(FOLDER, "2", "close", "Kürzer und näher an der Stelle.")
    assert (state["chosen"], state["margin"]) == ("2", "close")
    assert [(c["pair"], c["version"], c["invite"]) for c in state["candidates"]] == [
        ("1", 1, 3), ("2", 1, 3)]  # fmt: skip
    # the chosen candidate is the application now
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Zwei")
    assert text(vault, f"{FOLDER}/Cover-Letter.md").count("Zwei") > 100
    assert text(vault, f"{FOLDER}/first-draft-letter.md").count("Zwei") > 100
    assert "## " in text(vault, f"{FOLDER}/CV.md")
    choice = read_choice(vault, FOLDER)
    assert choice["reason"] == "Kürzer und näher an der Stelle." and choice["chosen_at"]
    assert choice["ratings"]["1"]["score"] == 4

    vote = votes(vault)[0]
    assert vote["counts"] is True and vote["chosen"] == "2" and vote["assigned"] is False


def test_the_choice_can_change_and_what_he_edited_stays_with_its_candidate(world: World) -> None:
    world.run(both())
    vault = world.vault  # noqa: F811
    page = Candidates(vault)
    page.rate(FOLDER, "1", 3)
    page.rate(FOLDER, "2", 3)
    page.choose(FOLDER, "1", "clear")
    edited = world.sent_draft()
    edited["letter"]["subject"] = "Von mir geändert"
    write(vault, f"{FOLDER}/draft.json", json.dumps(edited))

    page.choose(FOLDER, "2", "close")
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Zwei")
    kept = json.loads(text(vault, candidate_rel(FOLDER, "1", "edited.json")))
    assert kept["letter"]["subject"] == "Von mir geändert"
    state = page.choose(FOLDER, "1", "clear")  # and back: his edit is there again
    assert world.sent_draft()["letter"]["subject"] == "Von mir geändert"
    assert state["candidates"][0]["edited"] is True
    # the first draft beside it is the candidate as the pair made it
    assert "Von mir geändert" not in text(vault, f"{FOLDER}/first-draft-letter.md")


def test_after_the_choice_only_the_winning_pair_revises(world: World) -> None:
    world.run(both())
    page = Candidates(world.vault)
    page.rate(FOLDER, "1", 3)
    page.rate(FOLDER, "2", 4)
    page.choose(FOLDER, "2", "clear")
    world.gh.add_comment("I1", "Betone SQL stärker.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="emphasis")])
    llm = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])],
                 Revision=[fresh(word="Neu")])  # fmt: skip
    world.run(llm)
    assert llm.kinds == ["Brief", "CvPart", "WriterLetter", "ReviewNotes", "Revision"]
    assert marks(llm, "WriterLetter") == ["PAIR-2"]
    given = llm.prompts("WriterLetter")[0]
    assert "<previous_draft>" in given and "Zwei Zwei" in given  # what he chose, as it lies
    assert world.sent_draft()["letter"]["paragraphs"][0].startswith("Neu")
    choice = read_choice(world.vault, FOLDER)
    assert choice["chosen"] == "2" and choice["margin"] == "clear"  # the vote stays as it was


def test_before_the_choice_both_pairs_revise_their_own_draft(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.run(both())
    Candidates(world.vault).rate(FOLDER, "1", 3)
    # the lot is not drawn again: each pair gets its own draft back
    monkeypatch.setattr(circle_module.random, "sample", lambda seq, k: list(reversed(seq))[:k])
    world.gh.add_comment("I1", "Betone SQL stärker.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="emphasis")])
    llm = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])],
                 Revision=[fresh(word="Drei"), fresh(word="Vier")])  # fmt: skip
    world.run(llm)
    assert llm.kinds == ["Brief", *ONE_PASS[1:], *ONE_PASS[1:]]
    assert marks(llm, "WriterLetter") == ["PAIR-1", "PAIR-2"]
    first, second = llm.prompts("WriterLetter")
    assert "Eins Eins" in first and "Zwei Zwei" not in first
    assert "Zwei Zwei" in second and "Eins Eins" not in second
    choice = read_choice(world.vault, FOLDER)
    assert "ratings" not in choice and "chosen" not in choice  # new drafts, new marks
    final = json.loads(text(world.vault, candidate_rel(FOLDER, "2", "final.json")))
    assert final["letter"]["paragraphs"][0].startswith("Vier")


def test_an_application_is_not_sent_before_a_candidate_is_chosen(world: World) -> None:
    world.run(both())
    applications = Applications(world.vault, JobStore(world.vault), None, None, None)
    assert applications.sent(SimpleNamespace(number=1)) == NOT_CHOSEN
    assert world.vault.resolve(FOLDER).is_dir()  # not moved, not frozen


# -- the project sheet ----------------------------------------------------------------------------


def sheet(vault: Vault, slug: str, title: str) -> None:  # noqa: F811
    write(vault, f"{SHEETS}/{slug}/sheet.yaml", yaml.safe_dump({"title": title, "versions": []}))
    write(vault, f"{SHEETS}/{slug}/sheet.typ", "= Sheet\n")
    write(vault, f"{SHEETS}/{slug}/Sheet.md", f"# {title}\n\nAgents as teammates.\n")


def test_each_pair_decides_whether_the_project_sheet_goes_out(world: World) -> None:
    vault = world.vault  # noqa: F811
    sheet(vault, "agents", "Agents as teammates")
    with_sheet = letter().model_copy(update={"project_sheet": "agents"})
    without = letter().model_copy(update={"project_sheet": "none"})
    llm = Script(WriterLetter=[with_sheet, without], Revision=[fresh(word="Eins"),
                                                                fresh(word="Zwei")])  # fmt: skip
    world.run(llm)
    asked = llm.prompts("WriterLetter")[0]
    assert '<sheet slug="agents" title="Agents as teammates">' in asked
    assert "set `project_sheet` to its slug" in asked
    one, two = llm.prompts("ReviewNotes")
    assert "<project_sheet>\n# Agents as teammates" in one  # the reviewer reads what goes out
    assert "<project_sheet>" not in two and "No project sheet goes out" in two
    named = read_choice(vault, FOLDER)["candidates"]
    assert (named["1"]["sheet"], named["2"]["sheet"]) == ("agents", "none")

    page = Candidates(vault)
    page.rate(FOLDER, "1", 3)
    page.rate(FOLDER, "2", 3)
    page.choose(FOLDER, "2", "clear")
    assert "project_sheet: none" in text(vault, f"{FOLDER}/Application.md")
    page.choose(FOLDER, "1", "clear")
    assert "project_sheet: agents" in text(vault, f"{FOLDER}/Application.md")


def test_after_the_review_the_writer_can_drop_the_sheet(vault: Vault, tmp_path: Path) -> None:  # noqa: F811
    sheet(vault, "agents", "Agents as teammates")
    world = World(vault, tmp_path)  # noqa: F811
    with_sheet = letter().model_copy(update={"project_sheet": "agents"})
    dropped = fresh(sheet="none")
    world.run(Script(WriterLetter=[with_sheet], Revision=[dropped]))
    assert "project_sheet: none" in text(vault, f"{FOLDER}/Application.md")


# -- how it ended -----------------------------------------------------------------------------


def test_the_outcome_is_kept_with_the_application(world: World) -> None:
    world.run(both())
    vault = world.vault  # noqa: F811
    assert outcome_of(vault, FOLDER) == {"outcome": None, "at": None, "sent": None,
                                         "assumed": False}  # fmt: skip
    state = Candidates(vault).outcome(FOLDER, INVITED)
    assert state["outcome"]["outcome"] == INVITED and state["outcome"]["at"]
    assert "outcome: invited" in text(vault, f"{FOLDER}/Application.md")
    with pytest.raises(CandidateError, match="an outcome is one of"):
        set_outcome(vault, FOLDER, "hired", "2026-12-20")
    Candidates(vault).outcome(FOLDER, None)
    assert "outcome" not in text(vault, f"{FOLDER}/Application.md")


def test_six_weeks_of_silence_count_as_no_answer(world: World) -> None:
    world.run(both())
    vault = world.vault  # noqa: F811
    write(vault, f"{FOLDER}/sent.yaml", "sent: '2026-11-01'\n")
    waiting = outcome_of(vault, FOLDER, date(2026, 12, 12))
    assert waiting["outcome"] is None and waiting["sent"] == "2026-11-01"
    silent = outcome_of(vault, FOLDER, date(2026, 12, 13))
    assert silent["outcome"] == NO_ANSWER and silent["assumed"] is True


def test_the_board_says_how_it_ended(world: World) -> None:
    world.run(both())
    vault = world.vault  # noqa: F811
    applications = Applications(vault, JobStore(vault), None, None, None)
    rooms = ApplicationRoom(world.room, vault, None, applications)
    ticket = SimpleNamespace(number=1)
    assert rooms.rejected(ticket) == "outcome rejected"  # type: ignore[arg-type]
    assert rooms.invited(ticket) == "outcome invited"  # type: ignore[arg-type]
    # a rejection after an interview stays an invitation: the documents did their work
    assert rooms.rejected(ticket) is None  # type: ignore[arg-type]
    assert outcome_of(vault, FOLDER)["outcome"] == INVITED
    assert rooms.invited(SimpleNamespace(number=99)) is None  # type: ignore[arg-type]


# -- the API of the review page -------------------------------------------------------------------


def test_the_page_marks_chooses_and_reads_the_candidates(world: World) -> None:
    world.run(both())
    vault = world.vault  # noqa: F811
    app = FastAPI()
    applications = Applications(vault, JobStore(vault), None, None, None)
    app.include_router(build_router(applications, Candidates(vault)))
    client = TestClient(app)
    base = "/api/applications"
    state = client.get(f"{base}/candidates", params={"folder": FOLDER}).json()
    assert state["compare"] is True and state["chosen"] is None
    assert all("pair" not in c for c in state["candidates"])  # blind
    where = {"folder": FOLDER}
    choice = {"candidate": "2", "margin": "close", "reason": "warmer"}
    early = client.put(f"{base}/candidates/choice", params=where, json=choice)
    assert (early.status_code, early.json()["detail"]) == (409, "mark both writer's drafts first")
    for key in ("1", "2"):
        mark = {"candidate": key, "score": 4, "note": ""}
        assert client.put(f"{base}/candidates/rating", params=where, json=mark).status_code == 200
    bad = {"candidate": "1", "score": 9}
    assert client.put(f"{base}/candidates/rating", params=where, json=bad).status_code == 422
    chosen = client.put(f"{base}/candidates/choice", params=where, json=choice).json()
    assert (chosen["chosen"], chosen["margin"], chosen["reason"]) == ("2", "close", "warmer")
    assert {c["pair"] for c in chosen["candidates"]} == {"1", "2"}  # revealed
    ended = client.put(f"{base}/outcome", params=where, json={"outcome": "invited"}).json()
    assert ended["outcome"]["outcome"] == INVITED
    missing = client.get(f"{base}/candidates/view", params={
        "folder": FOLDER, "candidate": "7", "stage": "final", "document": "letter"})  # fmt: skip
    assert missing.status_code == 404
    outside = client.get(f"{base}/candidates", params={"folder": "ready/knowledge/Career"})
    assert outside.status_code in (400, 404)


def candidates_of(state: dict[str, Any]) -> list[str]:
    return [c["key"] for c in state["candidates"]]


def test_an_application_without_candidates_has_nothing_to_compare(
    vault: Vault,
    tmp_path: Path,  # noqa: F811
) -> None:
    World(vault, tmp_path).run(Script())
    state = Candidates(vault).state(FOLDER)
    assert candidates_of(state) == [] and state["compare"] is False and state["chosen"] is None
    with pytest.raises(CandidateError, match="not an application folder"):
        Candidates(vault).state("ready/knowledge/Career")


def test_each_candidate_keeps_the_review_and_the_writers_answers(world: World) -> None:
    world.run(both())
    for key in ("1", "2"):
        review = text(world.vault, candidate_rel(FOLDER, key, "review.md"))
        assert "Would invite the draft: 3 of 5" in review
        assert "1. Einstieg konkreter Why: der Leser stolpert" in review
        assert "→ taken: stimmt, der Einstieg war allgemein" in review


def pause(vault: Vault, key: str) -> None:  # noqa: F811
    """``active: false`` in the pair's Pair.md: the comparison is paused."""
    rel = f"{PAIRS_DIR}/Pair {key}/Pair.md"
    write(vault, rel, text(vault, rel).replace("version:", "active: false\nversion:", 1))


def test_a_paused_pair_is_loaded_but_not_active(pairs: Vault) -> None:
    pause(pairs, "2")
    loaded, problems = load_pairs(pairs, Definitions(pairs))
    assert problems == [] and [(p.key, p.active) for p in loaded] == [("1", True), ("2", False)]
    assert [p.key for p in active_pairs(loaded)] == ["1"]


def test_with_one_pair_paused_the_other_writes_one_candidate(world: World) -> None:
    pause(world.vault, "1")
    llm = Script()
    world.run(llm)
    assert llm.kinds == ONE_PASS and marks(llm, "WriterLetter") == ["PAIR-2"]
    assert not world.vault.resolve(f"{FOLDER}/{CHOICE_FILE}").exists()


def test_a_pair_paused_after_his_choice_still_finishes_its_application(world: World) -> None:
    world.run(both())
    page = Candidates(world.vault)
    page.rate(FOLDER, "1", 3)
    page.rate(FOLDER, "2", 4)
    page.choose(FOLDER, "2", "clear")
    pause(world.vault, "2")
    world.gh.add_comment("I1", "Betone SQL stärker.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="emphasis")])
    llm = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])],
                 Revision=[fresh(word="Neu")])  # fmt: skip
    world.run(llm)
    assert marks(llm, "WriterLetter") == ["PAIR-2"]


def test_candidates_written_before_the_pause_stay_side_by_side(world: World) -> None:
    world.run(both())
    pause(world.vault, "2")
    world.gh.add_comment("I1", "Betone SQL stärker.")
    world.again()
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="emphasis")])
    llm = Script(Brief=[brief], WriterLetter=[letter(feedback=[applied(1)])],
                 Revision=[fresh(word="Drei"), fresh(word="Vier")])  # fmt: skip
    world.run(llm)
    assert marks(llm, "WriterLetter") == ["PAIR-1", "PAIR-2"]  # he can still choose
