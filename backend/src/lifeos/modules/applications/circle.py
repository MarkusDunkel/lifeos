"""The application circle: research and a writer make an application, a reviewer reads it
and gives the writer points, and the writer decides what to take.

Research first looks up what the application is addressed by: the official page to apply on, the
postal address, the contact person (``facts.py``). The code puts them into the letter; no writer
can change them. Then come the notes on the company.

Research → writer, then the reviewer in the middle; each hands its work to the next in a
contract of control room v2 (``lifeos.modules.room``). The writer writes the CV and then the
cover letter. It works on its own responsibility: it gets the knowledge folder of the
applications in full (what its block states under ``access.always``) and may look into every
other application, drafts and sent ones, with read-only file tools. It corrects what the
fixed checks in the code find (words, pages, entries of the master CV, how full the second CV
page is). What the fixed checks still find, and comments of the owner the writer did not
apply, go back to the writer once.

The reviewer (since 2026-12-19) reads the posting, the two documents, the project sheet and
the owner's comments on this application, and what its block gives it about the owner. It
changes nothing itself: it gives points. They go back into the writer's own conversation, in
which it wrote its letter, so it still knows why it wrote what it wrote; it takes a point or
declines it with a reason, reads the whole once more and returns the final cover letter and
head of the CV (headline, profile). The fixed checks run on that version too; if they still
fail after its corrections, its draft goes to the owner. There is no second round: the owner
decides. (From 2026-12-18 to 12-19 the reviewer rewrote the letter itself; it brought in
claims the owner rejects, so the writer keeps the last word now.)

Since 2026-12-19 every application is written twice, by two pairs
(``lifeos.modules.applications.pairs``): research runs once, then each pair's writer and its
reviewer make one candidate. Which pair writes which candidate is
drawn by lot; the owner compares them blind and chooses one
(``lifeos.modules.applications.candidates``). After he chose, only the winning pair revises.
An application that was begun before, or a vault without two pairs, is written once, as
before. Each writer also decides whether a project sheet goes out with its candidate.

What holds beyond one application the learning agent works out after it was sent; only what
the owner asks to keep for good goes to the lessons file at the end of a run.

Every step is stored before the next one begins. A run that breaks (an error, a usage
limit, a deploy) is red at the agent it broke in and continues there when the ticket is
taken again: nothing that was already done is done twice.

The circle replaces the application writer (``writer.py``) behind
``LIFEOS_APPLICATION_CIRCLE`` and reuses its prompts, its file layout and its report, so
the review page and the board work as before.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any, cast
from urllib.parse import quote

import yaml
from pydantic import BaseModel

from lifeos.agents.config import AgentDef
from lifeos.agents.llm import Conversation, Llm, LlmSettings, Usage, default_llm
from lifeos.agents.team import AgentBlocked, RunContext, RunResult
from lifeos.core.extract.text import front_matter
from lifeos.core.files import FileStore
from lifeos.core.vault import write_atomic
from lifeos.modules.applications import candidates as cand
from lifeos.modules.applications import facts as fa
from lifeos.modules.applications import writer as w
from lifeos.modules.applications.circle_parts import (
    BUDGET_EUR,
    REVISIONS,
    WORDS,
    Brief,
    Review,
    ReviewNotes,
    Revision,
    WriterLetter,
    check_dashes,
    check_fill,
    check_lines,
    check_words,
    clockwise,
    count_words,
    fact_of,
)
from lifeos.modules.applications.knowledge import add_lessons
from lifeos.modules.applications.master import MasterUpdate, apply_updates, dump, merge
from lifeos.modules.applications.model import CvSelection, Draft, DraftError, Letter, resolve_cv
from lifeos.modules.applications.pairs import Pair, active_pairs, load_pairs
from lifeos.modules.applications.profile import (
    COMMENTS_FILE,
    MASTER_FILE,
    ProfileError,
    application_address,
    is_assigned_folder,
    load_profile,
)
from lifeos.modules.applications.render import MIN_FILL, Rendered, RenderError, render
from lifeos.modules.applications.review import cv_markdown, letter_markdown, package_yaml
from lifeos.modules.applications.service import write_comments
from lifeos.modules.reviews.package import PACKAGE_FILE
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
from lifeos.modules.room.definitions import MAIN, BlockDef
from lifeos.modules.room.service import APPLICATIONS, CIRCLE, Room
from lifeos.modules.room.store import Subject

log = logging.getLogger("lifeos.applications.circle")

READ_TOOLS = ("Read", "Glob", "Grep")  # what the writer looks around the vault with
READ_TURNS = 60  # tool calls and answers of one writing call
RETRIES = 2  # an agent corrects its own failed fixed checks this often before handing over
ACCEPTED = "accepted"  # the reviewer had no point: the draft goes to the owner as it is
REVISED = "revised once after the review"  # the writer worked the points in; the owner decides
EDITED = "reviewed, and the writer weighed the points"  # its final version goes out
KEPT = "the revision failed the fixed checks: the writer's draft goes to the owner"
PASSED = (ACCEPTED, REVISED, EDITED, KEPT)
# stands in while only the CV exists, so the CV can be rendered on its own
PLACEHOLDER = Letter(recipient=["-"], subject="-", salutation="-", paragraphs=["-"])

Todo = list[dict[str, str]]  # what an agent has to fix: {"document": cv|letter|both, "text"}


def _checks_found(problems: list[str]) -> str:
    found = "\n".join(f"- {p}" for p in problems)
    return ("The fixed checks of the code found these problems in your last answer. Correct "
            "them and change nothing else that is good:\n" + found)  # fmt: skip


def _review_text(notes: ReviewNotes) -> str:
    points = "\n".join(f"{i}. {p.point} Why: {p.why}" for i, p in enumerate(notes.points, 1))
    return (f"Would invite as it stands: {notes.invite} of 5. {notes.judgement}\n\n"
            f"{points}")  # fmt: skip


REVISE = (
    "A reviewer has read your application: the posting, the CV with your headline and profile, "
    "your cover letter and the project sheet, if one goes out. Its points are in <review>. "
    "You decide. Take a point when it makes the invitation more likely and stays true to the "
    "owner; decline it when it goes against what you know about him or what he asked for, or "
    "when it would make the letter worse. Answer every point with one sentence: why you took it "
    "or not. What you change, cut or keep is yours to decide; when you remove something from the "
    "letter or the CV that no point asked for, name it in `cut` with why, so the owner sees it. "
    "`heads_up` is for the version as it goes out now. "
    "A point may belong into the CV rather than the letter: you may change the points of the CV "
    "entries in <cv_selection> (return only the entries you change, each whole). Then read the "
    "whole application once more, as the reader will: every sentence has to stand on what is "
    "around it, and every reference has to point at something that is there. Return the cover "
    "letter and the head of the CV as they go out, whole, also where nothing changed."
)


def _revised(cv: CvSelection, revision: Revision) -> CvSelection:
    """The CV after the writer's revision: its head, and the entries it changed, by id."""
    positions = {p.id: p for p in revision.positions}
    education = {e.id: e for e in revision.education}
    return cv.model_copy(update={
        "headline": revision.headline, "profile": revision.profile,
        "positions": [positions.get(p.id, p) for p in cv.positions],
        "education": [education.get(e.id, e) for e in cv.education],
    })  # fmt: skip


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
        # the blocks of the control room; a pair puts its own writer and editor in their place
        self.base_blocks: dict[str, BlockDef | None] = blocks
        self.blocks: dict[str, BlockDef | None] = dict(blocks)
        self.pairs, self.pair_problems = load_pairs(ctx.vault, self.defs)
        self.pair: Pair | None = None  # whose candidate is being written
        self.candidate = "1"

        def setting(block: str, key: str, default: Any) -> Any:
            found = blocks[block]
            return found.setting(key, default) if found else default

        self.effort_defaults: dict[str, str] = {
            "research": "medium", "write": "high", "review": "high",
        } | (raw.get("effort") or {})  # fmt: skip
        self.effort: dict[str, str] = {}
        self._efforts()
        self.names: dict[str, str] = w.DEFAULT_FILES | (raw.get("files") or {})
        self.max_searches = int(setting(RESEARCH, "max_searches", raw.get("max_searches", 5)))
        self.max_lookups = int(setting(RESEARCH, "max_lookups", 6))
        self.models: dict[str, Any] = dict(raw.get("models") or {})
        self.revisions = int(setting(CIRCLE, "revisions", REVISIONS))
        self.budget = float(setting(CIRCLE, "budget_eur", BUDGET_EUR))
        draft = room.kind(WRITER)
        self.words: tuple[int, int] = (
            int(param(draft, "letter-words", "min", WORDS[0])),
            int(param(draft, "letter-words", "max", WORDS[1])),
        )
        self.min_fill = float(param(draft, "cv-fill", "min", MIN_FILL))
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
        self.first: Draft | None = None  # the writer's draft, before its editor read it
        self.sheets = self._sheets()  # the project sheets a writer can attach
        self.research_rel = f"{self.folder}/{self.names['research']}"
        # address, contact person and application page, as research found them
        self.facts = fa.read_facts(ctx.vault, self.folder)
        self.own: dict[str, Any] = {}  # of these, what the owner changed by hand in the draft
        # the owner's comments of earlier rounds on this application, as the last run left them
        self.earlier = w.read_text(ctx, f"{self.folder}/{COMMENTS_FILE}")
        self.fit = w.fit_assessment(ctx)
        self.fit_score = w.fit_of(ctx)  # kept with the owner's choice
        # assigned by the employment service: only what the owner asks to keep is kept
        self.assigned = is_assigned_folder(self.folder)
        self.name = self.folder.rsplit("/", 1)[-1]

        self.cv: w.CvPart | None = None  # the writer's CV
        self.letter: WriterLetter | None = None  # the writer's letter
        # the writer's conversation of its letter: the review's points come back into it
        self.talk: Conversation | None = None
        self.review: Review | None = None  # the reviewer's judgement of the first draft
        self.state: dict[str, Any] = {}
        self.run_no = 0
        # which state of the agents' definitions (prompts, settings) this run works by
        self._definition_refs: list[dict[str, Any]] = [
            b.doc.json() for b in blocks.values() if b is not None
        ]

    # -- pairs and candidates ---------------------------------------------------------------------

    def _efforts(self) -> None:
        """How hard each step thinks: what the block of its agent says, else the agent file."""
        for step, agent in (("research", RESEARCH), ("write", WRITER), ("review", MANAGER)):
            block = self.blocks.get(agent)
            default = self.effort_defaults[step]
            self.effort[step] = str(block.setting("effort", default) if block else default)

    def _prompt(self, agent: str, name: str = MAIN) -> str:
        """A prompt of ``agent``: the pair's when a pair writes, else the control room's."""
        block = self.blocks.get(agent)
        if block is not None and name in block.prompts:
            return block.prompts[name]
        return self.defs.prompt(agent, name)

    @property
    def compare(self) -> bool:
        """Two candidates are written side by side, each kept on its own."""
        plan: list[dict[str, Any]] = self.state.get("plan") or []
        return len(plan) > 1

    def _plan(self) -> list[dict[str, Any]]:
        """Who writes this run. After the owner chose, only the winning pair. An application
        begun before there were candidates is finished as one. Otherwise two pairs, by
        a balanced lot (:func:`candidates.lots_left`);
        a second run before the choice keeps the lot, so each pair revises its own draft."""
        by_key = {p.key: p for p in self.pairs}  # a paused pair still finishes its own
        active = active_pairs(self.pairs)
        first = active[0] if active else (self.pairs[0] if self.pairs else None)

        def entry(key: str, pair: Pair | None) -> dict[str, Any]:
            return {"key": key, "pair": pair.key if pair else None,
                    "version": pair.version if pair else None,
                    "label": pair.label if pair else None}  # fmt: skip

        choice = cand.read_choice(self.ctx.vault, self.folder)
        named = cand.planned(choice)
        chosen = str(choice.get("chosen") or "")
        if chosen in named:
            return [entry(chosen, by_key.get(str(named[chosen].get("pair"))) or first)]
        if set(named) == {"1", "2"} and all(str(named[k].get("pair")) in by_key for k in named):
            return [entry(k, by_key[str(named[k]["pair"])]) for k in ("1", "2")]
        if len(active) < 2 or (self.previous and not named):
            return [entry("1", first)]
        one, two = active[:2]
        left = cand.lots_left(self.ctx.vault, (one.key, two.key), but=self.folder)
        drawn = random.sample([one] * left[0] + [two] * left[1], 1)[0]
        return [entry("1", drawn), entry("2", two if drawn is one else one)]

    def _use(self, index: int) -> None:
        """Work as the pair of candidate ``index`` of the plan from here on."""
        plan: dict[str, Any] = self.state["plan"][index]
        self.candidate = str(plan["key"])
        self.pair = next((p for p in self.pairs if p.key == plan.get("pair")), None)
        self.blocks = dict(self.base_blocks)
        if self.pair is not None:
            self.blocks[WRITER], self.blocks[MANAGER] = self.pair.writer, self.pair.editor
        self._efforts()
        self._definition_refs = [b.doc.json() for b in self.blocks.values() if b is not None]
        if self.compare:  # each pair revises what it wrote itself
            self.previous = w.read_text(self.ctx, cand.candidate_rel(
                self.folder, self.candidate, f"{cand.FINAL}.json"))  # fmt: skip
        before: dict[str, Any] | None = self.state.get("facts_before")
        self.own = fa.by_hand(fa.Facts.model_validate(before) if before else None, self.previous)

    def _sheets(self) -> dict[str, dict[str, str]]:
        """The project sheets of the vault: slug -> title and text."""
        from lifeos.modules.sheets.service import SHEETS_DIR, TEXT_FILE, Sheets

        found: dict[str, dict[str, str]] = {}
        try:
            for sheet in Sheets(self.ctx.vault, self.files).list():
                text = w.read_text(self.ctx, f"{SHEETS_DIR}/{sheet['slug']}/{TEXT_FILE}")
                if text.strip():
                    found[str(sheet["slug"])] = {"title": str(sheet["title"]), "text": text}
        except Exception:  # a broken sheet must not stop an application
            log.exception("the project sheets could not be read")
        return found

    def _sheet(self) -> str:
        """What the pair decided about the project sheet: a slug, ``none``, or empty when it
        did not say (then the application keeps what it had)."""
        said = (self.letter.project_sheet if self.letter else "").strip()
        return said if said == "none" or said in self.sheets else ""

    def _sheet_task(self) -> list[str]:
        """What the letter call is told about the project sheets."""
        if not self.sheets:
            return []
        listed = "\n\n".join(f'<sheet slug="{slug}" title="{s["title"]}">\n{s["text"].strip()}'
                             "\n</sheet>" for slug, s in self.sheets.items())  # fmt: skip
        note = (
            "<project_sheets> holds the one-page project sheets the owner can send along with "
            "an application, as the company would read them. Decide whether one of them goes "
            "out with this application: set `project_sheet` to its slug (in the language of "
            'the application), or to "none" when it would not help this reader for this '
            "posting. If none goes out, the letter does not mention a project sheet. A comment "
            "of the owner about the project sheet decides."
        )
        try:
            summary = front_matter(w.read_text(self.ctx, f"{self.folder}/Application.md"))
        except ValueError:
            summary = {}
        current = str(summary.get("project_sheet") or "").strip()
        if current and self.state.get("revision"):
            note += (f" For this application it is `{current}` now: keep that unless a comment "
                     "asks for something else.")  # fmt: skip
        return [w.tag("project_sheets", listed), note]

    # -- model access and bookkeeping -----------------------------------------------------------

    def _llm(self, step: str) -> Llm:
        # the reviewer and the routing of comments use the default model unless `review` is
        # set: a model other than the writer's reads the draft
        fallbacks = {"cv": "write", "letter": "write", "brief": "review"}
        owner = {"research": RESEARCH, "cv": WRITER, "letter": WRITER}.get(step, MANAGER)
        # the routing of comments comes before any pair works: the control room's block
        block = (self.base_blocks if step == "brief" else self.blocks).get(owner)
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
               images: list[bytes] | None = None, files: bool = False,
               conversation: Conversation | None = None) -> Any:  # fmt: skip
        """``files``: the call may read the vault with file tools before it answers.
        ``conversation``: the call goes on where the last one in it ended."""
        self._event("call_started", agent, what=step)
        effort = self.effort.get(step) or self.effort.get("write" if step != "brief" else "review")
        llm = self._llm(step)
        talk: dict[str, Any] = {"conversation": conversation} if conversation else {}
        if files and self._reads(step):
            out, used = cast(Any, llm).parse(
                system, prompt, schema, effort or "high", tools=READ_TOOLS,
                workdir=self.ctx.vault.root, max_turns=READ_TURNS, **talk,
            )  # fmt: skip
        else:
            out, used = cast(Any, llm).parse(system, prompt, schema, effort or "high",
                                             images=images, **talk)  # fmt: skip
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
        current = (old.get("ring") == list(AGENTS) and old.get("center") == list(CENTER)
                   and bool(old.get("plan")))  # fmt: skip
        if last is not None and broken and same and current and not last.data.get("fresh"):
            self.run_no, self.state = last.number, old
            store.reopen_run(last.number)
            self._use(int(old.get("at", 0)))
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
            # who writes: one candidate, or two side by side; which one is at work; what
            # the finished ones made
            "plan": self._plan(), "at": 0, "done": [],
            # what the draft the owner read was addressed by
            "facts_before": self.facts.model_dump() if self.facts else None,
        }  # fmt: skip
        self._use(0)
        self.state["revision"] = bool(self.previous and self.numbered)
        self.run_no = store.start_run(CIRCLE, self.ticket, self.room.now(), {}).number
        self._event("run_started", comments=len(self.numbered), revision=self.state["revision"],
                    candidates=len(self.state["plan"]))  # fmt: skip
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
        if self.facts is None or not w.read_text(self.ctx, self.research_rel):
            return RESEARCH
        return start

    def _take_over(self, start: str) -> None:
        """The research of an earlier run stays when a revision begins at the writer: say so
        in its contract."""
        if start == WRITER:
            fields = {"notes": ref(self.research_rel, "vault", self.ctx.vault.root),
                      "facts": self._facts_field()}  # fmt: skip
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
        if self.facts is not None:
            parts.append(w.tag("address", fa.for_the_writer(self.facts)))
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

    def _look_up(self) -> None:
        """Where to apply, the postal address and the contact person, before anything else.
        Once per run: a second round of the notes does not look them up again."""
        if self.state.get("looked_up"):
            return
        system = self.defs.prompt(RESEARCH, "facts").format(searches=self.max_lookups)
        parts = [w.tag("posting", self.posting), w.tag("ticket", self.ctx.ticket.body)]
        if self.facts is not None:
            parts.append(w.tag("found_so_far", self.facts.model_dump_json(indent=1)))
        if self.own:
            parts.append(w.tag("changed_by_the_owner", json.dumps(self.own, ensure_ascii=False)))
        parts += [p for p in (self.owner, self._mine_line(RESEARCH)) if p]
        self._event("call_started", RESEARCH, what="facts")
        found, used = self._llm("research").lookup(system, "\n\n".join(parts), fa.Facts,
                                                   self.max_lookups,
                                                   self.effort["research"])  # fmt: skip
        self._charge(used, RESEARCH)
        self.facts = fa.settled(cast(fa.Facts, found))
        fa.write_facts(self.ctx.vault, self.folder, self.facts)
        if self._mine(RESEARCH):  # his comments were taken into account: they are newer
            self.own = {}
            self.state["facts_before"] = None
        self.state["looked_up"] = True

    def _facts_field(self) -> dict[str, str] | None:
        """How sure each fact is, for the contract."""
        if self.facts is None:
            return None
        return {"apply": self.facts.apply.status, "address": self.facts.address.status,
                "contact": self.facts.contact.status}  # fmt: skip

    def _research(self, todo: Todo) -> tuple[dict[str, Any], list[str]]:
        self._look_up()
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
            "facts": self._facts_field(),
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
        system = self._prompt(WRITER, "cv").format(**self._common(WRITER),
                                                   places=self._places("cv"))  # fmt: skip
        current = self.cv.model_dump_json(indent=1) if self.cv and todo else ""
        pages: int | None = None
        problems: list[str] = []
        soft = True  # lines that break badly are asked about once, nothing fails on them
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
            asked = check_lines(rendered.lonely) if rendered and soft and not problems else []
            if soft and not problems:
                asked += check_dashes([self.cv.cv.profile], "CV profile")
            if not problems and not asked:
                break
            soft = soft and not asked
            self._event("retry", WRITER, attempt=attempt + 1, document="cv",
                        problems=problems or asked)  # fmt: skip
            current, todo = self.cv.model_dump_json(indent=1), problems or asked
        return pages, problems

    def _write_letter(self, todo: list[str]) -> list[str]:
        part = cast(w.CvPart, self.cv)
        language = {"de": "German", "en": "English"}[part.language]
        _, task = self._tasks()
        places = self._places("letter")
        system = self._prompt(WRITER, "letter").format(**self._common(WRITER), places=places)
        cv = self._cv_text(Draft(language=part.language, cv=part.cv, letter=PLACEHOLDER))
        words = (
            "Choose the length that serves this posting and this company; the letter fits on "
            f"one page (the code only stops a body under {self.words[0]} or over "
            f"{self.words[1]} words). `plan` is the thread you follow: decide it before you "
            "write."
        )
        current = self.letter.letter.model_dump_json(indent=1) if self.letter and todo else ""
        problems: list[str] = []
        soft = True  # dashes in the text are asked about once, nothing fails on them
        # one conversation: a failed check and later the reviewer's points come back into it
        self.talk = Conversation()
        prompt = ""
        for attempt in range(RETRIES + 1):
            if attempt == 0:
                extra = self._rework(current, todo) if current else []
                pieces = [*self._base(), w.tag("cv", cv), *self._sheet_task(),
                          self._mine_line(WRITER), f"{task} Write it in {language}. {words}",
                          *extra]  # fmt: skip
                prompt = "\n\n".join(p for p in pieces if p)
                self.state["letter_prompt"] = prompt  # to go on after a restart
            else:
                prompt = _checks_found(todo)
            self.letter = cast(WriterLetter, self._parse("letter", WRITER, system, prompt,
                                                         WriterLetter, files=True,
                                                         conversation=self.talk))  # fmt: skip
            self.letter = self.letter.model_copy(
                update={"letter": self._addressed(self.letter.letter)})  # fmt: skip
            _, found = self._render(self._writer_draft())
            problems = [p for p in found if _document(p) == "letter"]
            problems += check_words(self.letter.letter, self.words)
            asked = check_dashes(self.letter.letter.paragraphs) if soft and not problems else []
            if not problems and not asked:
                break
            soft = soft and not asked
            self._event("retry", WRITER, attempt=attempt + 1, document="letter",
                        problems=problems or asked)  # fmt: skip
            todo = problems or asked
        return problems

    def _addressed(self, letter: Letter) -> Letter:
        """Address and salutation come from research, not from the writer."""
        return fa.addressed(letter, self.facts, cast(w.CvPart, self.cv).language, self.own)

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

    def _unapplied(self) -> dict[str, list[str]]:
        """Comments their agent did not apply: a fixed check, no model needed."""
        out: dict[str, list[str]] = {}
        for row in self._comment_rows():
            agent = cast("dict[str, str]", self.state["assign"]).get(str(row["n"]), WRITER)
            raw = self.numbered[row["n"]].split("\n", 1)[-1].lstrip()
            if not row["applied"] and not raw.startswith("KI:"):
                out.setdefault(agent, []).append(f"comment {row['n']} of the owner was not applied")
        return out

    def _manage(self) -> str | None:
        """The reviewer's turn. A draft that passes the fixed checks and took every comment is
        reviewed and the writer weighs the points; then it goes to the owner. Otherwise it goes back
        to the writer once, and after that the fixed checks decide. Returns why the circle
        ends, or None when it goes on."""
        self._event("step_started", MANAGER, round=self.state["round"])
        self._again(WRITER, read=Check(GREEN, f"taken over by {AGENT_LABELS[MANAGER]}"))
        rendered: Rendered | None = None
        self.first = None
        if self.cv is not None and self.letter is not None:
            self.first = self._writer_draft()  # what the writer made, before its editor reads
            rendered, failed = self._render(self._writer_draft())
            if rendered is None:
                stored: dict[str, list[str]] = self.state["problems"]
                stored[WRITER] = sorted({*stored.get(WRITER, []), *failed})
        problems = self._open_problems()
        if rendered is not None and not problems:
            return self._review_points()
        if self.state["round"] > self.revisions:
            return self._close(problems or {WRITER: ["the draft could not be rendered"]})
        # what the fixed checks found, and comments nobody applied, go back to the writer once
        problems = problems or {WRITER: ["the draft could not be rendered"]}
        todo = {a: [{"document": _document(p), "text": p} for p in items]
                for a, items in problems.items()}  # fmt: skip
        for agent, items in problems.items():
            self._again(agent, read=Check(RED, f"Reviewer: {items[0]}"),
                        fields={"assessment": {"fixed_checks": items}})  # fmt: skip
        summary = "not read yet, the fixed checks failed: " + "; ".join(
            p for items in problems.values() for p in items
        )
        start = next(a for a in AGENTS if a in todo)
        self._record({"scores": {}, "failing": list(problems), "summary": summary,
                      "start": start, "todo": todo, "fixed": problems})  # fmt: skip
        shown = {"comments": self._comment_rows() or None}
        return self._revise(start, todo, summary, shown)

    def _fresh_prompt(self) -> str:
        """What the reviewer reads: the posting, the two documents and the project sheet that
        goes with them, and what the owner said about this application. What else it knows
        about the owner, its pair's block decides (``access``)."""
        draft = self._writer_draft()
        parts = [w.tag("posting", self.posting), w.tag("cv", self._cv_text(draft)),
                 w.tag("letter", self._letter_text(draft)),
                 "Address, contact person and salutation were looked up and are set by the "
                 "code: give no point on them."]  # fmt: skip
        if self.sheets:
            sheet = self._sheet()
            if sheet in self.sheets:
                parts += [w.tag("project_sheet", self.sheets[sheet]["text"]),
                          "<project_sheet> goes out with this application as a third "
                          "document."]  # fmt: skip
            elif sheet == "none":
                parts.append("No project sheet goes out with this application.")
        said = [p for p in (w.tag("earlier_comments", self.earlier) if self.earlier else "",
                            self.owner) if p]  # fmt: skip
        if said:
            parts += [*said, "These are the owner's own comments on this application: what "
                      "they ask for stays; do not argue against it."]  # fmt: skip
        return "\n\n".join(parts)

    def _review_points(self) -> str:
        """The reviewer reads the application and gives points; the writer answers them in
        its own conversation and returns the final version. It passes the fixed checks, or
        the writer's draft goes to the owner."""
        system = self._prompt(MANAGER).format(**self._common(MANAGER), rubrics="")
        notes = cast(ReviewNotes, self._parse("review", MANAGER, system, self._fresh_prompt(),
                                              ReviewNotes))  # fmt: skip
        review = [{"point": p.point, "why": p.why} for p in notes.points]
        answers: list[dict[str, Any]] = []
        cut: list[str] = []
        problems: list[str] = []
        if not notes.points:
            why, decision = ACCEPTED, f"{ACCEPTED}: to the owner"
        else:
            revision, problems = self._answer(notes)
            answers = [a.model_dump() for a in revision.answers] if revision else []
            cut = list(revision.cut) if revision and not problems else []
            if revision is None or problems:
                why, decision = KEPT, f"{KEPT} ({'; '.join(problems) or 'no answer'})"
            else:
                why, decision = EDITED, f"{EDITED}: to the owner"
                cv, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
                self.cv = cv.model_copy(update={"cv": _revised(cv.cv, revision)})
                changed: dict[str, Any] = {"letter": revision.letter,
                                           "heads_up": revision.heads_up}  # fmt: skip
                said = revision.project_sheet.strip()
                if said == "none" or said in self.sheets:
                    changed["project_sheet"] = said
                self.letter = letter.model_copy(update=changed)
        taken = sum(1 for a in answers if a.get("taken"))
        text = "\n".join([f"# Review\n\nWould invite as it stands: {notes.invite} of 5\n",
                          notes.judgement, ""]
                         + [f"{i}. {p['point']} ({p['why']})" for i, p in enumerate(review, 1)]
                         + (["", "## The writer's answers", ""] if answers else [])
                         + [f"- {a['point']}: {'taken' if a['taken'] else 'declined'} – "
                            f"{a['why']}" for a in answers]
                         + (["", "## Cut without a point", ""] if cut else [])
                         + [f"- {c}" for c in cut])  # fmt: skip
        self._record({"scores": {}, "failing": [], "summary": notes.judgement, "start": None,
                      "todo": {}, "interview": notes.invite, "points": [],
                      "review": review, "answers": answers, "taken": taken, "cut": cut,
                      "open": problems})  # fmt: skip
        draft = self._writer_draft()
        self._manager_contract(
            decision, GREEN, goal={"invite": notes.invite, "summary": notes.judgement},
            judgement=self._doc(MANAGER, text + "\n"),
            cv=self._doc(MANAGER, self._cv_text(draft), "cv"),
            letter=self._doc(MANAGER, self._letter_text(draft), "letter"),
            comments=self._comment_rows() or None,
        )  # fmt: skip
        return self._decided(why, notes.judgement)

    def _answer(self, notes: ReviewNotes) -> tuple[Revision | None, list[str]]:
        """The writer weighs the reviewer's points where it wrote its letter. After a restart
        the conversation is gone: then it gets its task and its own version once more."""
        cv, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        system = self._prompt(WRITER, "letter").format(**self._common(WRITER),
                                                       places=self._places("letter"))  # fmt: skip
        entries = {"positions": [p.model_dump() for p in cv.cv.positions],
                   "education": [e.model_dump() for e in cv.cv.education]}  # fmt: skip
        ask = "\n\n".join([w.tag("review", _review_text(notes)),
                            w.tag("cv_selection", json.dumps(entries, ensure_ascii=False,
                                                             indent=1)), REVISE])  # fmt: skip
        talk = self.talk
        if talk is None or talk.turns == 0:
            talk = Conversation()
            mine = {"headline": cv.cv.headline, "profile": cv.cv.profile,
                    "letter": letter.letter.model_dump()}  # fmt: skip
            ask = "\n\n".join(p for p in [
                str(self.state.get("letter_prompt") or ""),
                w.tag("your_version", json.dumps(mine, ensure_ascii=False, indent=1)),
                "<your_version> is what you wrote for this task.", ask] if p)  # fmt: skip
        revision: Revision | None = None
        problems: list[str] = []
        soft = True
        before, _ = self._render(self._writer_draft())
        known: set[str] = set(before.lonely) if before else set()  # asked with the CV already
        for attempt in range(RETRIES + 1):
            revision = cast(Revision, self._parse("letter", WRITER, system, ask, Revision,
                                                  files=True, conversation=talk))  # fmt: skip
            revision = revision.model_copy(update={"letter": self._addressed(revision.letter)})
            rendered, problems = self._render(Draft(language=cv.language,
                                                    cv=_revised(cv.cv, revision),
                                                    letter=revision.letter))  # fmt: skip
            problems += check_words(revision.letter, self.words)
            if rendered is not None:
                problems += check_fill(rendered.pages.get("cv"), rendered.fill, self.min_fill)
            new = [x for x in rendered.lonely if x not in known] if rendered else []
            asked = check_lines(new) if soft and not problems else []
            if soft and not problems:
                asked += check_dashes(revision.letter.paragraphs)
            if not problems and not asked:
                break
            soft = soft and not asked
            self._event("retry", WRITER, attempt=attempt + 1, document="revision",
                        problems=problems or asked)  # fmt: skip
            ask = _checks_found(problems or asked)
        return revision, problems

    def _record(self, record: dict[str, Any]) -> None:
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        verdicts.append({"round": self.state["round"], "step": self.state["step"],
                         "candidate": self.candidate} | record)  # fmt: skip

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
                if why is not None:
                    self._keep(why)
                    more = self._advance()
                    self._save()
                    if more:
                        continue
                    return self._finish()
                self._save()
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

    # -- candidates: keeping one, going on to the next --------------------------------------------

    def _keep(self, why: str) -> None:
        """The candidate is done: remember what its writer made, what it made of the review,
        and how it ended, before the next pair starts from nothing."""
        final = self._writer_draft() if self.cv is not None and self.letter is not None else None
        first = self.first or final
        usable = final is not None and self._render(final)[0] is not None
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        nothing: dict[str, Any] = {}
        last = next((v for v in reversed(verdicts) if v.get("candidate") == self.candidate),
                    nothing)  # fmt: skip
        plan: dict[str, Any] = self.state["plan"][int(self.state["at"])]
        entry: dict[str, Any] = plan | {
            "why": why,
            "passed": why in PASSED,
            "usable": usable,
            "draft": first.model_dump() if first else None,
            "final": final.model_dump() if final else None,
            "cv": self.cv.model_dump() if self.cv else None,
            "letter": self.letter.model_dump() if self.letter else None,
            "taken": dict(cast("dict[str, Any]", self.state["taken"])),
            "invite": last.get("interview"),
            "summary": last.get("summary") or "",
            "review": last.get("review") or [],
            "answers": last.get("answers") or [],
            "cut": last.get("cut") or [],
            "sheet": self._sheet() or None,
            "heads_up": fa.heads_up(self.letter.heads_up) if self.letter else [],
        }
        if first is not None and final is not None:
            entry["kept"] = cand.kept_share(first.letter, final.letter)
            entry["words"] = {"draft": count_words(first.letter),
                              "final": count_words(final.letter)}  # fmt: skip
        cast("list[dict[str, Any]]", self.state["done"]).append(entry)
        self._event("candidate_done", MANAGER, candidate=self.candidate, outcome=why,
                    usable=usable)  # fmt: skip

    def _advance(self) -> bool:
        """Go on to the next candidate of the plan: its pair starts at the writer, with the
        same research and the same comments. False when all are written."""
        plan: list[dict[str, Any]] = self.state["plan"]
        if int(self.state["at"]) + 1 >= len(plan):
            return False
        self.state["at"] = int(self.state["at"]) + 1
        self.cv = self.letter = self.review = self.first = None
        self.state["round"] = 1
        self.state["queue"] = [WRITER]
        self.state["todo"] = {}
        cast("dict[str, Any]", self.state["problems"]).pop(WRITER, None)
        cast("dict[str, Any]", self.state["taken"]).pop(WRITER, None)
        self._use(int(self.state["at"]))
        self.state["revision"] = bool(self.previous and self.numbered)
        self._event("candidate_started", WRITER, candidate=self.candidate)
        self.ctx.step(f"circle: candidate {self.candidate} of {len(plan)} begins")
        return True

    def _restore(self, entry: dict[str, Any]) -> None:
        """Work on a finished candidate again: its documents and how its comments were read."""
        self.cv = w.CvPart.model_validate(entry["cv"])
        self.letter = WriterLetter.model_validate(entry["letter"])
        self.state["taken"] = entry["taken"]
        self.candidate = str(entry["key"])

    def _write_candidates(self, usable: list[dict[str, Any]]) -> None:
        """Two candidates stand side by side: keep each in the folder, and start the owner's
        choice anew. When only one can be shown, it is the application's documents at once."""
        vault, folder = self.ctx.vault, self.folder
        done: list[dict[str, Any]] = self.state["done"]
        for entry in usable:
            key = str(entry["key"])
            for stage in (cand.DRAFT, cand.FINAL):
                cand.store(vault, folder, key, stage, Draft.model_validate(entry[stage]),
                           self.profile.master)  # fmt: skip
            cand.store_review(vault, folder, key, entry.get("invite"),
                              str(entry.get("summary") or ""), entry.get("review") or [],
                              entry.get("answers") or [], entry.get("cut") or [])  # fmt: skip
            vault.resolve(cand.candidate_rel(folder, key, f"{cand.EDITED}.json")).unlink(
                missing_ok=True)  # fmt: skip
        both = len(usable) == len(done) and all(c["passed"] for c in done)
        choice: dict[str, Any] = {
            "ticket": self.ticket, "run": self.run_no, "created": date.today().isoformat(),
            "assigned": self.assigned,
            "fit": self.fit_score,
            # a vote for the pair learning only when two full candidates stood side by side
            "counts": both and len(done) > 1,
            "candidates": {
                str(c["key"]): {k: c.get(k) for k in ("pair", "version", "label", "passed",
                                                      "usable", "invite", "summary", "kept",
                                                      "words", "sheet",
                                                      "heads_up")} | {"outcome": c["why"]}
                for c in done
            },
        }  # fmt: skip
        names = {k: self.names[k] for k in ("draft", "letter_text", "cv_text")}
        if len(usable) == 1:  # nothing to compare: the one that can be shown is taken
            key = str(usable[0]["key"])
            cand.adopt(vault, folder, key, names)
            choice |= {"chosen": key, "auto": True,
                       "chosen_at": self.room.now()}  # fmt: skip
        else:  # the documents of an earlier round would be taken for the choice
            for name in names.values():
                vault.resolve(f"{folder}/{name}").unlink(missing_ok=True)
        cand.write_choice(vault, folder, choice)

    def _finish(self) -> RunResult:
        done: list[dict[str, Any]] = self.state["done"]
        usable = [c for c in done if c["usable"]]
        if not usable:
            found = [p for items in self._open_problems().values() for p in items]
            raise RuntimeError("the draft still fails the checks: "
                               + ("; ".join(found) or "it cannot be rendered"))  # fmt: skip
        compare = self.compare
        lead = usable[0]  # whose bookkeeping the report shows
        self._restore(lead)
        passed = all(c["passed"] for c in done)
        failed = next((c for c in done if not c["passed"]), None)
        why = str(lead["why"]) if failed is None else str(failed["why"])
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
        if compare:
            self._write_candidates(usable)
            labels = {"letter": ctx.texts("report_letter"), "cv": ctx.texts("report_cv"),
                      "notes": ctx.texts("review_notes"),
                      "research": ctx.texts("review_research")}  # fmt: skip
            write_atomic(ctx.vault.resolve(f"{folder}/{PACKAGE_FILE}"),
                         package_yaml(ctx.ticket.title, ctx.ticket.ref, names, labels))  # fmt: skip
        else:
            write_atomic(ctx.vault.resolve(out["draft"]), draft.model_dump_json(indent=1) + "\n")
            w.write_review_package(ctx, folder, names, draft, self.profile)
            if not self.previous:
                w.write_first_draft(ctx, folder, draft, self.profile)
            sheet = self._sheet()
            if sheet:  # the pair decided whether the project sheet goes out with it
                cand.update_summary(ctx.vault, folder, {"project_sheet": sheet})
        # every comment of the owner on this application, readable next to its documents
        ticket_comments = [self.numbered[n].split("\n", 1)[-1] for n in sorted(self.numbered)
                           if n <= self.plain]  # fmt: skip
        write_comments(ctx.vault, folder, ticket_comments)
        paths = [folder]
        if self.applied.changed and w.write_master(ctx, self.updates, self.origins):
            paths.append(MASTER_FILE)

        # the PDFs of this run: what the circle hands over (C3)
        base = f"applications/{self.name}/runs/{self.run_no}"
        stored = [(f"{base}/{names['cv']}", rendered.cv),
                  (f"{base}/{names['letter']}", rendered.letter)]  # fmt: skip
        for other in usable[1:]:
            made, _ = self._render(Draft.model_validate(other["final"]))
            if made is not None:
                stored += [
                    (f"{base}/candidate-{other['key']}-{names['cv']}", made.cv),
                    (f"{base}/candidate-{other['key']}-{names['letter']}", made.letter),
                ]
        for rel, data in stored:
            path = self.files.resolve(rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        nothing: dict[str, Any] = {}
        last = next((v for v in reversed(verdicts) if v.get("candidate") == lead["key"]),
                    verdicts[-1] if verdicts else nothing)  # fmt: skip
        note = "" if passed else f"ended with open findings ({why})"
        if compare and len(usable) > 1:
            outcome = f"{len(usable)} candidates wait for the owner's choice"
        else:
            outcome = why if passed else f"stopped: {why}"
        self.room.result(self.ticket, self.run_no, {
            "cv_pdf": ref(f"{base}/{names['cv']}", "files", self.files.root),
            "letter_pdf": ref(f"{base}/{names['letter']}", "files", self.files.root),
            "ticket": {"number": self.ticket, "url": ctx.ticket.url,
                       "status": ctx.contract.ai.review},
            "outcome": outcome,
        }, note=note)  # fmt: skip

        answers = self._answers()
        notes = w.combine(cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)).notes
        plain = [a for n, a in sorted(answers.items()) if n <= self.plain]
        responses = w.answer_rounds(ctx, self.reviewed, answers)
        searches = int(self.state["spent"]["searches"])
        if compare and len(usable) > 1:
            # blind: nothing here says which pair wrote which, or what an editor thought
            report = self._compare_report(len(usable), plain, searches)
        else:
            report = w.build_report(ctx, out, self.research_rel, notes, None, [], [], searches,
                                    plain)  # fmt: skip
            report += "\n\n" + self._circle_report(why, last)
            if compare:
                report += "\n\n" + ctx.texts("report_candidate_single")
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
        if self.pair_problems:
            report += "\n\n" + "\n".join(
                ["**Pairs that could not be used**", *(f"- {p}" for p in self.pair_problems)]
            )
        if self.settings.public_url:
            url = f"{self.settings.public_url.rstrip('/')}/reviews/{quote(folder)}"
            report = ctx.texts("report_review_link", url=url) + "\n\n" + report
        write_atomic(ctx.vault.resolve(out["notes"]), report + "\n")
        short = self._ticket_report(out, answers, why, last, lead,
                                    blind=compare and len(usable) > 1)  # fmt: skip
        self.state["result"] = {"accepted": why == ACCEPTED, "revised": why == REVISED,
                                "edited": why == EDITED,
                                "why": why, "rounds": int(self.state["round"]),
                                "scores": last.get("scores") or {},
                                "interview": None if compare else last.get("interview"),
                                "quality": last.get("quality"),
                                "candidates": [
                                    {k: c.get(k) for k in ("key", "pair", "version", "why",
                                                           "passed", "usable", "kept")}
                                    for c in done]}  # fmt: skip
        self._save()
        self.room.store.end_run(self.run_no, self.room.now(), "passed" if passed else "red",
                                why, self.cost_eur)  # fmt: skip
        self._event("run_ended", outcome="passed" if passed else "red", why=why)
        company = ctx.ticket.title.split(" – ", 1)[0]
        return RunResult(report=short, summary=company, paths=[*paths, *responses],
                         cost_eur=ctx.cost_eur)  # fmt: skip

    def _ticket_report(self, out: dict[str, str], answers: dict[int, w.FeedbackItem], why: str,
                       last: dict[str, Any], lead: dict[str, Any], blind: bool) -> str:  # fmt: skip
        """What stands on the ticket: the links, where to apply and to whom, and at most five
        things the owner has to know. Everything else is in the full report (the notes).
        ``blind``: he has not chosen yet, so nothing about a candidate is said here."""
        ctx, t = self.ctx, self.ctx.texts
        lines: list[str] = []
        if self.settings.public_url:
            url = f"{self.settings.public_url.rstrip('/')}/reviews/{quote(self.folder)}"
            lines += [t("report_review_link", url=url), ""]
        if blind:
            name, web = t("report_full"), ctx.vault_web_url
            link = f"[{name}]({web}/blob/main/{quote(out['notes'])})" if web else \
                f"{name} (`{out['notes']}`)"  # fmt: skip
            lines += [t("report_candidates", count=len(self.state["done"])), "", link]
        else:
            lines.append(w.files_line(ctx, out, full=True))
        if self.facts is not None:
            lines += ["", *fa.facts_lines(self.facts, t)]
            if "recipient" in self.own:
                lines.append("- " + t("facts_own_address", lines=", ".join(self.own["recipient"])))
        items: list[str] = [] if blind else list(lead.get("heads_up") or [])
        if items:
            lines += ["", t("report_heads_up"), *(f"- {i}" for i in items)]
        if answers:
            missed = [a for a in answers.values() if not a.applied]
            lines += ["", t("report_applied", done=len(answers) - len(missed),
                            count=len(answers))]  # fmt: skip
            lines += [t("report_not_applied", comment=a.comment, understood=a.understood)
                      for a in missed]  # fmt: skip
        if not blind:
            if why not in PASSED:
                marks = {"interview": last.get("interview") or "–",
                         "quality": last.get("quality") or "–"}  # fmt: skip
                lines += ["", t("report_circle_stopped", reason=why, **marks)]
            if self.compare:
                lines += ["", t("report_candidate_single")]
        if self.pair_problems:
            lines += ["", "**Pairs that could not be used**",
                      *(f"- {p}" for p in self.pair_problems)]  # fmt: skip
        return "\n".join(lines)

    def _compare_report(self, count: int, plain: list[w.FeedbackItem], searches: int) -> str:
        """The report while the owner has not chosen: where to compare, nothing that tells
        the candidates apart."""
        t = self.ctx.texts
        lines = [t("report_candidates", count=count)]
        if plain:
            lines += ["", t("report_comments")] + [
                t("report_comment_general" if item.general else "report_comment_this",
                  comment=item.comment, understood=item.understood)
                for item in plain
            ]  # fmt: skip
        name = self.research_rel.rsplit("/", 1)[-1]
        lines += ["", t("report_research", searches=searches,
                        link=f"{name} (`{self.research_rel}`)")]  # fmt: skip
        if self.settings.public_url:
            url = (f"{self.settings.public_url.rstrip('/')}/control-room"
                   f"?process={CIRCLE}&run={self.run_no}")  # fmt: skip
            lines += ["", t("report_circle_link", url=url)]
        return "\n".join(lines)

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
        review: list[dict[str, Any]] = last.get("review") or []
        given: list[dict[str, Any]] = last.get("answers") or []
        answers = {int(a["point"]): a for a in given if "point" in a}
        if why == EDITED:
            lines = [t("report_circle_edited", points=len(review),
                       taken=int(last.get("taken") or 0), **marks)]  # fmt: skip
        elif why == KEPT:
            lines = [t("report_circle_kept", **marks)]
        elif why == ACCEPTED:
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
        if review:
            lines += ["", t("report_circle_review")]
            for i, p in enumerate(review, 1):
                a = answers.get(i)
                said = (f" → {'taken' if a['taken'] else 'declined'}: {a['why']}" if a
                        else "")  # fmt: skip
                lines.append(f"{i}. {p['point']}{said}")
        cut: list[str] = last.get("cut") or []
        if cut:
            lines += ["", t("report_circle_cut")] + [f"- {c}" for c in cut]
        if points:
            lines += ["", t("report_circle_points")]
            lines += [f"- {'CV' if p['document'] == 'cv' else 'Letter'}, {p['where']}: "
                      f"{p['problem']} → {p['change']}" for p in points]  # fmt: skip
        open_now = [p for items in self._open_problems().values() for p in items]
        if why not in PASSED and open_now:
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
