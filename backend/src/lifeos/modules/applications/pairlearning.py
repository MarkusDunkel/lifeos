"""The pair learning: the pair that loses more often is changed, one change at a time.

Every application is written by two pairs, and the owner chooses one candidate
(:mod:`lifeos.modules.applications.candidates`). His choices are the measure. This module
counts them for the versions the pairs have now, and when one pair clearly loses, an agent
with file tools (Claude Code, working in the vault) reads the votes, the candidates and the
pair's own files, and makes **one** change to that pair: to its writer, its reviewer
(``Editor.md``) or its knowledge. The pair gets a new version number and starts at zero
again; the other pair is never touched, so there is always a known state to compare with.

When it runs (the limits are settings of the block ``pair-learning``):

* at most every ``every_days`` days, and only when ``min_new_votes`` choices came since its
  last run;
* a pair counts as the weaker one when the current versions met in at least ``min_votes``
  choices and it won less than ``weak_share`` of them. Before that nothing is changed: the
  run only notes the standing.

What the agent changed outside the weaker pair's folder is taken back. A change after which
the pair cannot be loaded any more is taken back as a whole. Every change is one commit in
the vault, a line in the pair's ``## Changes`` and a line in ``Pairs/Learning.md``; undoing
the commit undoes the change.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, Field, ValidationError

from lifeos.agents.assistant_work import changed_since, git_changes
from lifeos.agents.claude_code import FILE_TOOLS, ClaudeCode, ClaudeCodeError, SubscriptionLimit
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications import candidates as cand
from lifeos.modules.applications.learning import tracked, undo, written
from lifeos.modules.applications.pairs import PAIRS_DIR, Pair, active_pairs, bump, load_pairs
from lifeos.modules.applications.service import STATE_DIR
from lifeos.modules.room.access import knowledge_text, places_text
from lifeos.modules.room.definitions import Definitions

log = logging.getLogger("lifeos.applications.pairlearning")

BLOCK = "pair-learning"
AGENT = "pair-learning"  # the marker of its commits
MODEL = "claude-fable-5-2"
EFFORT = "high"
TIMEOUT_MINUTES = 45
MAX_TURNS = 150
EVERY_DAYS = 7
MIN_NEW_VOTES = 3
MIN_VOTES = 8
WEAK_SHARE = 0.35
STATE_FILE = f"{STATE_DIR}/pair-learning.json"
LOG_FILE = f"{PAIRS_DIR}/Learning.md"
LOG_HEAD = (
    "# Pair learning\n\n"
    "What the pair learning saw and did, oldest first. A pair is changed only when it clearly "
    "loses against the other in their current versions; every change is one commit and can be "
    "undone there.\n"
)

Claude = Callable[[int], ClaudeCode]  # a client with this timeout in seconds
Commit = Callable[[list[str], str], Any]


class Change(BaseModel):
    """What the pair learning reports. The change itself it has made in the pair's files."""

    diagnosis: str = Field(
        description="two or three sentences: what in the owner's votes, marks, reasons and "
        "edits explains why this pair loses"
    )
    stage: Literal["writer", "editor", "knowledge", "none"] = Field(
        description="where you made the one change (`editor` is the reviewer, `Editor.md`); "
        "`none` when the votes do not carry a change yet (then you changed no file)"
    )
    change: str = Field(description="the change in one sentence; empty for `none`")
    reason: str = Field(description="why this change, in one sentence, with the evidence")
    expectation: str = Field(
        description="what the next votes should show if the change was right, in one sentence"
    )


def vote_id(vote: dict[str, Any]) -> str:
    """A choice stays the same vote when its application moves from Drafts to Sent."""
    return ("assigned/" if vote["assigned"] else "") + str(vote["folder"]).rsplit("/", 1)[-1]


