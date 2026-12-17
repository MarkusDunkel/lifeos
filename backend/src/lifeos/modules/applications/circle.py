"""The application circle: research and a writer make an application, a reviewer checks it.

Research → writer, then the reviewer in the middle; each hands its work to the next in a
contract of control room v2 (``lifeos.modules.room``). The writer writes the CV and then the
cover letter. It works on its own responsibility: it gets the knowledge folder of the
applications in full (what its block states under ``access.always``) and may look into every
other application, drafts and sent ones, with read-only file tools. It corrects what the
fixed checks in the code find (words, pages, entries of the master CV, how full the second CV
page is). The reviewer reads the result twice – against the owner's standard and as the person
who hires – and names at most a few problems, never the wording. The writer then writes the
document again as a whole; then the application goes to the owner. Without a point it goes to
him at once. There is no second review: the owner decides.

A revision never patches: the owner's comments and the reviewer's points say what has to be
different, and the writer returns a document that reads in one piece. What holds beyond one
application the learning agent works out after it was sent; only what the owner asks to keep
for good goes to the lessons file at the end of a run.

Every step is stored before the next one begins. A run that breaks (an error, a usage
limit, a deploy) is red at the agent it broke in and continues there when the ticket is
taken again: nothing that was already done is done twice.

The circle replaces the application writer (``writer.py``) behind
``LIFEOS_APPLICATION_CIRCLE`` and reuses its prompts, its file layout and its report, so
the review page and the board work as before.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any, cast
from urllib.parse import quote

import yaml
from pydantic import BaseModel

from lifeos.agents.config import AgentDef
from lifeos.agents.llm import Llm, LlmSettings, Usage, default_llm
from lifeos.agents.team import AgentBlocked, RunContext, RunResult
from lifeos.core.files import FileStore
from lifeos.core.vault import write_atomic
from lifeos.modules.applications import writer as w
from lifeos.modules.applications.circle_parts import (
    BUDGET_EUR,
    GOOD,
    POINTS,
    REVISIONS,
    WORDS,
    Assessment,
    Brief,
    Review,
    WriterLetter,
    check_fill,
    check_words,
    clockwise,
    count_words,
    fact_of,
    review_markdown,
)
from lifeos.modules.applications.knowledge import add_lessons
from lifeos.modules.applications.master import MasterUpdate, apply_updates, dump, merge
from lifeos.modules.applications.model import Draft, DraftError, Letter, resolve_cv
from lifeos.modules.applications.profile import (
    COMMENTS_FILE,
    MASTER_FILE,
    ProfileError,
    application_address,
    is_assigned_folder,
    load_profile,
)
from lifeos.modules.applications.render import MIN_FILL, Rendered, RenderError, render
from lifeos.modules.applications.review import cv_markdown, letter_markdown
from lifeos.modules.applications.service import write_comments
from lifeos.modules.room.access import knowledge_text, places_text
from lifeos.modules.room.checks import param
from lifeos.modules.room.contracts import (
    AGENT_LABELS,
    AGENTS,
    CENTER,
    GREEN,
    MANAGER,
    RED,
    RESEARCH,
    WRITER,
    Check,
    State,
    check_written,
    ref,
)
from lifeos.modules.room.service import APPLICATIONS, CIRCLE, Room
from lifeos.modules.room.store import Subject

log = logging.getLogger("lifeos.applications.circle")

READ_TOOLS = ("Read", "Glob", "Grep")  # what the writer looks around the vault with
READ_TURNS = 60  # tool calls and answers of one writing call
RETRIES = 2  # an agent corrects its own failed fixed checks this often before handing over
ACCEPTED = "accepted"  # the reviewer had no point: the draft goes to the owner as it is
REVISED = "revised once after the review"  # the writer worked the points in; the owner decides
# stands in while only the CV exists, so the CV can be rendered on its own
PLACEHOLDER = Letter(recipient=["-"], subject="-", salutation="-", paragraphs=["-"])

Todo = list[dict[str, str]]  # what an agent has to fix: {"document": cv|letter|both, "text"}


def _document(problem: str) -> str:
    """The document a problem of the fixed checks is about."""
    if problem.startswith("comment "):  # a comment of the owner that was not applied
        return "both"
    return "letter" if problem.startswith(("cover letter", "letter:")) else "cv"


def _texts(todo: Todo, *documents: str) -> list[str]:
    return [t["text"] for t in todo if not documents or t.get("document") in documents]


class Circle:
    """One run of the circle on one ticket."""

    def __init__(self, ctx: RunContext, settings: LlmSettings, room: Room, files: FileStore,
                 make_llm: Callable[[AgentDef], Llm]) -> None:  # fmt: skip
        self.ctx, self.settings, self.room, self.files = ctx, settings, room, files
        self.make_llm = make_llm
        self.ticket = ctx.ticket.number
        raw = ctx.agent.raw
        # What the circle works by lies in the vault (the control room's definitions): the
        # agents' prompts and settings in their block files, the thresholds of the fixed
        # checks in the contracts. The agent file gives the defaults for models and effort.
        self.defs = room.definitions
        blocks = {a: self.defs.block(a) for a in (RESEARCH, WRITER, MANAGER, CIRCLE)}
        self.blocks = blocks

        def setting(block: str, key: str, default: Any) -> Any:
            found = blocks[block]
            return found.setting(key, default) if found else default

        self.effort: dict[str, str] = {
            "research": "medium", "write": "high", "review": "high",
        } | (raw.get("effort") or {})  # fmt: skip
        for step, block in (("research", RESEARCH), ("write", WRITER), ("review", MANAGER)):
            self.effort[step] = str(setting(block, "effort", self.effort[step]))
        self.names: dict[str, str] = w.DEFAULT_FILES | (raw.get("files") or {})
        self.max_searches = int(setting(RESEARCH, "max_searches", raw.get("max_searches", 5)))
        self.models: dict[str, Any] = dict(raw.get("models") or {})
        self.revisions = int(setting(CIRCLE, "revisions", REVISIONS))
        self.budget = float(setting(CIRCLE, "budget_eur", BUDGET_EUR))
        draft = room.kind(WRITER)
        self.words: tuple[int, int] = (
            int(param(draft, "letter-words", "min", WORDS[0])),
            int(param(draft, "letter-words", "max", WORDS[1])),
        )
        self.min_fill = float(param(draft, "cv-fill", "min", MIN_FILL))
        # from which score on the reviewer's assessment of an agent counts as passed
        self.good = {a: int(param(room.kind(a), "reviewer-score", "min", GOOD)) for a in AGENTS}
        self.llms: dict[str, Llm] = {}
        self.session = Usage()  # what this process spent (a resumed run spent more before)

        self.folder = w.application_folder(ctx)
        frozen = w.sent_on(ctx, self.folder)
        if frozen:
            raise AgentBlocked(
                f"This application was sent on {frozen}; its documents are frozen and I do "
                "not rewrite them. Move the ticket back to its column, or start a new application."
            )
        self.posting = w.read_text(ctx, f"{self.folder}/Posting.md")
        if not self.posting:
            raise AgentBlocked(f"`{self.folder}/Posting.md` is missing.")
        try:
            self.profile = load_profile(ctx.vault, application_address(ctx.vault, self.folder))
        except ProfileError as exc:
            raise AgentBlocked(f"The master CV cannot be read: {exc}") from exc
        self.body = w.instructions(ctx.agent.body)
        self.master_raw = w.read_text(ctx, MASTER_FILE)
        self.master_text = self.master_raw
        self.master_data: dict[str, Any] = yaml.safe_load(self.master_raw) or {}

        feedback = ctx.owner_feedback()
        self.plain = len(feedback)  # comments on the ticket; review-page comments follow
        self.reviewed = w.review_items(ctx.review_rounds(), first=len(feedback) + 1)
        self.numbered: dict[int, str] = {
            i: f"Comment {i}:\n{c}" for i, c in enumerate(feedback, 1)
        } | {r.number: r.prompt() for r in self.reviewed}
        self.owner = (
            w.tag("owner_feedback", "\n\n---\n\n".join(self.numbered.values()))
            if self.numbered else ""
        )  # fmt: skip
        today = date.today().isoformat()
        self.origins = {
            i: f"{ctx.ticket.ref} · {ctx.texts('origin_comment', n=i)} · {today}"
            for i in range(1, len(feedback) + 1)
        } | {
            r.number: f"{ctx.ticket.ref} · {r.sent.label} {r.item.id} · {today}"
            for r in self.reviewed
        }
        self.updates: list[MasterUpdate] = []
        self.applied = apply_updates(self.master_data, [], self.origins)
        self.previous = w.read_text(ctx, f"{self.folder}/{self.names['draft']}")
        self.research_rel = f"{self.folder}/{self.names['research']}"
        # the owner's comments of earlier rounds on this application, as the last run left them
        self.earlier = w.read_text(ctx, f"{self.folder}/{COMMENTS_FILE}")
        self.fit = w.fit_assessment(ctx)
        # assigned by the employment service: only what the owner asks to keep is kept
        self.assigned = is_assigned_folder(self.folder)
        self.name = self.folder.rsplit("/", 1)[-1]

        self.cv: w.CvPart | None = None  # the writer's CV
        self.letter: WriterLetter | None = None  # the writer's letter
        self.review: Review | None = None  # the reviewer's judgement of the first draft
        self.state: dict[str, Any] = {}
        self.run_no = 0
        self._rubric_refs: list[dict[str, Any]] = []
        # which state of the agents' definitions (prompts, settings) this run works by
        self._definition_refs: list[dict[str, Any]] = [
            b.doc.json() for b in blocks.values() if b is not None
        ]

    # -- model access and bookkeeping -----------------------------------------------------------

    def _llm(self, step: str) -> Llm:
        # the reviewer and the routing of comments use the default model unless `review` is
        # set: a model other than the writer's reads the draft
        fallbacks = {"cv": "write", "letter": "write", "brief": "review"}
        owner = {"research": RESEARCH, "cv": WRITER, "letter": WRITER}.get(step, MANAGER)
        block = self.blocks.get(owner)
        own: Any = None
        if block is not None:  # the agent's block file names its model, per call or for all
            per_call: Any = block.setting("models", {})
            named: Any = (
                cast("dict[str, Any]", per_call).get(step) if isinstance(per_call, dict) else None
            )
            own = named or block.setting("model")
        model = own or self.models.get(step) or self.models.get(fallbacks.get(step, ""))
        model = str(model or self.ctx.agent.model)
        if model not in self.llms:
            self.llms[model] = self.make_llm(replace(self.ctx.agent, model=model))
        return self.llms[model]

    def _event(self, kind: str, agent: str = "", **detail: Any) -> None:
        self.room.store.add_event(self.ticket, kind, self.room.now(), run=self.run_no,
                                  step=int(self.state.get("step", 0)), agent=agent,
                                  detail=detail)  # fmt: skip

    def _charge(self, used: Usage, agent: str) -> None:
        self.session += used
        spent: dict[str, float] = self.state["spent"]
        spent["usd"] += used.usd
        spent["list_usd"] += used.list_usd
        spent["tokens"] += used.tokens
        spent["searches"] += used.searches
        spend = self.ctx.spend
        spend.cost_eur = self.session.usd * self.settings.eur_per_usd
        spend.tokens = self.session.tokens
        spend.list_eur = self.session.list_usd * self.settings.eur_per_usd
        spend.limits = dict(self.session.limits)
        spend.credential_expires_at = self.session.credential_expires_at
        self._event("tokens", agent, tokens=used.tokens, total=int(spent["tokens"]),
                    eur=round(self.cost_eur, 4))  # fmt: skip

    @property
    def cost_eur(self) -> float:
        """What the run cost so far at list price: on the subscription nothing is billed,
        and a budget that counts only billed money would never stop a run."""
        spent: dict[str, float] = self.state["spent"]
        return max(spent["usd"], spent["list_usd"]) * self.settings.eur_per_usd

    def _reads(self, step: str) -> bool:
        """Can the model of this step look into the vault itself (read-only file tools)?"""
        return bool(getattr(self._llm(step), "reads_files", False))

    def _parse(self, step: str, agent: str, system: str, prompt: str, schema: type[BaseModel],
               images: list[bytes] | None = None, files: bool = False) -> Any:  # fmt: skip
        """``files``: the call may read the vault with file tools before it answers."""
        self._event("call_started", agent, what=step)
        effort = self.effort.get(step) or self.effort.get("write" if step != "brief" else "review")
        llm = self._llm(step)
        if files and self._reads(step):
            out, used = cast(Any, llm).parse(
                system, prompt, schema, effort or "high", tools=READ_TOOLS,
                workdir=self.ctx.vault.root, max_turns=READ_TURNS,
            )  # fmt: skip
        else:
            out, used = llm.parse(system, prompt, schema, effort or "high", images=images)
        self._charge(used, agent)
        return out

    def _save(self) -> None:
        self.state["cv"] = self.cv.model_dump() if self.cv else None
        self.state["letter"] = self.letter.model_dump() if self.letter else None
        self.state["review"] = self.review.model_dump() if self.review else None
        self.state["updates"] = [u.model_dump() for u in self.updates]
        self.room.store.update_run(self.run_no, {"state": self.state}, self.cost_eur)

    def _load(self, data: dict[str, Any]) -> None:
        self.cv = w.CvPart.model_validate(data["cv"]) if data.get("cv") else None
        self.letter = WriterLetter.model_validate(data["letter"]) if data.get("letter") else None
        self.review = Review.model_validate(data["review"]) if data.get("review") else None

    def _doc(self, agent: str, text: str, part: str = "") -> dict[str, Any]:
        """Store what an agent wrote in this step; the reference its contract carries."""
        suffix = f"-{part}" if part else ""
        rel = (f"applications/{self.name}/runs/{self.run_no}/"
               f"{self.state['step']:02d}-{agent}{suffix}.md")  # fmt: skip
        write_atomic(self.files.resolve(rel), text)
        return ref(rel, "files", self.files.root)

    # -- the owner's comments -------------------------------------------------------------------

    def _mine(self, agent: str) -> list[int]:
        assign: dict[str, str] = self.state["assign"]
        return sorted(int(n) for n, a in assign.items() if a == agent)

    def _mine_line(self, agent: str) -> str:
        if not self.numbered:
            return ""
        mine = self._mine(agent)
        assign: dict[str, str] = self.state["assign"]
        others = ", ".join(f"{n}: {a}" for n, a in sorted(assign.items(), key=lambda x: int(x[0]))
                           if a != agent)  # fmt: skip
        if not mine:
            return ("None of the owner's comments is yours to apply; other agents handle them "
                    f"({others}). Stay consistent with them.")  # fmt: skip
        line = f"Of the owner's comments, these are yours to apply: {', '.join(map(str, mine))}."
        if others:
            line += (f" The others are handled by other agents ({others}): do not apply them "
                     "yourself, but stay consistent with them.")  # fmt: skip
        return line

    def _taken(self, agent: str, items: list[w.FeedbackItem]) -> list[dict[str, Any]]:
        """Remember how ``agent`` read its comments; the field of its contract."""
        mine = set(self._mine(agent))
        kept = [i for i in items if i.number in mine]
        self.state["taken"][agent] = [i.model_dump() for i in kept]
        return [{"n": i.number, "text": i.comment, "applied": i.applied,
                 "understood": i.understood} for i in kept]  # fmt: skip

    def _brief(self) -> None:
        """The reviewer routes the owner's comments: exactly one agent each."""
        self._event("step_started", MANAGER, what="route the owner's comments")
        brief = cast(Brief, self._parse("brief", MANAGER, self.defs.prompt(MANAGER, "routing"),
                                        self.owner, Brief))  # fmt: skip
        assign = {str(a.number): a.agent for a in brief.assignments if a.number in self.numbered}
        why = {a.number: a.why for a in brief.assignments}
        for number in self.numbered:  # a comment the routing forgot goes to the writer
            assign.setdefault(str(number), WRITER)
        self.state["assign"] = assign
        self.state["why"] = {str(n): why.get(n, "") for n in self.numbered}
        self._event("step_done", MANAGER, status="green", what="comments routed")

    def _comment_rows(self) -> list[dict[str, Any]]:
        assign: dict[str, str] = self.state["assign"]
        taken: dict[str, list[dict[str, Any]]] = self.state["taken"]
        rows: list[dict[str, Any]] = []
        for number, text in self.numbered.items():
            agent = assign.get(str(number), "")
            answer = next((t for t in taken.get(agent, []) if t["number"] == number), None)
            rows.append({
                "n": number,
                "text": " ".join(text.split("\n", 1)[-1].split())[:160],
                "agent": AGENT_LABELS.get(agent, agent),
                "applied": bool(answer and answer["applied"]),
            })  # fmt: skip
        return rows

    # -- opening a run ----------------------------------------------------------------------------

    def _order_key(self) -> str:
        text = "\n\n".join(self.numbered.values())
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def _open(self) -> None:
        """Continue the run that broke, or start a new one."""
        store = self.room.store
        if store.subject(self.ticket) is None:  # started before the room knew applications
            company, _, position = self.ctx.ticket.title.partition(" – ")
            ticket = self.ctx.ticket
            self.room.subject(Subject(self.ticket, APPLICATIONS, company, position, self.folder,
                                      ticket.url, ticket.status or ""))  # fmt: skip
        last = next(iter(store.runs(CIRCLE, self.ticket, limit=1)), None)
        old: dict[str, Any] = (last.data.get("state") or {}) if last else {}
        same = bool(old) and old.get("order") == self._order_key()
        broken = last is not None and last.outcome in ("running", "error")
        # a run of an earlier circle is not continued: it starts anew
        current = old.get("ring") == list(AGENTS) and old.get("center") == list(CENTER)
        if last is not None and broken and same and current and not last.data.get("fresh"):
            self.run_no, self.state = last.number, old
            store.reopen_run(last.number)
            self._load(old)
            self._absorb([MasterUpdate.model_validate(u) for u in old["updates"]])
            waiting = self.state["queue"][0] if self.state["queue"] else MANAGER
            self._event("run_resumed", waiting, at=waiting)
            self.ctx.step(f"circle: run {self.run_no} continues at {waiting}")
            self.room.circle_started(self.ticket, self.run_no, resumed=True)
            return
        if last is not None and last.ended is None:
            store.end_run(last.number, self.room.now(), "superseded", "a new run began",
                          last.cost_eur)  # fmt: skip
        self.state = {
            "ring": list(AGENTS), "center": list(CENTER), "order": self._order_key(),
            "assign": {}, "why": {}, "round": 1, "step": 0, "queue": [], "todo": {},
            "taken": {}, "problems": {}, "verdicts": [],
            "revision": bool(self.previous and self.numbered),
            "spent": {"usd": 0.0, "list_usd": 0.0, "tokens": 0, "searches": 0},
            "cv": None, "letter": None, "review": None, "updates": [],
        }  # fmt: skip
        self.run_no = store.start_run(CIRCLE, self.ticket, self.room.now(), {}).number
        self._event("run_started", comments=len(self.numbered),
                    revision=self.state["revision"])  # fmt: skip
        self.room.circle_started(self.ticket, self.run_no)
        if self.numbered:
            self._brief()
        start = self._start()
        self.state["queue"] = clockwise(start)
        self._take_over(start)
        decision = f"order taken: {AGENT_LABELS[start]} begins"
        self._manager_contract(decision, GREEN, comments=self._comment_rows())
        self.ctx.step(f"circle: run {self.run_no}, {decision}")
        self._save()

    def _start(self) -> str:
        """Where a run begins: a revision at the first agent a comment concerns, as long as
        what the agents before it wrote is still there; everything else at research."""
        if not self.state["revision"]:
            return RESEARCH
        assigned = set(cast("dict[str, str]", self.state["assign"]).values())
        start = next((a for a in AGENTS if a in assigned), WRITER)
        if start != RESEARCH and not w.read_text(self.ctx, self.research_rel):
            return RESEARCH
        return start

    def _take_over(self, start: str) -> None:
        """The research of an earlier run stays when a revision begins at the writer: say so
        in its contract."""
        if start == WRITER:
            fields = {"notes": ref(self.research_rel, "vault", self.ctx.vault.root)}
            self._put(RESEARCH, fields, [], note="taken over from the previous run")

    # -- contracts ------------------------------------------------------------------------------

    def _put(self, agent: str, fields: dict[str, Any], problems: list[str], *, note: str = "",
             read: Check | None = None, error: str = "") -> State:  # fmt: skip
        kind = self.room.kind(agent)
        written = check_written(kind, fields)
        if problems and written.status == GREEN:
            written = Check(RED, "; ".join(problems))
        # what the fixed checks found, under the criterion of the contract it belongs to
        facts: dict[str, Any] = {}
        for problem in problems:
            facts.setdefault(fact_of(problem), []).append(problem)
        state = State(agent, self.ticket, written=written, read=read or Check(), fields=fields,
                      note=note, error=error, run=self.run_no,
                      step=int(self.state["step"]), facts=facts)  # fmt: skip
        return self.room.put(state, fulfilled=written.status == GREEN, kind=kind)

    def _again(self, agent: str, *, note: str = "", read: Check | None = None,
               fields: dict[str, Any] | None = None, grey: bool = False) -> None:  # fmt: skip
        """A new version of an agent's contract with the same content: taken over, judged,
        or no longer valid."""
        now = self.room.store.current(agent, self.ticket, self.run_no)
        if now is None:
            return
        state = State(agent, self.ticket, written=Check() if grey else now.written,
                      read=read or (Check() if grey else now.read),
                      fields=(now.fields | (fields or {})), note=note or now.note, run=self.run_no,
                      step=int(self.state["step"]),
                      facts={} if grey else dict(now.facts))  # fmt: skip
        fulfilled = not grey and state.written.status == GREEN
        self.room.put(state, fulfilled=fulfilled, kind=self.room.kind(agent))

    def _manager_contract(self, decision: str, status: str, *, reason: str = "",
                          criterion: str = "", **fields: Any) -> None:  # fmt: skip
        """``criterion``: when it is red, the criterion of the contract that failed."""
        content: dict[str, Any] = {
            "decision": decision,
            "round": self.state["round"],
            "limits": {
                "revisions": f"{self.state['round'] - 1} of {self.revisions}",
                "budget": f"{self.cost_eur:.2f} of {self.budget:.2f} €",
            },
        } | fields
        written = Check(GREEN) if status == GREEN else Check(RED, reason or decision)
        if self._definition_refs:
            content.setdefault("definitions", self._definition_refs)
        state = State(MANAGER, self.ticket, written=written, read=Check(GREEN), fields=content,
                      run=self.run_no, step=int(self.state["step"]),
                      facts={criterion: reason or decision} if criterion and status != GREEN
                      else {})  # fmt: skip
        self.room.put(state, fulfilled=status == GREEN, kind=self.room.kind(MANAGER))

    # -- the master CV ----------------------------------------------------------------------------

    def _absorb(self, updates: list[MasterUpdate],
                items: list[w.FeedbackItem] | None = None) -> None:  # fmt: skip
        """Facts the owner stated in comments go into the master CV before the next check.
        The checks run against the master as it will be written: of an assigned application
        only the facts of comments the owner asked to keep (``items``), so a draft can never
        rely on a bullet that is not written."""
        if items is not None:
            updates = w.kept_updates(updates, items, self.assigned)
        self.updates = merge(self.updates, updates)
        self.applied = apply_updates(self.master_data, self.updates, self.origins)
        self.profile.master = self.applied.master
        self.master_text = dump(self.applied.data) if self.applied.changed else self.master_raw

    def _common(self, agent: str) -> dict[str, str]:
        """What every prompt of ``agent`` is filled with. ``knowledge`` is what its block
        always reads (``access.always``), in full and as the vault holds it now."""
        return {"rules": self.defs.prompt(CIRCLE, "rules"), "agent": self.body,
                "knowledge": knowledge_text(self.ctx.vault, self.blocks.get(agent)),
                "master": self.master_text}  # fmt: skip

    def _places(self, step: str) -> str:
        return places_text(self.blocks.get(WRITER), self.folder, tools=self._reads(step))

    def _base(self) -> list[str]:
        """What the writer sees: ticket, posting, research, and the owner's order. The
        previous draft only in a revision: a new run without comments writes afresh."""
        parts = [w.tag("ticket", self.ctx.ticket.body), w.tag("posting", self.posting),
                 w.tag("research", w.read_text(self.ctx, self.research_rel))]  # fmt: skip
        if self.fit:
            parts.append(w.tag("fit_assessment", self.fit))
        if self.assigned:
            parts.append(w.tag("assignment", w.ASSIGNED_NOTE))
        if self.state["revision"]:
            parts.append(w.tag("previous_draft", self.previous))
        if self.earlier:  # what he said about earlier drafts of this application still holds
            parts.append(w.tag("earlier_comments", self.earlier))
        if self.owner:
            parts.append(self.owner)
        return parts

    @staticmethod
    def _rework(current: str, todo: list[str], checks: bool = False) -> list[str]:
        """The order for another pass. After the review the document is written again as a
        whole; a failed fixed check (``checks``) is a narrow correction."""
        if not todo:
            return []
        found = "\n".join(f"- {p}" for p in todo)
        if checks:
            return [w.tag("current_draft", current),
                    "The fixed checks of the code found these problems in <current_draft>. "
                    "Correct them and change nothing else that is good:\n" + found]  # fmt: skip
        return [w.tag("current_draft", current),
                "The reviewer read <current_draft> and found the problems below. They say what "
                "is wrong and in which direction to go, never the wording: find your own "
                "words. Solve each of them, and then return the whole document again so that "
                "it reads in one piece: change whatever else has to change for that, keep "
                "what is good, and never leave a sentence in only because it was "
                "there.\n" + found]  # fmt: skip

    # -- drafts and pages -------------------------------------------------------------------------

    def _writer_draft(self) -> Draft:
        part, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        return Draft(language=part.language, cv=part.cv, letter=letter.letter)

    def _render(self, draft: Draft, images: bool = False) -> tuple[Rendered | None, list[str]]:
        try:
            resolve_cv(draft.cv, self.profile.master, draft.language)
            return render(draft, self.profile, date.today(), images=images), []
        except (DraftError, RenderError) as exc:
            return None, [part for part in str(exc).split("; ") if part]

    def _cv_text(self, draft: Draft) -> str:
        try:
            return cv_markdown(resolve_cv(draft.cv, self.profile.master, draft.language))
        except DraftError:  # the checks report it; readers still see the choice
            return draft.cv.model_dump_json(indent=1)

    @staticmethod
    def _letter_text(draft: Draft) -> str:
        return letter_markdown(draft)

    # -- the agents -------------------------------------------------------------------------------

    def _research(self, todo: Todo) -> tuple[dict[str, Any], list[str]]:
        existing = w.read_text(self.ctx, self.research_rel)
        found = _texts(todo)
        if existing and (self.previous or found or self.state["round"] > 1):
            system = self.defs.prompt(RESEARCH, "update").format(searches=self.max_searches)
            parts = [w.tag("posting", self.posting), w.tag("research", existing), self.owner,
                     self._mine_line(RESEARCH)]  # fmt: skip
            if found:
                system += (
                    "\n<reviewer_findings> lists what the reviewer of this application "
                    "found missing or wrong in the notes: close those gaps first."
                )
                parts.append(w.tag("reviewer_findings", "\n".join(f"- {t}" for t in found)))
            prompt = "\n\n".join(p for p in parts if p)
        else:
            system = self.defs.prompt(RESEARCH).format(searches=self.max_searches)
            prompt = w.tag("posting", self.posting)
        self._event("call_started", RESEARCH, what="research")
        text, used = self._llm("research").research(system, prompt, self.max_searches,
                                                    self.effort["research"])  # fmt: skip
        self._charge(used, RESEARCH)
        write_atomic(self.ctx.vault.resolve(self.research_rel), text + "\n")
        items = [
            w.FeedbackItem(number=n, comment=self._short(n), applied=True, general=False,
                           understood="looked up; see the research notes")
            for n in self._mine(RESEARCH)
        ]  # fmt: skip
        fields = {
            "notes": self._doc(RESEARCH, text + "\n"),
            "searches": used.searches,
            "sources": len(set(re.findall(r"https?://[^\s)>\]]+", text))),
            "comments": self._taken(RESEARCH, items),
        }
        if not text.strip():
            return fields, ["the research notes are empty"]
        return fields, [] if fields["sources"] else ["no source named in the research notes"]

    def _short(self, number: int) -> str:
        return " ".join(self.numbered[number].split("\n", 1)[-1].split())[:80]

    def _tasks(self) -> tuple[str, str]:
        """What the writer's two calls are asked to do: write, follow a briefing, or revise."""
        if self.state["revision"]:
            how = (
                "<previous_draft> is what the owner read; his comments say what he wants "
                "different and, between the lines, what he wants from this application. Meet "
                "every comment that is yours in substance: understand what it is after and "
                "solve that in your own words. Never paste the wording of a comment into the "
                "document, unless he gives a text to use. "
            )
            return (
                "Revise the CV. " + how + "Put the facts the comments state into "
                "master_updates. Then make it the best CV for this posting as a whole: what "
                "nobody commented on may change where that serves the whole, and stays where "
                "it is good.",
                "Write the cover letter again as a whole. " + how + "Keep what was good in "
                "the previous draft, but never keep a sentence only because it was there: the "
                "letter has to read in one piece, as if written in one go. What nobody "
                "commented on may change where that serves the whole.",
            )
        if self.owner:
            return (
                "Write the CV for this application. The owner's comments are the briefing for "
                "it: follow those that are yours, and put the facts the comments state into "
                "master_updates.",
                "Write the cover letter for this application. The owner's comments are the "
                "briefing for it: follow those that are yours.",
            )
        return ("Write the CV for this application.",
                "Write the cover letter for this application.")  # fmt: skip

    def _write_cv(self, todo: list[str]) -> tuple[int | None, list[str]]:
        task, _ = self._tasks()
        mine = self._mine_line(WRITER)
        if mine:
            mine += " Facts about the owner in any comment still go into master_updates."
        system = self.defs.prompt(WRITER, "cv").format(**self._common(WRITER),
                                                       places=self._places("cv"))  # fmt: skip
        current = self.cv.model_dump_json(indent=1) if self.cv and todo else ""
        pages: int | None = None
        problems: list[str] = []
        for attempt in range(RETRIES + 1):
            extra = self._rework(current, todo, checks=attempt > 0) if current else []
            prompt = "\n\n".join(p for p in [*self._base(), mine, task, *extra] if p)
            self.cv = cast(w.CvPart, self._parse("cv", WRITER, system, prompt, w.CvPart,
                                                 files=True))  # fmt: skip
            self._absorb(self.cv.master_updates, self.cv.feedback)
            letter = self.letter.letter if self.letter else PLACEHOLDER
            rendered, found = self._render(Draft(language=self.cv.language, cv=self.cv.cv,
                                                 letter=letter))  # fmt: skip
            pages = rendered.pages.get("cv") if rendered else None
            problems = [p for p in found if _document(p) == "cv"]
            if rendered is not None:
                problems += check_fill(pages, rendered.fill, self.min_fill)
            if not problems:
                break
            self._event("retry", WRITER, attempt=attempt + 1, document="cv", problems=problems)
            current, todo = self.cv.model_dump_json(indent=1), problems
        return pages, problems

    def _write_letter(self, todo: list[str]) -> list[str]:
        part = cast(w.CvPart, self.cv)
        language = {"de": "German", "en": "English"}[part.language]
        _, task = self._tasks()
        places = self._places("letter")
        system = self.defs.prompt(WRITER, "letter").format(**self._common(WRITER), places=places)
        cv = self._cv_text(Draft(language=part.language, cv=part.cv, letter=PLACEHOLDER))
        words = (
            "Choose the length that serves this posting and this company; the letter fits on "
            f"one page (the code only stops a body under {self.words[0]} or over "
            f"{self.words[1]} words). `plan` is the thread you follow: decide it before you "
            "write."
        )
        current = self.letter.letter.model_dump_json(indent=1) if self.letter and todo else ""
        problems: list[str] = []
        for attempt in range(RETRIES + 1):
            extra = self._rework(current, todo, checks=attempt > 0) if current else []
            pieces = [*self._base(), w.tag("cv", cv), self._mine_line(WRITER),
                      f"{task} Write it in {language}. {words}", *extra]  # fmt: skip
            prompt = "\n\n".join(p for p in pieces if p)
            self.letter = cast(WriterLetter, self._parse("letter", WRITER, system, prompt,
                                                         WriterLetter, files=True))  # fmt: skip
            _, found = self._render(self._writer_draft())
            problems = [p for p in found if _document(p) == "letter"]
            problems += check_words(self.letter.letter, self.words)
            if not problems:
                break
            self._event("retry", WRITER, attempt=attempt + 1, document="letter",
                        problems=problems)  # fmt: skip
            current, todo = self.letter.letter.model_dump_json(indent=1), problems
        return problems

    def _writer(self, todo: Todo) -> tuple[dict[str, Any], list[str]]:
        """The CV, then the cover letter that builds on it. In the revision, only the
        document the reviewer's points name is written again."""
        rework = bool(todo) and self.cv is not None and self.letter is not None
        cv_todo, letter_todo = _texts(todo, "cv", "both"), _texts(todo, "letter", "both")
        problems: list[str] = []
        if not rework or cv_todo:
            _, problems = self._write_cv(cv_todo if rework else [])
        if not rework or letter_todo or self.letter is None:
            problems += self._write_letter(letter_todo if rework else [])
        draft = self._writer_draft()
        rendered, found = self._render(draft)
        if rendered is not None:
            found += check_fill(rendered.pages.get("cv"), rendered.fill, self.min_fill)
        problems = sorted(set(problems) | set(found))
        fields = self._writer_fields(self._doc(WRITER, self._cv_text(draft), "cv"),
                                     self._doc(WRITER, self._letter_text(draft), "letter"),
                                     rendered)  # fmt: skip
        fields["comments"] = self._taken(WRITER, self._writer_feedback())
        return fields, problems

    def _writer_feedback(self) -> list[w.FeedbackItem]:
        """How the writer read its comments: the letter call answers for what both did."""
        cv, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        return w.combine(cv, letter).feedback

    def _writer_fields(self, cv: dict[str, Any], letter: dict[str, Any],
                       rendered: Rendered | None) -> dict[str, Any]:  # fmt: skip
        part, written = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        entries = [*part.cv.positions, *part.cv.education]
        pages = dict(rendered.pages) if rendered else None
        two = rendered is not None and rendered.pages.get("cv", 0) > 1
        return {
            "cv": cv,
            "letter": letter,
            "plan": written.plan,
            "pages": pages,
            "fill": f"{rendered.fill:.0%}" if rendered is not None and two else None,
            "words": count_words(written.letter),
            "entries": {
                "positions": len(part.cv.positions),
                "education": len(part.cv.education),
                "points": sum(len(e.bullets) for e in entries),
            },
            # facts from the owner's comments for the master CV: taken, or refused with the reason
            "master_updates": {
                "done": list(self.applied.done),
                "rejected": list(self.applied.rejected),
            },
        }

    def _open_problems(self) -> dict[str, list[str]]:
        """What the fixed checks still found after the agents' own corrections, and comments
        their agent did not apply: the reviewer sees them as measured facts."""
        problems: dict[str, list[str]] = {
            a: list(p) for a, p in cast("dict[str, list[str]]", self.state["problems"]).items()
            if p and a in AGENTS
        }  # fmt: skip
        for agent, missed in self._unapplied().items():
            problems[agent] = [*problems.get(agent, []), *missed]
        return problems

    def _agent(self, agent: str) -> None:
        todo: Todo = list(cast("dict[str, Todo]", self.state["todo"]).get(agent, []))
        self._event("step_started", agent, round=self.state["round"], rework=bool(todo))
        index = AGENTS.index(agent)
        if index:  # the receiver takes its predecessor's work over
            self._again(AGENTS[index - 1],
                        read=Check(GREEN, f"taken over by {AGENT_LABELS[agent]}"))  # fmt: skip
        before = self.room.store.current(agent, self.ticket, self.run_no)
        work = {RESEARCH: self._research, WRITER: self._writer}[agent]
        fields, problems = work(todo)
        self._put(agent, fields, problems)
        cast("dict[str, list[str]]", self.state["problems"])[agent] = problems
        cast("dict[str, Todo]", self.state["todo"]).pop(agent, None)
        if before is not None:  # its work changed: what the later agents built on it is void
            queue: list[str] = self.state["queue"]
            for later in AGENTS[index + 1 :]:
                if later in queue:
                    self._again(later, grey=True, note=f"invalid since step {self.state['step']}")
        status = "red" if problems else "green"
        self._event("step_done", agent, status=status, problems=problems)
        self.ctx.step(f"circle step {self.state['step']}: {AGENT_LABELS[agent]} {status}"
                      + (f" ({'; '.join(problems)})" if problems else ""))  # fmt: skip

    # -- the reviewer -----------------------------------------------------------------------------

    def _rubrics(self) -> tuple[str, list[dict[str, Any]]]:
        """The standard the reviewer judges each agent by: the section "Rubric" of the
        agent's contract. The reference says which state of the file was used."""
        texts: list[str] = []
        refs: list[dict[str, Any]] = []
        for agent in AGENTS:
            kind = self.room.kind(agent)
            texts.append(w.tag(f"rubric_{agent}", kind.section("Rubric")))
            refs.append(kind.doc.json())
        return "\n\n".join(texts), refs

    def _unapplied(self) -> dict[str, list[str]]:
        """Comments their agent did not apply: a fixed check, no model needed."""
        out: dict[str, list[str]] = {}
        for row in self._comment_rows():
            agent = cast("dict[str, str]", self.state["assign"]).get(str(row["n"]), WRITER)
            raw = self.numbered[row["n"]].split("\n", 1)[-1].lstrip()
            if not row["applied"] and not raw.startswith("KI:"):
                out.setdefault(agent, []).append(f"comment {row['n']} of the owner was not applied")
        return out

    @staticmethod
    def _measured(rendered: Rendered, problems: dict[str, list[str]]) -> str:
        """What the code measured, in words: the reviewer trusts this over the images."""
        letter, cv = rendered.pages.get("letter", 0), rendered.pages.get("cv", 0)
        lines = [f"Cover letter: {letter} page(s). CV: {cv} page(s)."]
        if cv > 1:
            lines.append(f"The last page of the CV is filled {rendered.fill:.0%} down (a full "
                         "page is about 94 %).")  # fmt: skip
        lines.append(f"The images: first the cover letter ({letter}), then the CV ({cv}).")
        found = [p for items in problems.values() for p in items]
        if found:
            lines += ["Fixed checks still open after the writer's own corrections:",
                      *(f"- {p}" for p in found)]  # fmt: skip
        return "\n".join(lines)

    def _review_draft(self, problems: dict[str, list[str]]) -> Review | None:
        """The reviewer's judgement, or None when the draft cannot be rendered."""
        draft = self._writer_draft()
        rendered, failed = self._render(draft, images=True)
        if rendered is None:
            stored: dict[str, list[str]] = self.state["problems"]
            stored[WRITER] = sorted({*stored.get(WRITER, []), *failed})
            return None
        rubrics, self._rubric_refs = self._rubrics()
        system = self.defs.prompt(MANAGER).format(**self._common(MANAGER), rubrics=rubrics)
        rows = "\n".join(f"- comment {r['n']}: {r['agent']}, "
                         f"{'applied' if r['applied'] else 'not applied'}"
                         for r in self._comment_rows())  # fmt: skip
        cv, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        notes = [*cv.notes.decisions, *letter.notes.decisions]
        parts = [
            w.tag("posting", self.posting),
            w.tag("research", w.read_text(self.ctx, self.research_rel)),
            self.owner,
            w.tag("comments", rows) if rows else "",
            w.tag("plan", letter.plan) if letter.plan else "",
            w.tag("writer_notes", "\n".join(f"- {n}" for n in notes)) if notes else "",
            w.tag("cv", self._cv_text(draft)),
            w.tag("letter", self._letter_text(draft)),
            w.tag("previous_draft", self.previous) if self.state["revision"] else "",
            w.tag("measured", self._measured(rendered, problems)),
            "Review this application.",
        ]  # fmt: skip
        images = rendered.images.get("letter", []) + rendered.images.get("cv", [])
        prompt = "\n\n".join(p for p in parts if p)
        review = cast(Review, self._parse("review", MANAGER, system, prompt, Review, images))
        return review.model_copy(update={"points": review.points[:POINTS]})

    def _manage(self) -> str | None:
        """The reviewer's turn. After the first draft: judge it, then let it go to the owner or
        send it back once. After the revision: no second review, the owner decides. Returns
        why the circle ends, or None when it goes on."""
        self._event("step_started", MANAGER, round=self.state["round"])
        self._again(WRITER, read=Check(GREEN, f"taken over by {AGENT_LABELS[MANAGER]}"))
        self._rubric_refs = []
        problems = self._open_problems()
        if self.state["round"] > self.revisions:
            return self._close(problems)
        review = None if self.cv is None or self.letter is None else self._review_draft(problems)
        if review is None:  # the draft cannot be rendered: back to the writer without a review
            found: dict[str, list[str]] = self.state["problems"]
            problems = {a: list(p) for a, p in found.items() if p and a in AGENTS}
            problems = problems or {WRITER: ["the draft could not be rendered"]}
            todo = {a: [{"document": _document(p), "text": p} for p in items]
                    for a, items in problems.items()}  # fmt: skip
            for agent, items in problems.items():
                self._again(agent, read=Check(RED, f"Reviewer: {items[0]}"),
                            fields={"assessment": {"fixed_checks": items}})  # fmt: skip
            summary = "not reviewed, the fixed checks failed: " + "; ".join(
                p for items in problems.values() for p in items
            )
            start = next(a for a in AGENTS if a in todo)
            self._record({"scores": {}, "failing": list(problems), "summary": summary,
                          "start": start, "todo": todo, "fixed": problems})  # fmt: skip
            shown = {"comments": self._comment_rows() or None}
            return self._revise(start, todo, summary, shown)

        self.review = review
        scores: dict[str, Any] = {}
        failing: list[str] = []
        judged: dict[str, Assessment] = {a.agent: a for a in review.assessments}
        for agent in AGENTS:
            a = judged.get(agent)
            good = self.good[agent]
            score = a.score if a else good
            findings = a.findings if a else []
            scores[agent] = score
            passed = score >= good
            if not passed:
                failing.append(agent)
            self._again(agent,
                        read=Check(GREEN, f"Reviewer: score {score} of 5") if passed
                        else Check(RED, f"Reviewer: {findings[0] if findings else score}"),
                        fields={"assessment": {"score": score, "passed": passed,
                                               "findings": findings,
                                               "round": self.state["round"]}})  # fmt: skip
        todo = self._todo(review, problems)
        start = RESEARCH if todo.get(RESEARCH) else WRITER if todo.get(WRITER) else None
        self._record({"scores": scores, "failing": failing, "summary": review.summary,
                      "start": start, "todo": todo, "interview": review.invite}
                     | review.model_dump())  # fmt: skip
        shown: dict[str, Any] = {
            "scores": scores,
            "points": [{"n": i, "document": p.document, "where": p.where, "problem": p.problem,
                        "change": p.change, "view": p.view}
                       for i, p in enumerate(review.points, 1)] or None,
            "goal": {"defensible": review.defensible, "not_defensible": review.not_defensible,
                     "quality": review.quality, "invite": review.invite,
                     "summary": review.summary, "limits": review.limits},
            "judgement": self._doc(MANAGER, review_markdown(review)),
            "rubrics": self._rubric_refs or None,
            "comments": self._comment_rows() or None,
        }  # fmt: skip
        if start is None:
            self._manager_contract("accepted: no point for the writer", GREEN, **shown)
            return self._decided(ACCEPTED, review.summary)
        return self._revise(start, todo, review.summary, shown)

    def _todo(self, review: Review, problems: dict[str, list[str]]) -> dict[str, Todo]:
        """What each agent works on in the revision: the reviewer's points, the claims that
        are not defensible, the facts to look up, and what the fixed checks still found."""
        writer: Todo = [{"document": p.document,
                         "text": f"{p.where}: „{p.quote}“ – {p.problem} Direction: {p.change}"}
                        for p in review.points]  # fmt: skip
        writer += [{"document": "both", "text": f"not defensible: {c}"}
                   for c in review.not_defensible]  # fmt: skip
        writer += [{"document": _document(p), "text": p} for p in problems.get(WRITER, [])]
        research: Todo = [{"document": "both", "text": f} for f in review.research]
        research += [{"document": "both", "text": p} for p in problems.get(RESEARCH, [])]
        if research:
            facts = "; ".join(review.research) or "see the research notes"
            writer.append({"document": "letter", "text": "the research notes were completed "
                           f"({facts}): use what the letter needs"})  # fmt: skip
        return {a: t for a, t in ((RESEARCH, research), (WRITER, writer)) if t}

    def _record(self, record: dict[str, Any]) -> None:
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        verdicts.append({"round": self.state["round"], "step": self.state["step"]} | record)

    def _revise(self, start: str, todo: dict[str, Todo], summary: str,
                shown: dict[str, Any]) -> str | None:  # fmt: skip
        """Send the work back once, from ``start`` on, unless the budget is used up."""
        if self.cost_eur >= self.budget:
            stop = f"budget of {self.budget:.2f} € reached"
            self._manager_contract(f"stopped: {stop}", RED, reason=f"stopped: {stop} before "
                                   "the revision", criterion="budget", **shown)  # fmt: skip
            return self._decided(stop, summary)
        queue = clockwise(start)
        decision = (f"back to {' and '.join(AGENT_LABELS[a] for a in queue)} once; then to "
                    "the owner")  # fmt: skip
        self._manager_contract(decision, GREEN, **shown)
        self.state["round"] += 1
        self.state["queue"] = queue
        self.state["todo"] = {a: t for a, t in todo.items() if a in queue}
        self._event("manager_decision", MANAGER, decision=decision, start=start,
                    failing=[a for a in queue if a in todo])  # fmt: skip
        self.ctx.step(f"circle step {self.state['step']}: reviewer, {decision}")
        return None

    def _close(self, problems: dict[str, list[str]]) -> str:
        """After the revision: the fixed checks decide whether it ends green or red."""
        found = [p for items in problems.values() for p in items]
        if not found:
            self._manager_contract(f"{REVISED}: to the owner", GREEN,
                                   comments=self._comment_rows() or None)  # fmt: skip
            return self._decided(REVISED, "revised once after the review")
        why = "the fixed checks still fail after the revision"
        self._manager_contract(f"stopped: {why}", RED, reason=f"{why}: {'; '.join(found)}",
                               criterion="checks-closed", open=found,
                               comments=self._comment_rows() or None)  # fmt: skip
        return self._decided(why, "; ".join(found))

    def _decided(self, why: str, summary: str) -> str:
        self._event("manager_decision", MANAGER, decision=why, summary=summary)
        self.ctx.step(f"circle step {self.state['step']}: reviewer, {why}")
        return why

    # -- the run ----------------------------------------------------------------------------------

    def run(self) -> RunResult:
        self._open()
        who = MANAGER
        try:
            while True:
                queue: list[str] = self.state["queue"]
                who = queue[0] if queue else MANAGER
                self.state["step"] += 1
                if queue:
                    self._agent(who)
                    queue.pop(0)
                    self._save()
                    continue
                why = self._manage()
                self._save()
                if why is not None:
                    return self._finish(why)
        except AgentBlocked:
            self.room.store.end_run(self.run_no, self.room.now(), "blocked", "question to the "
                                    "owner", self.cost_eur)  # fmt: skip
            raise
        except Exception as exc:
            self._fail(who, exc)
            raise

    def _fail(self, who: str, exc: Exception) -> None:
        """A step broke: its contract is red with the error, and the run waits to be resumed
        at exactly this step."""
        error = f"{type(exc).__name__}: {exc}"
        try:
            now = self.room.store.current(who, self.ticket, self.run_no)
            state = State(who, self.ticket, fields=now.fields if now else {}, error=error,
                          reason=f"{AGENT_LABELS[who]} broke: {error.splitlines()[0][:160]}",
                          run=self.run_no, step=int(self.state["step"]))  # fmt: skip
            self.room.put(state, fulfilled=False, kind=self.room.kind(who))
            self._event("error", who, error=error[:500])
            self._save()
            self.room.store.end_run(self.run_no, self.room.now(), "error", error[:300],
                                    self.cost_eur)  # fmt: skip
        except Exception:  # the original error matters, not a second one while recording it
            log.exception("recording the failure of run %s failed", self.run_no)

    def _finish(self, why: str) -> RunResult:
        passed = why in (ACCEPTED, REVISED)
        draft = self._writer_draft()
        rendered, problems = self._render(draft)
        if rendered is None:
            raise RuntimeError(f"the draft still fails the checks: {'; '.join(problems)}")

        ctx, folder, names = self.ctx, self.folder, self.names
        out = {
            "letter": f"{folder}/{names['letter_text']}",
            "cv": f"{folder}/{names['cv_text']}",
            "draft": f"{folder}/{names['draft']}",
            "notes": f"{folder}/{names['notes']}",
        }
        for stale in (names["letter"], names["cv"]):  # PDFs of earlier runs would mislead
            ctx.vault.resolve(f"{folder}/{stale}").unlink(missing_ok=True)
        write_atomic(ctx.vault.resolve(out["draft"]), draft.model_dump_json(indent=1) + "\n")
        w.write_review_package(ctx, folder, names, draft, self.profile)
        if not self.previous:
            w.write_first_draft(ctx, folder, draft, self.profile)
        # every comment of the owner on this application, readable next to its documents
        ticket_comments = [self.numbered[n].split("\n", 1)[-1] for n in sorted(self.numbered)
                           if n <= self.plain]  # fmt: skip
        write_comments(ctx.vault, folder, ticket_comments)
        paths = [folder]
        if self.applied.changed and w.write_master(ctx, self.updates, self.origins):
            paths.append(MASTER_FILE)

        # the PDFs of this run: what the circle hands over (C3)
        base = f"applications/{self.name}/runs/{self.run_no}"
        for rel, data in ((f"{base}/{names['cv']}", rendered.cv),
                          (f"{base}/{names['letter']}", rendered.letter)):  # fmt: skip
            path = self.files.resolve(rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        last = verdicts[-1] if verdicts else {}
        note = "" if passed else f"ended with open findings ({why})"
        self.room.result(self.ticket, self.run_no, {
            "cv_pdf": ref(f"{base}/{names['cv']}", "files", self.files.root),
            "letter_pdf": ref(f"{base}/{names['letter']}", "files", self.files.root),
            "ticket": {"number": self.ticket, "url": ctx.ticket.url,
                       "status": ctx.contract.ai.review},
            "outcome": why if passed else f"stopped: {why}",
        }, note=note)  # fmt: skip

        answers = self._answers()
        notes = w.combine(cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)).notes
        plain = [a for n, a in sorted(answers.items()) if n <= self.plain]
        responses = w.answer_rounds(ctx, self.reviewed, answers)
        searches = int(self.state["spent"]["searches"])
        report = w.build_report(ctx, out, self.research_rel, notes, None, [], [], searches, plain)
        report += "\n\n" + self._circle_report(why, last)
        if self.reviewed:
            report += "\n\n" + w.review_answers(ctx, self.reviewed, answers)
        if self.applied.done or self.applied.rejected:
            report += "\n\n" + w.master_report(ctx, self.applied.done, self.applied.rejected)
        # only what the owner asked to keep goes to the knowledge now; the rest the learning
        # agent works out after the application was sent
        lessons = w.lessons_of(w.kept_items(answers.values(), self.assigned), self.origins)
        learned = add_lessons(ctx.vault, lessons)
        if learned:
            report += "\n\n" + w.lessons_report(lessons)
            paths += learned
        if self.assigned and len(lessons) < len(w.lessons_of(answers.values(), self.origins)):
            report += "\n\n" + w.ASSIGNED_REPORT
        if self.settings.public_url:
            url = f"{self.settings.public_url.rstrip('/')}/reviews/{quote(folder)}"
            report = ctx.texts("report_review_link", url=url) + "\n\n" + report
        write_atomic(ctx.vault.resolve(out["notes"]), report + "\n")
        self.state["result"] = {"accepted": why == ACCEPTED, "revised": why == REVISED,
                                "why": why, "rounds": int(self.state["round"]),
                                "scores": last.get("scores") or {},
                                "interview": last.get("interview"),
                                "quality": last.get("quality")}  # fmt: skip
        self._save()
        self.room.store.end_run(self.run_no, self.room.now(), "passed" if passed else "red",
                                why, self.cost_eur)  # fmt: skip
        self._event("run_ended", outcome="passed" if passed else "red", why=why)
        company = ctx.ticket.title.split(" – ", 1)[0]
        return RunResult(report=report, summary=company, paths=[*paths, *responses],
                         cost_eur=ctx.cost_eur)  # fmt: skip

    def _answers(self) -> dict[int, w.FeedbackItem]:
        """How each comment of the owner was read, by the agent that took it."""
        taken: dict[str, list[dict[str, Any]]] = self.state["taken"]
        answers: dict[int, w.FeedbackItem] = {}
        for items in taken.values():
            for item in items:
                answers[int(item["number"])] = w.FeedbackItem.model_validate(item)
        return answers

    def _circle_report(self, why: str, last: dict[str, Any]) -> str:
        """The circle's part of the report: how it ended, the reviewer's judgement of the
        first draft, the points the writer worked in, and what only the owner can settle."""
        t = self.ctx.texts
        marks = {"interview": last.get("interview") or "–", "quality": last.get("quality") or "–"}
        points: list[dict[str, Any]] = last.get("points") or []
        if why == ACCEPTED:
            lines = [t("report_circle_passed", **marks)]
        elif why == REVISED:
            lines = [t("report_circle_revised", points=len(points), **marks)]
        else:
            lines = [t("report_circle_stopped", reason=why, **marks)]
        scores: dict[str, Any] = last.get("scores") or {}
        if scores:
            lines.append(t("report_circle_scores", **{a: scores.get(a, "–") for a in AGENTS}))
        if last.get("summary"):
            lines.append(str(last["summary"]))
        if points:
            lines += ["", t("report_circle_points")]
            lines += [f"- {'CV' if p['document'] == 'cv' else 'Letter'}, {p['where']}: "
                      f"{p['problem']} → {p['change']}" for p in points]  # fmt: skip
        open_now = [p for items in self._open_problems().values() for p in items]
        if why not in (ACCEPTED, REVISED) and open_now:
            lines += ["", t("report_circle_open")] + [f"- {p}" for p in open_now]
        hard: list[str] = [*(last.get("not_defensible") or []), *(last.get("limits") or [])]
        if hard:
            lines += ["", t("report_check")] + [f"- {item}" for item in hard]
        if self.settings.public_url:
            url = (f"{self.settings.public_url.rstrip('/')}/control-room"
                   f"?process={CIRCLE}&run={self.run_no}")  # fmt: skip
            lines += ["", t("report_circle_link", url=url)]
        return "\n".join(lines)


def make_application_circle(
    settings: LlmSettings | None,
    room: Room,
    files: FileStore,
    llm_factory: Callable[[AgentDef], Llm] | None = None,
) -> Callable[[RunContext], RunResult]:
    model_settings = settings or LlmSettings()

    def from_settings(agent: AgentDef) -> Llm:
        return default_llm(agent, model_settings)

    make_llm = llm_factory or from_settings

    def run(ctx: RunContext) -> RunResult:
        return Circle(ctx, model_settings, room, files, make_llm).run()

    return run
