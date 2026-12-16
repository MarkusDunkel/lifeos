"""Job learning: what an application the owner started teaches the job search (contract J8).

The only signal the job search learns from is the owner's choice: he started an application to
a posting of the pool (J7). This module compares the chosen posting with the postings of the
same living scenario that were suggested to him in the days before and that he did not choose,
and rewrites one section of his wishes, ``## Gelernt aus Bewerbungen`` in ``Career/Wishes.md``.
The prescreen and the assessment read the wishes, so the next suggestions follow.

Two things learning never moves:

- **the level** (section ``## Anspruch``): which posting he chooses also depends on the place he
  feels like at the moment; a less demanding choice never lowers what he aims for. The code
  replaces only its own section, so the claim stays as he wrote it.
- **the shares of the scenarios**: they come from ``share:`` in ``personal.yaml`` alone.

One model call per application, with structured output; the code writes the section, commits
it (``agent(job-learning): …``, ``git revert`` undoes it) and writes J8. The block
``job-learning`` of the control room holds the prompt, the model and the window.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

from pydantic import BaseModel, Field

from lifeos.agents.config import AgentDef, load_config
from lifeos.agents.llm import Llm
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.career import wishes
from lifeos.modules.career.matcher import AGENT as MATCHER
from lifeos.modules.career.matcher import Matcher, posting_text, scenario_of, tag
from lifeos.modules.jobsearch.decisions import WISHES_FILE
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.contracts import ref
from lifeos.modules.room.service import Room

log = logging.getLogger("lifeos.career.joblearning")

BLOCK = "job-learning"
AGENT = "job-learning"  # the marker of its commits
J8 = "J8"
MODEL = "claude-opus-5-5"
EFFORT = "high"
WINDOW_DAYS = 14  # the suggestions compared with the choice
MAX_COMPARED = 20

Models = Callable[[AgentDef], Llm]
Commit = Callable[[list[str], str], Any]


class JobLearned(BaseModel):
    """What the job learning answers. The code writes ``section`` into the wishes."""

    summary: str = Field(description="two or three sentences: what this choice shows")
    section: str = Field(
        description="the whole new text of the section 'Gelernt aus Bewerbungen' (Markdown, "
        "without its heading, in the language of the wishes): the earlier findings reworked "
        "with this one, short bullet points"
    )
    changes: list[str] = Field(
        default_factory=list[str],
        description="what changed in the section and why, one line each; empty if nothing",
    )
    open: list[str] = Field(
        default_factory=list[str],
        description="what only the owner can decide, e.g. a pattern that would touch his "
        "claim or a contradiction with what he wrote; empty if nothing",
    )


class JobLearning:
    """Runs the job learning for the applications whose J8 is due."""

    def __init__(self, vault: Vault, room: Room, store: JobStore, matcher: Matcher,
                 models: Models, commit: Commit | None = None) -> None:  # fmt: skip
        self.vault, self.room, self.store, self.matcher = vault, room, store, matcher
        self.models, self.commit = models, commit

    def run_due(self) -> list[str]:
        """One round: the oldest waiting application. Returns what happened, as events."""
        if self.room.definitions.block(BLOCK) is None:
            return []
        due = self.room.learning_due(J8)
        if not due:
            return []
        state = due[0]
        try:
            return [f"#{state.ticket} job learning: {self.learn(state.ticket, state.fields)}"]
        except Exception as exc:  # the contract says what broke; the job goes on
            log.exception("job learning for ticket %s failed", state.ticket)
            self.room.learned(state.ticket, dict(state.fields),
                              error=f"{type(exc).__name__}: {exc}", contract=J8)  # fmt: skip
            return [f"#{state.ticket} job learning failed: {type(exc).__name__}: {exc}"]

    def learn(self, ticket: int, fields: dict[str, Any]) -> str:
        key = str(fields.get("posting") or "")
        posting = self.store.posting(key) if key else None
        row = self.store.row(key) if key else None
        if posting is None or row is None:
            self.room.learned(ticket, fields, reason="the posting is not in the pool any more",
                              contract=J8)  # fmt: skip
            return "the posting is not in the pool any more"
        block = self.room.definitions.block(BLOCK)
        assert block is not None  # run_due checked it
        scenario = scenario_of(row.get("places"))
        labels = {s.key: s.label for s in self.matcher.fit.scenarios()}
        days = int(block.setting("window_days", WINDOW_DAYS))
        since = (self.matcher.clock().astimezone(self.matcher.tz).date()
                 - timedelta(days=days)).isoformat()  # fmt: skip
        compared = self._not_chosen(key, scenario, since)
        others = "\n".join(compared)
        text = self._wishes()
        prompt = "\n\n".join([
            tag("claim", wishes.section(text, wishes.CLAIM) or "(not written yet)"),
            tag("wishes", wishes.without(wishes.without(text), wishes.CLAIM)),
            tag("learned_so_far", wishes.section(text) or "(nothing yet)"),
            tag("chosen", self._chosen_text(key, posting_text(posting), fields)),
            tag("not_chosen", others or "(no other suggestion in this scenario in the window)"),
            f"Living scenario: {labels.get(scenario, scenario or 'none')}; window: the "
            f"{days} days before the choice.",
            "Rework the section 'Gelernt aus Bewerbungen' with what this choice shows.",
        ])  # fmt: skip
        llm = self.models(self._agent(block.setting("model", MODEL)))
        result, used = llm.parse(self.room.definitions.prompt(BLOCK), prompt, JobLearned,
                                 str(block.setting("effort", EFFORT)))  # fmt: skip
        result = cast(JobLearned, result)
        # Written against the file as it is now: the owner may have edited it meanwhile.
        fresh = self._wishes()
        new = wishes.replace(fresh, result.section)
        changed = new != fresh
        if changed:
            write_atomic(self.vault.resolve(WISHES_FILE), new)
            if self.commit:
                title = f"{posting.title} at {posting.company}".strip()
                self.commit([WISHES_FILE], f"agent({AGENT}): learned from {title}"[:120]
                            + f"\n\n{result.summary.strip()}\n")  # fmt: skip
        fields = dict(fields) | {
            "learned": ref(WISHES_FILE, "vault", self.vault.root),
            "compared": len(compared),
            "changes": result.changes or None,
            "open": result.open or None,
            "tokens": used.tokens,
        }
        state = self.room.learned(ticket, fields, contract=J8,
                                  note=result.summary.strip()[:300])  # fmt: skip
        return (f"{'section rewritten' if changed else 'nothing new'}, "
                f"{fields['compared']} suggestion(s) compared; J8 is {state.status}")  # fmt: skip

    # -- the inputs -------------------------------------------------------------------------

    def _wishes(self) -> str:
        path = self.vault.resolve(WISHES_FILE)
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _agent(self, model: str) -> AgentDef:
        """The job matcher's model access (its billing) with the block's model."""
        agent = load_config(self.vault).agents.get(MATCHER)
        if agent is None:
            raise LookupError(f"no agent {MATCHER!r}: its billing is used for the job learning")
        return replace(agent, model=model)

    def _assessment(self, key: str) -> dict[str, Any]:
        record = self.matcher.load([key]).get(key) or {}
        found: Any = record.get("assessment") or {}
        return cast("dict[str, Any]", found) if isinstance(found, dict) else {}

    def _chosen_text(self, key: str, posting: str, fields: dict[str, Any]) -> str:
        found = self.store.suggestion(key)
        how = (f"suggested on {found['day']}" if found
               else "never suggested: he found it in the catalogue or on the map")  # fmt: skip
        a = self._assessment(key)
        lines = [f"How he came to it: {how}"]
        if a:
            lines.append(f"AI assessment: {a.get('recommendation')}, fit {a.get('fit')}: "
                         f"{a.get('summary', '')}")  # fmt: skip
        return "\n".join(lines) + "\n\n" + posting

    def _not_chosen(self, key: str, scenario: str, since: str) -> list[str]:
        """The suggestions of the same scenario in the window that got no application."""
        rows = [r for r in self.store.suggestions(since)
                if r["scenario"] == scenario and f"{r['source']}:{r['id']}" != key
                and not r.get("application") and not r.get("duplicate_of")]  # fmt: skip
        lines: list[str] = []
        for r in rows[:MAX_COMPARED]:
            other = f"{r['source']}:{r['id']}"
            posting = self.store.posting(other)
            if posting is None:
                continue
            a = self._assessment(other)
            verdict = f"{a.get('recommendation')}, fit {a.get('fit')}" if a else "not assessed"
            gone = " (offline by now)" if r.get("gone_at") else ""
            summary = str(a.get("summary") or "") if a else ""
            lines.append(f"- {posting.title} at {posting.company}, suggested {r['day']}{gone}; "
                         f"AI: {verdict}. {summary}".rstrip())  # fmt: skip
        return lines