def standing(votes: list[dict[str, Any]], pairs: list[Pair]) -> dict[str, Any]:
    """How the pairs stand in the versions they have now: only choices between exactly these
    two versions count."""
    now = {p.key: p.version for p in pairs}
    rows = [
        v for v in votes
        if v["counts"]
        and {str(c.get("pair")): c.get("version") for c in v["candidates"].values()} == now
    ]  # fmt: skip
    wins = dict.fromkeys(now, 0)
    for vote in rows:
        wins[str(vote["candidates"][vote["chosen"]].get("pair"))] += 1
    return {"versions": now, "votes": rows, "total": len(rows), "wins": wins}


def weaker(stand: dict[str, Any], pairs: list[Pair], min_votes: int, share: float) -> Pair | None:
    """The pair that may be changed: enough choices, and clearly fewer of them."""
    total = int(stand["total"])
    if total < max(1, min_votes):
        return None
    return next((p for p in pairs if stand["wins"][p.key] / total < share), None)


def standing_text(stand: dict[str, Any], pairs: list[Pair]) -> str:
    names = " against ".join(f"pair {p.key} v{p.version}" for p in pairs)
    score = " to ".join(str(stand["wins"][p.key]) for p in pairs)
    return f"{names}: {score} of {stand['total']} choice(s)"


def _fit_text(fit: Any) -> str:
    """How well the posting fitted, as the job matcher judged it before the application."""
    if not isinstance(fit, dict) or (cast(dict[str, Any], fit)).get("fit") is None:
        return ""
    found = cast(dict[str, Any], fit)
    advice = f", matcher's advice: {found['recommendation']}" if found.get("recommendation") else ""
    return f"fit {found['fit']} of 100{advice}"


def _vote_lines(vault: Vault, vote: dict[str, Any]) -> list[str]:
    folder = str(vote["folder"])
    chosen = str(vote["chosen"])
    margin = "clearly" if vote.get("margin") == cand.CLEAR else "slightly"
    reason = f' His reason: "{vote["reason"]}"' if vote["reason"] else ""
    about = [
        s
        for s in (
            _fit_text(vote.get("fit")),
            "assigned by the employment service" if vote["assigned"] else "",
        )
        if s
    ]
    lines = [f"- `{folder}`" + (f" ({'; '.join(about)})" if about else "")]  # fmt: skip
    for key, entry in sorted(vote["candidates"].items(), key=lambda kv: str(kv[1].get("pair"))):
        ratings: dict[str, Any] = vote["ratings"] or {}
        mark: dict[str, Any] = ratings.get(key) or {}
        note = f' "{mark.get("note")}"' if mark.get("note") else ""
        marked = f"writer's draft marked {mark.get('score')}/5{note}" if mark else "no mark"
        kept = entry.get("kept")
        share = f"; the revision kept {round(float(kept) * 100)} % of the draft letter" \
            if isinstance(kept, int | float) else ""  # fmt: skip
        sheet = f"; project sheet: {entry.get('sheet')}" if entry.get("sheet") else ""
        won = f" – CHOSEN, {margin} better.{reason}" if key == chosen else ""
        lines.append(f"  - pair {entry.get('pair')} (`candidates/{key}/`): {marked}{share}"
                     f"{sheet}{won}")  # fmt: skip
    edited = vault.resolve(cand.candidate_rel(folder, chosen, "final-letter.md")).is_file()
    if edited:
        lines.append("  - what he changed after his choice: compare `candidates/"
                     f"{chosen}/final-letter.md` with the cover letter in the folder, and read "
                     "`Comments.md` if there is one")  # fmt: skip
    outcome = vote["outcome"]
    if outcome["outcome"]:
        how = " (assumed: six weeks without an answer)" if outcome["assumed"] else ""
        lines.append(f"  - outcome: {outcome['outcome']}{how}")
    elif outcome["sent"]:
        lines.append("  - outcome: sent, no answer yet")
    return lines


