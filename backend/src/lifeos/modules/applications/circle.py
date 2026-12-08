"""The application circle: three agents write an application, a reader and a manager judge it.

Research → writer → editor, clockwise; each hands its work to the next one in a contract of
control room v2 (``lifeos.modules.room``). The writer writes the CV and then the cover letter
the way the application writer always did, from the sent examples and the owner's
corrections in them; the editor improves the language of both and changes nothing that is
said. In the middle, a reader reads the result the way the person who hires for the role
would, and the manager judges all of it: against a rubric per agent, against the owner's
sent applications, and against the goal of the whole – an application the owner would send
as it is, that gets him invited, and in which he can defend every claim. The manager sends
the work back to the first agent that has to change something; the agents after it run
again. The circle ends when the manager accepts, after :data:`ROUNDS` rounds, when the
budget is used up, or when a round brought no improvement. However it ends, the ticket goes
to review with the best draft.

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
from lifeos.agents.team import AgentBlocked, Proposal, RunContext, RunResult
from lifeos.core.files import FileStore
from lifeos.core.vault import write_atomic
from lifeos.modules.applications import writer as w
from lifeos.modules.applications.circle_parts import (
    BRIEF_SYSTEM,
    BUDGET_EUR,
    DEFAULT_RUBRICS,
    EDITOR_SYSTEM,
    GOOD,
    MANAGER_SYSTEM,
    READER_SYSTEM,
    ROUNDS,
    RUBRICS_DIR,
    WORDS,
    Assessment,
    Brief,
    Edit,
    Reading,
    Verdict,
    WriterLetter,
    apply_edit,
    changes_markdown,
    check_words,
    clockwise,
    count_words,
    reading_markdown,
)
from lifeos.modules.applications.master import MasterUpdate, apply_updates, dump, merge
from lifeos.modules.applications.model import Draft, DraftError, Letter, resolve_cv
from lifeos.modules.applications.profile import (
    EXAMPLE_CVS_DIR,
    GUIDE_FILE,
    MASTER_FILE,
    ProfileError,
    application_address,
    load_profile,
)
from lifeos.modules.applications.render import Rendered, RenderError, render
from lifeos.modules.applications.review import cv_markdown, letter_markdown
from lifeos.modules.room.contracts import (
    AGENT_LABELS,
    AGENTS,
    EDITOR,
    GREEN,
    MANAGER,
    READER,
    RED,
    RESEARCH,
    TYPES,
    WRITER,
    Check,
    State,
    check_written,
    ref,
)
from lifeos.modules.room.service import APPLICATIONS, CIRCLE, Room
from lifeos.modules.room.store import Subject

log = logging.getLogger("lifeos.applications.circle")

RETRIES = 2  # an agent corrects its own failed fixed checks this often before handing over
ACCEPTED = "accepted"
SEQUENCE = (*AGENTS, READER)  # who works in one pass; the manager decides after it
FIXED = [2, 0, 0]  # the measure of a round that failed the fixed checks: worse than any judged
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
        options: dict[str, Any] = raw.get("circle") or {}
        self.effort: dict[str, str] = {
            "research": "medium", "write": "high", "editor": "high", "reader": "high",
            "manager": "high",
        } | (raw.get("effort") or {})  # fmt: skip
        self.names: dict[str, str] = w.DEFAULT_FILES | (raw.get("files") or {})
        self.max_searches = int(raw.get("max_searches", 5))
        self.models: dict[str, Any] = raw.get("models") or {}
        self.rounds = int(options.get("rounds", ROUNDS))
        self.budget = float(options.get("budget_eur", BUDGET_EUR))
        words: Any = options.get("letter_words") or WORDS
        self.words: tuple[int, int] = (int(words[0]), int(words[1]))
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
        self.guide = w.read_text(ctx, GUIDE_FILE)
        self.master_raw = w.read_text(ctx, MASTER_FILE)
        self.master_text = self.master_raw
        self.master_data: dict[str, Any] = yaml.safe_load(self.master_raw) or {}
        # the owner's sent applications: what every agent that writes or judges learns from
        self.examples = w.examples(ctx)
        self.example_cvs = w.examples(ctx, EXAMPLE_CVS_DIR)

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
        self.fit = w.fit_assessment(ctx)
        self.name = self.folder.rsplit("/", 1)[-1]

        self.cv: w.CvPart | None = None  # the writer's CV
        self.letter: WriterLetter | None = None  # the writer's letter
        self.edit: Edit | None = None  # the editor's last edit
        self.edited: Draft | None = None  # the draft after the editor: what is judged and sent
        self.reading: Reading | None = None
        self.rendered: Rendered | None = None
        self.state: dict[str, Any] = {}
        self.run_no = 0
        self._rubric_refs: list[dict[str, Any]] = []

    # -- model access and bookkeeping -----------------------------------------------------------

    def _llm(self, step: str) -> Llm:
        fallbacks = {"cv": "write", "letter": "write", "editor": "write", "reader": "review",
                     "manager": "review", "brief": "manager"}  # fmt: skip
        model = self.models.get(step) or self.models.get(fallbacks.get(step, ""))
        if not model and step == "brief":
            model = self.models.get("review")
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

    def _parse(self, step: str, agent: str, system: str, prompt: str, schema: type[BaseModel],
               images: list[bytes] | None = None) -> Any:  # fmt: skip
        self._event("call_started", agent, what=step)
        effort = self.effort.get(step) or self.effort.get("write" if step != "brief" else "manager")
        out, used = self._llm(step).parse(system, prompt, schema, effort or "high", images=images)
        self._charge(used, agent)
        return out

    def _save(self) -> None:
        self.state["cv"] = self.cv.model_dump() if self.cv else None
        self.state["letter"] = self.letter.model_dump() if self.letter else None
        self.state["edit"] = self.edit.model_dump() if self.edit else None
        self.state["edited"] = self.edited.model_dump() if self.edited else None
        self.state["reading"] = self.reading.model_dump() if self.reading else None
        self.state["updates"] = [u.model_dump() for u in self.updates]
        self.room.store.update_run(self.run_no, {"state": self.state}, self.cost_eur)

    def _load(self, data: dict[str, Any]) -> None:
        self.cv = w.CvPart.model_validate(data["cv"]) if data.get("cv") else None
        self.letter = WriterLetter.model_validate(data["letter"]) if data.get("letter") else None
        self.edit = Edit.model_validate(data["edit"]) if data.get("edit") else None
        self.edited = Draft.model_validate(data["edited"]) if data.get("edited") else None
        self.reading = Reading.model_validate(data["reading"]) if data.get("reading") else None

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
        """The manager routes the owner's comments: exactly one agent each."""
        self._event("step_started", MANAGER, what="route the owner's comments")
        brief = cast(Brief, self._parse("brief", MANAGER, BRIEF_SYSTEM, self.owner, Brief))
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
        # a run of the earlier circle (strategy, CV, letter) is not continued: it starts anew
        current = old.get("ring") == list(AGENTS)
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
            "ring": list(AGENTS), "order": self._order_key(), "assign": {}, "why": {},
            "round": 1, "step": 0, "queue": [], "todo": {}, "taken": {}, "problems": {},
            "verdicts": [], "measure": None, "best": None, "fresh_writer": False,
            "revision": bool(self.previous and self.numbered),
            "spent": {"usd": 0.0, "list_usd": 0.0, "tokens": 0, "searches": 0},
            "cv": None, "letter": None, "edit": None, "edited": None, "reading": None,
            "updates": [],
        }  # fmt: skip
        self.run_no = store.start_run(CIRCLE, self.ticket, self.room.now(), {}).number
        self._event("run_started", comments=len(self.numbered),
                    revision=self.state["revision"])  # fmt: skip
        self.room.circle_started(self.ticket, self.run_no)
        if self.numbered:
            self._brief()
        start = self._start()
        self.state["queue"] = [*clockwise(start), READER]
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
        """What the agents before ``start`` wrote in an earlier run stays: load it and say so
        in their contracts."""
        before = list(AGENTS[: AGENTS.index(start)])
        note = "taken over from the previous run"
        if RESEARCH in before:
            fields = {"notes": ref(self.research_rel, "vault", self.ctx.vault.root)}
            self._put(RESEARCH, fields, [], note=note)
        if WRITER in before:
            draft = Draft.model_validate_json(self.previous)
            empty = w.Notes(decisions=[], uncertain=[], please_check=[])
            self.cv = w.CvPart(language=draft.language, cv=draft.cv, notes=empty, feedback=[])
            self.letter = WriterLetter(letter=draft.letter, notes=empty, feedback=[], plan="")
            self.state["fresh_writer"] = True  # the editor starts from this draft
            vault = self.ctx.vault.root
            fields = self._writer_fields(
                ref(f"{self.folder}/{self.names['cv_text']}", "vault", vault),
                ref(f"{self.folder}/{self.names['letter_text']}", "vault", vault),
                self._pages_of(self._writer_draft()),
            )
            self._put(WRITER, fields, [], note=note)

    # -- contracts ------------------------------------------------------------------------------

    def _put(self, agent: str, fields: dict[str, Any], problems: list[str], *, note: str = "",
             read: Check | None = None, error: str = "") -> State:  # fmt: skip
        kind = TYPES[agent]
        written = check_written(kind, fields)
        if problems and written.status == GREEN:
            written = Check(RED, "; ".join(problems))
        state = State(agent, self.ticket, written=written, read=read or Check(), fields=fields,
                      note=note, error=error, run=self.run_no,
                      step=int(self.state["step"]))  # fmt: skip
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
                      step=int(self.state["step"]))  # fmt: skip
        fulfilled = not grey and state.written.status == GREEN
        self.room.put(state, fulfilled=fulfilled, kind=TYPES[agent])

    def _manager_contract(self, decision: str, status: str, *, reason: str = "",
                          **fields: Any) -> None:  # fmt: skip
        content: dict[str, Any] = {
            "decision": decision,
            "round": self.state["round"],
            "limits": {
                "rounds": f"{self.state['round']} of {self.rounds}",
                "budget": f"{self.cost_eur:.2f} of {self.budget:.2f} €",
            },
        } | fields
        written = Check(GREEN) if status == GREEN else Check(RED, reason or decision)
        state = State(MANAGER, self.ticket, written=written, read=Check(GREEN), fields=content,
                      run=self.run_no, step=int(self.state["step"]))  # fmt: skip
        self.room.put(state, fulfilled=status == GREEN, kind=TYPES[MANAGER])

    # -- the master CV ----------------------------------------------------------------------------

    def _absorb(self, updates: list[MasterUpdate]) -> None:
        """Facts the owner stated in comments go into the master CV before the next check."""
        self.updates = merge(self.updates, updates)
        self.applied = apply_updates(self.master_data, self.updates, self.origins)
        self.profile.master = self.applied.master
        self.master_text = dump(self.applied.data) if self.applied.changed else self.master_raw

    def _common(self) -> dict[str, str]:
        return {"rules": w.RULES, "agent": self.body, "guide": self.guide,
                "master": self.master_text}  # fmt: skip

    def _base(self) -> list[str]:
        """What the writer sees: ticket, posting, research, and the owner's order. The
        previous draft only in a revision: a new run without comments writes afresh."""
        parts = [w.tag("ticket", self.ctx.ticket.body), w.tag("posting", self.posting),
                 w.tag("research", w.read_text(self.ctx, self.research_rel))]  # fmt: skip
        if self.fit:
            parts.append(w.tag("fit_assessment", self.fit))
        if self.state["revision"]:
            parts.append(w.tag("previous_draft", self.previous))
        if self.owner:
            parts.append(self.owner)
        return parts

    @staticmethod
    def _rework(current: str, todo: list[str], who: str = "The circle's manager") -> list[str]:
        if not todo:
            return []
        return [w.tag("current_draft", current),
                f"{who} found these problems in <current_draft>; fix them there and keep "
                "everything else:\n" + "\n".join(f"- {p}" for p in todo)]  # fmt: skip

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

    def _pages_of(self, draft: Draft) -> dict[str, int] | None:
        rendered, _ = self._render(draft)
        return dict(rendered.pages) if rendered else None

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
            system = w.RESEARCH_UPDATE_SYSTEM.format(searches=self.max_searches)
            parts = [w.tag("posting", self.posting), w.tag("research", existing), self.owner,
                     self._mine_line(RESEARCH)]  # fmt: skip
            if found:
                system += ("\n<manager_findings> lists what the manager of this application "
                           "found missing in the notes: close these gaps first.")  # fmt: skip
                parts.append(w.tag("manager_findings", "\n".join(f"- {t}" for t in found)))
            prompt = "\n\n".join(p for p in parts if p)
        else:
            system = w.RESEARCH_SYSTEM.format(searches=self.max_searches)
            prompt = w.tag("posting", self.posting)
        self._event("call_started", RESEARCH, what="research")
        text, used = self._llm("research").research(system, prompt, self.max_searches,
                                                    self.effort["research"])  # fmt: skip
        self._charge(used, RESEARCH)
        write_atomic(self.ctx.vault.resolve(self.research_rel), text + "\n")
        items = [
            w.FeedbackItem(number=n, comment=self._short(n), applied=True, general=False,
                           understood="looked up; see the research notes",
                           proposal_title="", proposal_body="")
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
            return (
                "Revise the CV of the previous draft: apply every comment of the owner that is "
                "yours, put the facts the comments state into master_updates, and leave "
                "everything nobody commented on as it is.",
                "Revise the cover letter of the previous draft: apply every comment of the "
                "owner that is yours and leave everything nobody commented on as it is (unless "
                "a comment asks to rewrite the letter).",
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
        system = w.CV_SYSTEM.format(**self._common(), example_cvs=self.example_cvs)
        current = self.cv.model_dump_json(indent=1) if self.cv and todo else ""
        pages: int | None = None
        problems: list[str] = []
        for attempt in range(RETRIES + 1):
            extra = self._rework(current, todo) if current else []
            prompt = "\n\n".join(p for p in [*self._base(), mine, task, *extra] if p)
            self.cv = cast(w.CvPart, self._parse("cv", WRITER, system, prompt, w.CvPart))
            self._absorb(self.cv.master_updates)
            letter = self.letter.letter if self.letter else PLACEHOLDER
            rendered, found = self._render(Draft(language=self.cv.language, cv=self.cv.cv,
                                                 letter=letter))  # fmt: skip
            pages = rendered.pages.get("cv") if rendered else None
            problems = [p for p in found if _document(p) == "cv"]
            if not problems:
                break
            self._event("retry", WRITER, attempt=attempt + 1, document="cv", problems=problems)
            current, todo = self.cv.model_dump_json(indent=1), problems
        return pages, problems

    def _write_letter(self, todo: list[str]) -> list[str]:
        part = cast(w.CvPart, self.cv)
        language = {"de": "German", "en": "English"}[part.language]
        _, task = self._tasks()
        system = w.LETTER_SYSTEM.format(**self._common(), examples=self.examples)
        cv = self._cv_text(Draft(language=part.language, cv=part.cv, letter=PLACEHOLDER))
        words = (f"The paragraphs of the letter together have {self.words[0]} to {self.words[1]} "
                 "words. `plan` is the thread you follow: decide it before you write.")  # fmt: skip
        current = self.letter.letter.model_dump_json(indent=1) if self.letter and todo else ""
        problems: list[str] = []
        for attempt in range(RETRIES + 1):
            extra = self._rework(current, todo) if current else []
            pieces = [*self._base(), w.tag("cv", cv), self._mine_line(WRITER),
                      f"{task} Write it in {language}. {words}", *extra]  # fmt: skip
            prompt = "\n\n".join(p for p in pieces if p)
            self.letter = cast(WriterLetter, self._parse("letter", WRITER, system, prompt,
                                                         WriterLetter))  # fmt: skip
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
        """The CV, then the cover letter that builds on it. Reworked, only the document the
        manager's fixes name is written again."""
        rework = bool(todo) and self.cv is not None and self.letter is not None
        cv_todo, letter_todo = _texts(todo, "cv", "both"), _texts(todo, "letter", "both")
        problems: list[str] = []
        if not rework or cv_todo:
            _, problems = self._write_cv(cv_todo if rework else [])
        if not rework or letter_todo or self.letter is None:
            problems += self._write_letter(letter_todo if rework else [])
        self.state["fresh_writer"] = True
        draft = self._writer_draft()
        rendered, found = self._render(draft)
        problems = sorted(set(problems) | set(found))
        fields = self._writer_fields(self._doc(WRITER, self._cv_text(draft), "cv"),
                                     self._doc(WRITER, self._letter_text(draft), "letter"),
                                     dict(rendered.pages) if rendered else None)  # fmt: skip
        fields["comments"] = self._taken(WRITER, self._writer_feedback())
        return fields, problems

    def _writer_feedback(self) -> list[w.FeedbackItem]:
        """How the writer read its comments: the letter call answers for what both did."""
        cv, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        return w.combine(cv, letter).feedback

    def _writer_fields(self, cv: dict[str, Any], letter: dict[str, Any],
                       pages: dict[str, int] | None) -> dict[str, Any]:  # fmt: skip
        part, written = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        entries = [*part.cv.positions, *part.cv.education]
        return {
            "cv": cv,
            "letter": letter,
            "plan": written.plan,
            "pages": pages,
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

    def _editor(self, todo: Todo) -> tuple[dict[str, Any], list[str]]:
        """The language of both documents; what is said stays as the writer left it. After a
        new draft of the writer the editor starts from it, otherwise from its own last edit."""
        fresh = bool(self.state["fresh_writer"]) or self.edited is None
        source = self._writer_draft() if fresh else cast(Draft, self.edited)
        system = EDITOR_SYSTEM.format(rules=w.RULES, guide=self.guide, examples=self.examples,
                                      low=self.words[0], high=self.words[1])  # fmt: skip
        entries = [*source.cv.positions, *source.cv.education]
        points = [{"base": b.base, "text": b.text} for e in entries for b in e.bullets]
        editable = json.dumps({"headline": source.cv.headline, "profile": source.cv.profile,
                               "points": points}, ensure_ascii=False, indent=1)  # fmt: skip
        numbered = "\n\n".join(f"[{i}] {p}" for i, p in enumerate(source.letter.paragraphs, 1))
        parts = [w.tag("posting", self.posting), self.owner, self._mine_line(EDITOR)]
        if self.state["revision"]:
            parts.append(w.tag("previous_draft", self.previous))
        parts += [w.tag("cv", self._cv_text(source)), w.tag("cv_text", editable),
                  w.tag("letter", f"{source.letter.subject}\n\n{numbered}"),
                  "Edit the language of the letter and of the CV (<cv_text> holds what you may "
                  "change in the CV, with the `base` ids of its points)."]  # fmt: skip
        found = _texts(todo)
        current = ""
        problems: list[str] = []
        for attempt in range(RETRIES + 1):
            extra = self._rework(current, found) if current else (
                ["The circle's manager asks for these changes:\n"
                 + "\n".join(f"- {t}" for t in found)] if found else []
            )  # fmt: skip
            prompt = "\n\n".join(p for p in [*parts, *extra] if p)
            self.edit = cast(Edit, self._parse("editor", EDITOR, system, prompt, Edit))
            self.edited, problems = apply_edit(source, self.edit)
            _, rendering = self._render(self.edited)
            problems += rendering + check_words(self.edited.letter, self.words)
            if not problems:
                break
            self._event("retry", EDITOR, attempt=attempt + 1, problems=problems)
            current, found = self.edit.model_dump_json(indent=1, exclude={"notes"}), problems
        self.state["fresh_writer"] = False
        edited, edit = cast(Draft, self.edited), cast(Edit, self.edit)
        rendered, _ = self._render(edited)
        fields: dict[str, Any] = {
            "cv": self._doc(EDITOR, self._cv_text(edited), "cv"),
            "letter": self._doc(EDITOR, self._letter_text(edited), "letter"),
            "changes": self._doc(EDITOR, changes_markdown(edit), "changes"),
            "changed": len(edit.changes),
            "pages": dict(rendered.pages) if rendered else None,
            "words": count_words(edited.letter),
            "comments": self._taken(EDITOR, edit.feedback),
        }
        return fields, problems

    def _reader(self, todo: Todo) -> tuple[dict[str, Any], list[str]]:
        """The application as the person who hires for the role reads it: posting, what the
        company knows about itself, both documents as text and as rendered pages."""
        del todo  # the reader is never sent back: it reads what there is
        draft = self.edited or (self._writer_draft() if self.cv and self.letter else None)
        rendered, problems = self._render(draft, images=True) if draft else (None, ["no draft"])
        if draft is None or rendered is None:
            self.reading = None
            return {}, [f"nothing to read: {'; '.join(problems)}"]
        prompt = "\n\n".join([
            w.tag("posting", self.posting),
            w.tag("research", w.read_text(self.ctx, self.research_rel)),
            w.tag("letter", self._letter_text(draft)),
            w.tag("cv", self._cv_text(draft)),
            "Read this application.",
        ])  # fmt: skip
        images = rendered.images.get("letter", []) + rendered.images.get("cv", [])
        self.reading = cast(Reading, self._parse("reader", READER, READER_SYSTEM, prompt,
                                                 Reading, images))  # fmt: skip
        reading = self.reading
        fields = {
            "judgement": self._doc(READER, reading_markdown(reading)),
            "invite": reading.invite,
            "impression": reading.impression,
            "weak": [
                {"n": i, "kind": p.kind, "where": p.where, "problem": p.problem}
                for i, p in enumerate(reading.weak, 1)
            ],  # fmt: skip
        }
        return fields, []

    def _open_problems(self) -> dict[str, list[str]]:
        """What the fixed checks found in this pass, and comments their agent did not apply:
        the manager sends them back without judging, and the reader does not read."""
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
        if agent == READER and self._open_problems():
            self.reading = None
            self._again(READER, grey=True, note="not read: the fixed checks failed first")
            self._event("step_done", agent, status="grey", problems=[])
            self.ctx.step(f"circle step {self.state['step']}: Reader skipped (fixed checks)")
            return
        index = SEQUENCE.index(agent)
        if index:  # the receiver takes its predecessor's work over
            self._again(SEQUENCE[index - 1],
                        read=Check(GREEN, f"taken over by {AGENT_LABELS[agent]}"))  # fmt: skip
        before = self.room.store.current(agent, self.ticket, self.run_no)
        work = {RESEARCH: self._research, WRITER: self._writer, EDITOR: self._editor,
                READER: self._reader}[agent]  # fmt: skip
        fields, problems = work(todo)
        self._put(agent, fields, problems)
        cast("dict[str, list[str]]", self.state["problems"])[agent] = problems
        cast("dict[str, Todo]", self.state["todo"]).pop(agent, None)
        if before is not None:  # its work changed: what the later agents built on it is void
            queue: list[str] = self.state["queue"]
            for later in SEQUENCE[index + 1 :]:
                if later in queue:
                    self._again(later, grey=True, note=f"invalid since step {self.state['step']}")
        status = "red" if problems else "green"
        self._event("step_done", agent, status=status, problems=problems)
        self.ctx.step(f"circle step {self.state['step']}: {AGENT_LABELS[agent]} {status}"
                      + (f" ({'; '.join(problems)})" if problems else ""))  # fmt: skip

    # -- the manager ------------------------------------------------------------------------------

    def _rubrics(self) -> tuple[str, list[dict[str, Any]]]:
        texts: list[str] = []
        refs: list[dict[str, Any]] = []
        for agent in AGENTS:
            rel = f"{RUBRICS_DIR}/{agent}.md"
            text = w.read_text(self.ctx, rel)
            if text:
                refs.append(ref(rel, "vault", self.ctx.vault.root))
            else:
                text = DEFAULT_RUBRICS[agent]
                refs.append({"path": f"built-in rubric: {agent}", "store": "code",
                             "rev": hashlib.sha256(text.encode()).hexdigest()[:12]})  # fmt: skip
            texts.append(w.tag(f"rubric_{agent}", text))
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

    def _judge(self) -> Verdict | None:
        """The manager's judgement, or None when the draft cannot be rendered."""
        draft = cast(Draft, self.edited)
        rendered, problems = self._render(draft, images=True)
        if rendered is None:
            stored: dict[str, list[str]] = self.state["problems"]
            stored[WRITER] = [*stored.get(WRITER, []), *problems]
            return None
        rubrics, self._rubric_refs = self._rubrics()
        system = MANAGER_SYSTEM.format(**self._common(), rubrics=rubrics,
                                       examples=self.examples, example_cvs=self.example_cvs,
                                       round=self.state["round"], rounds=self.rounds)  # fmt: skip
        rows = "\n".join(f"- comment {r['n']}: {r['agent']}, "
                         f"{'applied' if r['applied'] else 'not applied'}"
                         for r in self._comment_rows())  # fmt: skip
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        letter = cast(WriterLetter, self.letter)
        edit = cast(Edit, self.edit)
        notes = [*letter.notes.decisions, *edit.notes.decisions]
        parts = [
            w.tag("posting", self.posting),
            w.tag("research", w.read_text(self.ctx, self.research_rel)),
            self.owner,
            w.tag("comments", rows) if rows else "",
            w.tag("plan", letter.plan) if letter.plan else "",
            w.tag("notes", "\n".join(f"- {n}" for n in notes)) if notes else "",
            w.tag("cv", self._cv_text(draft)),
            w.tag("letter", self._letter_text(draft)),
            w.tag("changes", changes_markdown(edit)),
            w.tag("reader", reading_markdown(self.reading)) if self.reading else "",
            w.tag("previous_draft", self.previous) if self.state["revision"] else "",
            w.tag("previous_verdict", json.dumps(verdicts[-1], ensure_ascii=False, indent=1))
            if verdicts and verdicts[-1].get("assessments") else "",
            "Judge this round.",
        ]  # fmt: skip
        images = rendered.images.get("letter", []) + rendered.images.get("cv", [])
        prompt = "\n\n".join(p for p in parts if p)
        return cast(Verdict, self._parse("manager", MANAGER, system, prompt, Verdict, images))

    def _fallback(self, verdict: Verdict) -> tuple[str, Todo]:
        """The manager said "none" although the goal is not met: where the work goes, by the
        reader's points (language alone goes to the editor) and the claims not defensible."""
        weak = self.reading.weak if self.reading else []
        todo: Todo = [{"document": "both", "text": f"not defensible: {c}"}
                      for c in verdict.not_defensible]  # fmt: skip
        content = [p for p in weak if p.kind != "language"]
        language = [p for p in weak if p.kind == "language"]
        points = content or language
        todo += [{"document": "letter" if p.where.lower().startswith(("letter", "anschreiben"))
                  else "cv" if p.where.lower().startswith(("cv", "lebenslauf")) else "both",
                  "text": f"the reader: {p.where}, „{p.quote}“: {p.problem}"}
                 for p in points]  # fmt: skip
        if not todo:  # nothing concrete named: the writer works on the whole
            todo = [{"document": "both", "text": f"the reader would invite only {self._invite()} "
                     f"of 5: {self.reading.why if self.reading else ''}"}]  # fmt: skip
        start = EDITOR if not content and not verdict.not_defensible and language else WRITER
        return start, todo

    def _invite(self) -> int:
        return self.reading.invite if self.reading else 0

    def _manage(self) -> str | None:
        """Judge the round and decide. Returns why the circle ends, or None when it goes on."""
        self._event("step_started", MANAGER, round=self.state["round"])
        self._again(READER, read=Check(GREEN, f"taken over by {AGENT_LABELS[MANAGER]}"))
        self._rubric_refs = []
        problems = self._open_problems()
        verdict = None if problems or self.edited is None else self._judge()
        if verdict is None and not problems:  # rendering failed inside the judgement
            found: dict[str, list[str]] = self.state["problems"]
            problems = {a: list(p) for a, p in found.items() if p and a in AGENTS}
            if not problems:
                problems = {WRITER: ["the draft could not be rendered"]}

        todo: dict[str, Todo] = {}
        scores: dict[str, Any] = {}
        failing: list[str] = []
        if verdict is None:
            failing = [a for a in AGENTS if problems.get(a)]
            todo = {a: [{"document": _document(p), "text": p} for p in problems[a]]
                    for a in failing}  # fmt: skip
            for agent in failing:
                self._again(agent, read=Check(RED, f"Manager: {problems[agent][0]}"),
                            fields={"assessment": {"fixed_checks": problems[agent]}})  # fmt: skip
            start: str | None = failing[0]
            summary = "fixed checks failed: " + "; ".join(p for a in failing for p in problems[a])
            measure = list(FIXED)
            goal: dict[str, Any] | None = None
        else:
            judged = {a.agent: a for a in verdict.assessments}
            for agent in AGENTS:
                a = judged.get(agent) or Assessment(agent=agent, score=GOOD, passed=True,  # type: ignore[arg-type]
                                                    findings=[], fixes=[])  # fmt: skip
                passed = a.passed and a.score >= GOOD
                scores[agent] = a.score
                if not passed:
                    failing.append(agent)
                if a.fixes or a.findings:
                    fixes = [f.model_dump() for f in a.fixes]
                    todo[agent] = fixes or [{"document": "both", "text": f} for f in a.findings]
                reason = "" if passed else (a.findings[0] if a.findings else f"score {a.score}")
                self._again(agent,
                            read=Check(GREEN, f"Manager: score {a.score} of 5") if passed
                            else Check(RED, f"Manager: {reason}"),
                            fields={"assessment": {"score": a.score, "passed": passed,
                                                   "findings": a.findings,
                                                   "fixes": [f.model_dump() for f in a.fixes],
                                                   "round": self.state["round"]}})  # fmt: skip
            self._judge_reader(verdict)
            wanted = [verdict.restart_from] if verdict.restart_from != "none" else []
            first = [a for a in AGENTS if a in (*wanted, *failing)]
            start = first[0] if first else None
            met = verdict.defensible and verdict.quality >= GOOD and self._invite() >= GOOD
            if start is None and not met:  # the goal decides, not the manager's "none" alone
                start, extra = self._fallback(verdict)
                todo[start] = [*todo.get(start, []), *extra]
                failing = [*failing, start] if start not in failing else failing
            summary = verdict.summary
            measure = [0 if verdict.defensible else 1, -self._invite(), -verdict.quality]
            self._remember_best(measure)
            goal = {"invite": self._invite(), "quality": verdict.quality,
                    "defensible": verdict.defensible, "not_defensible": verdict.not_defensible,
                    "summary": verdict.summary}  # fmt: skip
        record: dict[str, Any] = {
            "round": self.state["round"],
            "step": self.state["step"],
            "scores": scores,
            "failing": failing,
            "summary": summary,
            "start": start,
            "todo": todo,
            "interview": self._invite() if verdict else None,
        } | (verdict.model_dump() if verdict else {"fixed": problems})
        cast("list[dict[str, Any]]", self.state["verdicts"]).append(record)

        shown: dict[str, Any] = {
            "scores": scores or None,
            "goal": goal,
            "rubrics": self._rubric_refs or None,
            "comments": self._comment_rows() or None,
        }
        previous: list[int] | None = self.state["measure"]
        self.state["measure"] = measure
        if start is None:
            self._manager_contract("accepted: nobody has to work again", GREEN, **shown)
            return self._decided(ACCEPTED, summary)
        stop = ""
        if self.state["round"] >= self.rounds:
            stop = f"limit of {self.rounds} rounds reached"
        elif self.cost_eur >= self.budget:
            stop = f"budget of {self.budget:.2f} € reached"
        elif previous is not None and measure >= previous:
            stop = "no improvement over the round before"
        if stop:
            open_at = ", ".join(AGENT_LABELS[a] for a in failing) or AGENT_LABELS[start]
            reason = f"stopped: {stop}; open at {open_at}"
            self._manager_contract(f"stopped: {stop}", RED, reason=reason, **shown)
            return self._decided(stop, summary)
        queue = [*clockwise(start), READER]
        decision = f"back to {AGENT_LABELS[start]}; then " + ", ".join(
            AGENT_LABELS[a] for a in queue[1:]
        )
        self._manager_contract(decision, GREEN, **shown)
        self.state["round"] += 1
        self.state["queue"] = queue
        self.state["todo"] = {a: t for a, t in todo.items() if a in queue}
        self._event("manager_decision", MANAGER, decision=decision, start=start, keep=[],
                    failing=failing)  # fmt: skip
        self.ctx.step(f"circle step {self.state['step']}: manager, {decision}")
        return None

    def _judge_reader(self, verdict: Verdict) -> None:
        """Which of the reader's points the manager follows: shown at the reader."""
        if self.reading is None:
            return
        followed = [f.model_dump() for f in verdict.reader]
        taken = sum(1 for f in verdict.reader if f.follow)
        self._again(READER, read=Check(GREEN, f"Manager follows {taken} of "
                                              f"{len(self.reading.weak)} points"),
                    fields={"followed": followed})  # fmt: skip

    def _decided(self, why: str, summary: str) -> str:
        self._event("manager_decision", MANAGER, decision=why, summary=summary)
        self.ctx.step(f"circle step {self.state['step']}: manager, {why}")
        return why

    def _remember_best(self, measure: list[int]) -> None:
        """Keep the best judged draft: if the circle stops red, that one goes to review."""
        best: dict[str, Any] | None = self.state["best"]
        if best is None or measure < best["key"]:
            self.state["best"] = {
                "key": measure, "round": self.state["round"],
                "cv": cast(w.CvPart, self.cv).model_dump(),
                "letter": cast(WriterLetter, self.letter).model_dump(),
                "edit": cast(Edit, self.edit).model_dump(),
                "edited": cast(Draft, self.edited).model_dump(),
                "reading": self.reading.model_dump() if self.reading else None,
            }  # fmt: skip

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
            self.room.put(state, fulfilled=False, kind=TYPES[who])
            self._event("error", who, error=error[:500])
            self._save()
            self.room.store.end_run(self.run_no, self.room.now(), "error", error[:300],
                                    self.cost_eur)  # fmt: skip
        except Exception:  # the original error matters, not a second one while recording it
            log.exception("recording the failure of run %s failed", self.run_no)

    def _finish(self, why: str) -> RunResult:
        accepted = why == ACCEPTED
        best: dict[str, Any] | None = self.state["best"]
        if not accepted and best is not None and best["round"] != self._judged_round():
            self._load(best)
            self._absorb(cast(w.CvPart, self.cv).master_updates)
            self.ctx.step(f"circle: the draft of round {best['round']} was the best, it is kept")
        draft = self.edited or self._writer_draft()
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
        paths = [folder]
        if self.applied.changed:
            write_atomic(ctx.vault.resolve(MASTER_FILE), dump(self.applied.data))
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
        note = "" if accepted else f"ended with open findings ({why})"
        self.room.result(self.ticket, self.run_no, {
            "cv_pdf": ref(f"{base}/{names['cv']}", "files", self.files.root),
            "letter_pdf": ref(f"{base}/{names['letter']}", "files", self.files.root),
            "ticket": {"number": self.ticket, "url": ctx.ticket.url,
                       "status": ctx.contract.ai.review},
            "outcome": ACCEPTED if accepted else f"stopped: {why}",
        }, note=note)  # fmt: skip

        answers = self._answers()
        cv, letter = cast(w.CvPart, self.cv), cast(WriterLetter, self.letter)
        edit_notes = self.edit.notes if self.edit else w.Notes(decisions=[], uncertain=[],
                                                               please_check=[])  # fmt: skip
        notes = w.Notes(
            decisions=cv.notes.decisions + letter.notes.decisions + edit_notes.decisions,
            uncertain=cv.notes.uncertain + letter.notes.uncertain + edit_notes.uncertain,
            please_check=(cv.notes.please_check + letter.notes.please_check
                          + edit_notes.please_check),
        )  # fmt: skip
        plain = [a for n, a in sorted(answers.items()) if n <= self.plain]
        responses = w.answer_rounds(ctx, self.reviewed, answers)
        searches = int(self.state["spent"]["searches"])
        report = w.build_report(ctx, out, self.research_rel, notes, None, [], [], searches, plain)
        report += "\n\n" + self._circle_report(accepted, why, last)
        if self.reviewed:
            report += "\n\n" + w.review_answers(ctx, self.reviewed, answers)
        if self.applied.done or self.applied.rejected:
            report += "\n\n" + w.master_report(ctx, self.applied.done, self.applied.rejected)
        if self.settings.public_url:
            url = f"{self.settings.public_url.rstrip('/')}/reviews/{quote(folder)}"
            report = ctx.texts("report_review_link", url=url) + "\n\n" + report
        write_atomic(ctx.vault.resolve(out["notes"]), report + "\n")
        self.state["result"] = {"accepted": accepted, "why": why, "rounds": self._judged_round(),
                                "scores": last.get("scores") or {},
                                "interview": last.get("interview"),
                                "quality": last.get("quality")}  # fmt: skip
        self._save()
        self.room.store.end_run(self.run_no, self.room.now(), "passed" if accepted else "red",
                                why, self.cost_eur)  # fmt: skip
        self._event("run_ended", outcome="passed" if accepted else "red", why=why)
        company = ctx.ticket.title.split(" – ", 1)[0]
        proposals = [
            Proposal(item.proposal_title, item.proposal_body)
            for item in answers.values()
            if item.general and item.proposal_title.strip() and item.proposal_body.strip()
        ]
        return RunResult(report=report, summary=company, paths=[*paths, *responses],
                         cost_eur=ctx.cost_eur, proposals=proposals)  # fmt: skip

    def _judged_round(self) -> int:
        verdicts: list[dict[str, Any]] = self.state["verdicts"]
        return int(verdicts[-1]["round"]) if verdicts else int(self.state["round"])

    def _answers(self) -> dict[int, w.FeedbackItem]:
        """How each comment of the owner was read, by the agent that took it."""
        taken: dict[str, list[dict[str, Any]]] = self.state["taken"]
        answers: dict[int, w.FeedbackItem] = {}
        for items in taken.values():
            for item in items:
                answers[int(item["number"])] = w.FeedbackItem.model_validate(item)
        return answers

    def _circle_report(self, accepted: bool, why: str, last: dict[str, Any]) -> str:
        t = self.ctx.texts
        rounds = self._judged_round()
        interview = last.get("interview") or "–"
        quality = last.get("quality") or "–"
        marks = {"interview": interview, "quality": quality}
        lines = [t("report_circle_passed", rounds=rounds, **marks) if accepted
                 else t("report_circle_stopped", reason=why, **marks)]  # fmt: skip
        scores: dict[str, Any] = last.get("scores") or {}
        if scores:
            lines.append(t("report_circle_scores", **{a: scores.get(a, "–") for a in AGENTS}))
        if last.get("summary"):
            lines.append(str(last["summary"]))
        todo: dict[str, Todo] = last.get("todo") or {}
        if not accepted and todo:
            lines += ["", t("report_circle_open")]
            lines += [f"- {AGENT_LABELS[a]}: {item['text']}"
                      for a in AGENTS for item in todo.get(a, [])]  # fmt: skip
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
