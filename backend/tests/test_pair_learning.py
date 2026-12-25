"""The pair learning: the owner's choices are counted, and the pair that clearly loses is
changed, one change at a time."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_application_candidates import pair, pause, text, write
from test_application_knowledge import FakeClaude, git
from test_application_writer import vault as vault  # noqa: F401 - the writer's vault fixture

from lifeos.core.vault import Vault
from lifeos.modules.applications.candidates import CHOICE_FILE, votes
from lifeos.modules.applications.pairlearning import (
    LOG_FILE,
    STATE_FILE,
    PairLearning,
    standing,
    weaker,
)
from lifeos.modules.applications.pairs import PAIRS_DIR, load_pairs
from lifeos.modules.applications.profile import ASSIGNED_STAGES, KNOWLEDGE_DIR, SENT_DIR
from lifeos.modules.room.definitions import Definitions

NOW = datetime(2026, 12, 28, 9, tzinfo=UTC)
WRITER_2 = f"{PAIRS_DIR}/Pair 2/Writer.md"
CHANGE = {
    "diagnosis": "Its drafts are marked low: the motive is missing.",
    "stage": "writer",
    "change": "The writer states the motive before the evidence.",
    "reason": "Five of six low marks name the missing motive.",
    "expectation": "Higher marks on its drafts.",
}


def vote(vault: Vault, name: str, winner: str, versions: tuple[int, int] = (1, 1),  # noqa: F811
         assigned: bool = False, counts: bool = True,
         fit: dict[str, Any] | None = None) -> str:  # fmt: skip
    """A sent application with two candidates; candidate n was written by pair n."""
    folder = f"{ASSIGNED_STAGES[1] if assigned else SENT_DIR}/{name}"
    choice: dict[str, Any] = {
        "ticket": 1, "created": "2026-12-20", "assigned": assigned, "counts": counts,
        "candidates": {
            "1": {"pair": "1", "version": versions[0], "label": "Pair 1", "kept": 0.6},
            "2": {"pair": "2", "version": versions[1], "label": "Pair 2", "kept": 0.3},
        },
        "ratings": {"1": {"score": 4, "note": ""}, "2": {"score": 2, "note": "not my path"}},
        "chosen": winner, "margin": "clear", "reason": "reads clearer",
        "chosen_at": f"2026-12-21T10:00:00 {name}",
    }  # fmt: skip
    if fit is not None:
        choice["fit"] = fit
    write(vault, f"{folder}/{CHOICE_FILE}", yaml.safe_dump(choice))
    return folder


def many(vault: Vault, one: int, two: int, versions: tuple[int, int] = (1, 1)) -> None:  # noqa: F811
    for n in range(one):
        vote(vault, f"won-by-one-{versions}-{n}", "1", versions)
    for n in range(two):
        vote(vault, f"won-by-two-{versions}-{n}", "2", versions)


class Lab:
    """A vault under git with two pairs and a pair learning whose agent is scripted."""

    def __init__(self, vault: Vault) -> None:  # noqa: F811
        self.vault, self.root = vault, vault.root
        pair(vault, "1")
        pair(vault, "2")
        write(vault, ".gitignore", "/.lifeos/\n")
        write(vault, f"{KNOWLEDGE_DIR}/Applicant.md", "Looks for a role.\n")
        self.commits: list[tuple[list[str], str]] = []
        self.now = NOW

    def start(self) -> None:
        git(self.root, "init", "--quiet")
        for key, value in (("user.name", "Test"), ("user.email", "test@example.test"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):  # fmt: skip
            git(self.root, "config", key, value)
        self.save("start")

    def save(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "--quiet", "--allow-empty", "-m", message)

    def learning(self, claude: FakeClaude) -> PairLearning:
        def commit(paths: list[str], message: str) -> None:
            self.commits.append((paths, message))
            git(self.root, "add", "--", *paths)
            git(self.root, "commit", "--quiet", "-m", message)

        return PairLearning(self.vault, Definitions(self.vault), claude, commit=commit,
                            now=lambda: self.now)  # fmt: skip

    def pairs(self) -> list[tuple[str, int]]:
        return [(p.key, p.version) for p in load_pairs(self.vault, Definitions(self.vault))[0]]


@pytest.fixture
def lab(vault: Vault) -> Lab:  # noqa: F811
    return Lab(vault)


def rewrite(rel: str, old: str, new: str) -> Any:
    def touch(root: Path) -> None:
        path = root / rel
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    return touch


def test_only_choices_between_the_current_versions_count(lab: Lab) -> None:
    many(lab.vault, 2, 1, versions=(1, 1))
    many(lab.vault, 1, 3, versions=(1, 2))  # an earlier state of pair 2: another matchup
    vote(lab.vault, "only-one-shown", "2", counts=False)
    pairs = load_pairs(lab.vault, Definitions(lab.vault))[0]
    stand = standing(votes(lab.vault), pairs)
    assert (stand["total"], stand["wins"]) == (3, {"1": 2, "2": 1})
    assert weaker(stand, pairs, 3, 0.35) is not None
    assert weaker(stand, pairs, 3, 0.35).key == "2"  # type: ignore[union-attr]
    assert weaker(stand, pairs, 8, 0.35) is None  # too few choices to say
    assert weaker(stand, pairs, 3, 0.30) is None  # a third is not clearly weaker


def test_without_enough_new_choices_nothing_runs(lab: Lab) -> None:
    many(lab.vault, 2, 0)
    lab.start()
    claude = FakeClaude(lambda root: None, CHANGE)
    assert lab.learning(claude).run_due() == []
    assert claude.calls == [] and lab.commits == []
    assert not lab.vault.resolve(STATE_FILE).exists()


def test_while_no_pair_clearly_loses_only_the_standing_is_noted(lab: Lab) -> None:
    many(lab.vault, 3, 2)
    lab.start()
    claude = FakeClaude(lambda root: None, CHANGE)
    learning = lab.learning(claude)
    events = learning.run_due()
    assert events == ["pair learning: pair 1 v1 against pair 2 v1: 3 to 2 of 5 choice(s). "
                      "No pair clearly loses yet: nothing changed."]  # fmt: skip
    assert claude.calls == []
    assert "3 to 2 of 5" in text(lab.vault, LOG_FILE)
    assert lab.commits[0][0] == [LOG_FILE]
    assert lab.pairs() == [("1", 1), ("2", 1)]
    # the next look is a week away, and then only with three new choices
    for n in range(3):
        vote(lab.vault, f"later-{n}", "2")
    lab.now = NOW + timedelta(days=6)
    assert learning.run_due() == []
    lab.now = NOW + timedelta(days=8)
    assert len(learning.run_due()) == 1


def test_the_pair_that_clearly_loses_gets_one_change_and_a_new_version(lab: Lab) -> None:
    many(lab.vault, 5, 1)
    vote(lab.vault, "assigned-one", "1", assigned=True, fit={"fit": 55, "recommendation": None})
    vote(lab.vault, "good-fit", "1", fit={"fit": 82, "recommendation": "apply"})
    lab.start()

    def touch(root: Path) -> None:
        rewrite(WRITER_2, "PAIR-2 ", "PAIR-2 Say first why he wants this job. ")(root)
        (root / KNOWLEDGE_DIR / "Applicant.md").write_text("Rewritten.\n", encoding="utf-8")
        (root / PAIRS_DIR / "Pair 1" / "Principles.md").write_text("Copied.\n", encoding="utf-8")

    claude = FakeClaude(touch, CHANGE)
    events = lab.learning(claude).run_due()
    assert len(events) == 1 and "Pair 2 changed (writer) and is now v2" in events[0]
    assert "7 to 1 of 8" in events[0]
    assert lab.pairs() == [("1", 1), ("2", 2)]
    # what it wrote outside the losing pair is taken back
    assert text(lab.vault, f"{KNOWLEDGE_DIR}/Applicant.md") == "Looks for a role.\n"
    assert "Copied" not in text(lab.vault, f"{PAIRS_DIR}/Pair 1/Principles.md")
    assert "Say first why he wants this job." in text(lab.vault, WRITER_2)
    log = text(lab.vault, f"{PAIRS_DIR}/Pair 2/Pair.md")
    assert "- v2 (2026-12-28): [writer] The writer states the motive before the evidence. " \
           "Why: Five of six low marks name the missing motive." in log  # fmt: skip
    assert "Expected: Higher marks on its drafts." in text(lab.vault, LOG_FILE)
    paths, message = lab.commits[0]
    assert message.startswith("agent(pair-learning): pair 2 → v2\n")
    assert sorted(paths) == sorted([WRITER_2, f"{PAIRS_DIR}/Pair 2/Pair.md", LOG_FILE])
    assert git(lab.root, "status", "--porcelain").strip() == ""
    # the agent was told who loses and saw every choice, the assigned one marked
    call = claude.calls[0]
    assert "Pair 2 (`" in call["prompt"] and "clearly loses" in call["prompt"]
    assert "(fit 55 of 100; assigned by the employment service)" in call["prompt"]
    assert "/good-fit` (fit 82 of 100, matcher's advice: apply)" in call["prompt"]
    assert 'writer\'s draft marked 2/5 "not my path"' in call["prompt"]
    assert call["model"] == "claude-fable-5-2" and call["effort"] == "high"
    # the new version starts at zero
    pairs = load_pairs(lab.vault, Definitions(lab.vault))[0]
    assert standing(votes(lab.vault), pairs)["total"] == 0
    state = json.loads(text(lab.vault, STATE_FILE))
    assert len(state["seen"]) == 8 and "assigned/assigned-one" in state["seen"]


def test_a_change_that_breaks_the_pair_is_taken_back(lab: Lab) -> None:
    many(lab.vault, 7, 1)
    lab.start()
    before = text(lab.vault, WRITER_2)
    claude = FakeClaude(rewrite(WRITER_2, "{knowledge}", "the knowledge"), CHANGE)
    events = lab.learning(claude).run_due()
    assert len(events) == 1 and events[0].startswith("pair learning failed: RuntimeError: the "
                                                     "change left pair 2 unusable")  # fmt: skip
    assert text(lab.vault, WRITER_2) == before
    assert lab.pairs() == [("1", 1), ("2", 1)] and lab.commits == []
    assert not lab.vault.resolve(STATE_FILE).exists()  # the next round tries again


def test_the_agent_may_decide_that_the_votes_carry_no_change(lab: Lab) -> None:
    many(lab.vault, 7, 1)
    lab.start()
    before = text(lab.vault, WRITER_2)
    answer = CHANGE | {"stage": "none", "change": "", "diagnosis": "No pattern yet."}
    claude = FakeClaude(rewrite(WRITER_2, "PAIR-2 ", "PAIR-2 half a thought "), answer)
    events = lab.learning(claude).run_due()
    assert "nothing was changed: No pattern yet." in events[0]
    assert text(lab.vault, WRITER_2) == before
    assert lab.pairs() == [("1", 1), ("2", 1)]
    assert lab.commits[0][0] == [LOG_FILE]


def test_while_the_comparison_is_paused_nothing_runs(lab: Lab) -> None:
    many(lab.vault, 7, 1)
    pause(lab.vault, "2")
    lab.start()
    claude = FakeClaude(lambda root: None, CHANGE)
    assert lab.learning(claude).run_due() == []
    assert claude.calls == [] and lab.commits == []