class PairLearning:
    """Counts the owner's choices and changes the pair that clearly loses."""

    def __init__(self, vault: Vault, definitions: Definitions, claude: Claude,
                 commit: Commit | None = None,
                 now: Callable[[], datetime] | None = None) -> None:  # fmt: skip
        self.vault, self.definitions, self.claude, self.commit = vault, definitions, claude, commit
        self.now = now or (lambda: datetime.now(UTC))

    # -- state ----------------------------------------------------------------------------------

    def _state(self) -> dict[str, Any]:
        try:
            data: Any = json.loads(self.vault.resolve(STATE_FILE).read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return cast("dict[str, Any]", data) if isinstance(data, dict) else {}

    def _remember(self, votes: list[dict[str, Any]], result: str) -> None:
        state = {"at": self.now().isoformat(timespec="seconds"),
                 "seen": sorted({vote_id(v) for v in votes if v["counts"]}),
                 "result": result}  # fmt: skip
        write_atomic(self.vault.resolve(STATE_FILE), json.dumps(state, indent=2) + "\n")

    def _note(self, line: str) -> str:
        path = self.vault.resolve(LOG_FILE)
        text = path.read_text("utf-8") if path.is_file() else LOG_HEAD
        write_atomic(path, text.rstrip() + f"\n\n- {self.now().date().isoformat()}: {line}\n")
        return LOG_FILE

    # -- one round ------------------------------------------------------------------------------

    def run_due(self) -> list[str]:
        """One round. Returns what happened, as events; nothing when it was not its time."""
        block = self.definitions.block(BLOCK)
        if block is None:
            return []
        pairs = active_pairs(load_pairs(self.vault, self.definitions)[0])
        if len(pairs) < 2:  # no comparison, or it is paused
            return []
        pairs = pairs[:2]
        state = self._state()
        try:
            last = datetime.fromisoformat(str(state.get("at") or ""))
        except ValueError:
            last = None
        days = float(block.setting("every_days", EVERY_DAYS))
        if last is not None and self.now() - last < timedelta(days=days):
            return []
        votes = cand.votes(self.vault, self.now().date())
        seen = set(state.get("seen") or [])
        fresh = [v for v in votes if v["counts"] and vote_id(v) not in seen]
        if len(fresh) < int(block.setting("min_new_votes", MIN_NEW_VOTES)):
            return []
        try:
            return [f"pair learning: {self.learn(pairs, votes)}"]
        except Exception as exc:  # the job says what broke; the next round tries again
            log.exception("the pair learning failed")
            return [f"pair learning failed: {type(exc).__name__}: {exc}"]

    def learn(self, pairs: list[Pair], votes: list[dict[str, Any]]) -> str:
        block = self.definitions.block(BLOCK)
        assert block is not None  # run_due checked it
        stand = standing(votes, pairs)
        score = standing_text(stand, pairs)
        weak = weaker(stand, pairs, int(block.setting("min_votes", MIN_VOTES)),
                      float(block.setting("weak_share", WEAK_SHARE)))  # fmt: skip
        if weak is None:
            result = f"{score}. No pair clearly loses yet: nothing changed."
            self._done(votes, result, [self._note(result)], "the standing noted")
            return result
        root = self.vault.root
        own = weak.folder + "/"
        for rel in git_changes(root):  # what a run that was cut off left behind
            if rel.startswith(own):
                undo(root, rel, tracked=tracked(root, rel))
        other = next(p for p in pairs if p.key != weak.key)
        system = self.definitions.prompt(BLOCK).format(
            knowledge=knowledge_text(self.vault, block), places=places_text(block),
        )  # fmt: skip
        prompt = "\n".join([
            f"The standing of the current versions – {score}.",
            f"Pair {weak.key} (`{weak.folder}/`, \"{weak.label}\") clearly loses: it is yours "
            "to change, with one change.",
            f"Pair {other.key} (`{other.folder}/`, \"{other.label}\") is not changed.",
            "",
            "The choices between these two versions, oldest first. Every folder holds "
            "`choice.yaml`, the posting, and per candidate the writer's draft, the "
            "reviewer's points with the writer's answers and the final version as text "
            "(`candidates/<n>/draft-letter.md`, `review.md`, `final-letter.md`, "
            "`draft-cv.md`, `final-cv.md`):",
            "",
            *(line for vote in stand["votes"] for line in _vote_lines(self.vault, vote)),
        ])  # fmt: skip
        before = git_changes(root)
        minutes = int(block.setting("timeout_minutes", TIMEOUT_MINUTES))
        uses: list[dict[str, Any]] = []
        try:
            call = self.claude(minutes * 60).call(
                prompt=prompt, schema=Change.model_json_schema(), system=system,
                model=str(block.setting("model", MODEL)),
                effort=str(block.setting("effort", EFFORT)), tools=FILE_TOOLS,
                max_turns=int(block.setting("max_turns", MAX_TURNS)), workdir=root,
            )  # fmt: skip
            uses = list(call.tool_uses)
            result = Change.model_validate(call.structured)
        except SubscriptionLimit as exc:  # not a fault: the next round tries again
            self._back(root, before, own, uses)
            return f"waiting: {exc}"
        except ClaudeCodeError:
            self._back(root, before, own, uses)
            raise
        except ValidationError as exc:  # without a report nobody could follow the change
            self._back(root, before, own, uses)
            raise RuntimeError(f"the answer did not match the expected format: {exc}") from exc
        # Other processes write to the vault while a run lasts. Only what the agent itself
        # wrote is judged: the pair's folder, and the files its write tools named.
        wrote = written(root, uses)
        touched = changed_since(before, git_changes(root))
        changed = [rel for rel in touched if rel.startswith(own)]
        refused = [rel for rel in touched if rel not in changed and rel in wrote]
        for rel in refused:
            undo(root, rel, tracked=tracked(root, rel))
        if result.stage == "none" or not changed or not result.change.strip():
            for rel in changed:
                undo(root, rel, tracked=tracked(root, rel))
            said = f"{score}. Pair {weak.key} loses, but nothing was changed: " \
                   f"{' '.join(result.diagnosis.split())}"  # fmt: skip
            self._done(votes, said, [self._note(said)], "no change")
            return said
        again, problems = load_pairs(self.vault, self.definitions)
        after = next((p for p in again if p.key == weak.key), None)
        if after is None or after.version != weak.version or after.folder != weak.folder:
            for rel in changed:
                undo(root, rel, tracked=tracked(root, rel))
            why = next((p for p in problems if p.startswith(weak.folder)),
                       "its key or version was changed")  # fmt: skip
            raise RuntimeError(f"the change left pair {weak.key} unusable and was taken back: "
                               f"{why}")  # fmt: skip
        day = self.now().date().isoformat()
        version, pair_rel = bump(self.vault, after, day, f"[{result.stage}] {result.change}",
                                 result.reason)  # fmt: skip
        said = (f"{score}. Pair {weak.key} changed ({result.stage}) and is now v{version}: "
                f"{' '.join(result.change.split())} Why: {' '.join(result.reason.split())} "
                f"Expected: {' '.join(result.expectation.split())}")  # fmt: skip
        if refused:
            said += " Taken back (outside the pair): " + ", ".join(f"`{r}`" for r in refused)
        paths = list(dict.fromkeys([*changed, pair_rel, self._note(said)]))
        self._done(votes, said, paths, f"pair {weak.key} → v{version}",
                   f"{result.change.strip()}\n\nWhy: {result.reason.strip()}\n")  # fmt: skip
        return said

    def _done(self, votes: list[dict[str, Any]], result: str, paths: list[str], title: str,
              body: str = "") -> None:  # fmt: skip
        if self.commit:
            self.commit(paths, f"agent({AGENT}): {title}\n" + (f"\n{body}" if body else ""))
        self._remember(votes, result)

    @staticmethod
    def _back(root: Path, before: dict[str, str | None], own: str,
              uses: list[dict[str, Any]]) -> None:  # fmt: skip
        """A run that broke leaves nothing behind in the pair: half a change is worse than
        none. What changed elsewhere meanwhile is not its work and stays."""
        wrote = written(root, uses)
        for rel in changed_since(before, git_changes(root)):
            if rel.startswith(own) or rel in wrote:
                undo(root, rel, tracked=tracked(root, rel))
