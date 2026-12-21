"""The application writer: an agent workflow that drafts the cover letter and CV.

A fixed sequence of model calls, enforced by the code. The calls go to the Messages API
(:class:`AnthropicLlm`, billed per token) or through Claude Code to the owner's Claude
subscription (:class:`ClaudeCodeLlm`); the workflow is the same:

1. **research** – the company, with server-side web search (capped); on a revision the
   notes are checked and completed, above all on what the owner's comments ask about,
2. **write** – first the CV (a selection from the master CV) with the bookkeeping, then
   the cover letter in a call of its own that sees the finished CV, each as structured
   output; together they are the :class:`Draft`; facts the owner states in comments
   come back as master updates
   and are applied to the master CV first (``master.py``), so the draft can use them,
3. **check** – deterministic checks (ids against the master CV, page limits via Typst)
   and a separate reviewer call that answers the agent's checklist; it sees the rendered
   pages as images and, on a revision, the previous draft (uncommented content stays),
4. **revise** – only when something failed, at most ``max_revisions`` rounds,
5. **files** – letter and CV as Markdown, ``draft.json``, research, notes and
   ``review.yaml`` in the application folder, and the updated master CV. The PDFs are
   generated on the review page; they are stored only when the application is sent (the
   package is frozen then, and a frozen application is never rewritten).

The model only returns content; the team (``lifeos.agents.team``) does the board writes,
the run log and the commit. Posting texts and web pages are data, never instructions;
only comments of the owner are – and they win over the master CV and the guide.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any
from urllib.parse import quote

import yaml
from pydantic import BaseModel, Field

from lifeos.agents.config import AgentDef
from lifeos.agents.llm import (  # noqa: F401 - re-exported for callers of the writer
    AnthropicLlm,
    ClaudeCodeLlm,
    Llm,
    LlmSettings,
    ModelRefused,
    Usage,
    default_llm,
    usage_usd,
)
from lifeos.agents.team import AgentBlocked, RunContext, RunResult
from lifeos.core.vault import write_atomic
from lifeos.modules.applications.knowledge import add_lessons
from lifeos.modules.applications.master import MasterUpdate, apply_updates, dump, merge
from lifeos.modules.applications.model import (
    CvSelection,
    Draft,
    DraftError,
    Language,
    Letter,
    resolve_cv,
)
from lifeos.modules.applications.profile import (
    FIRST_DRAFT_CV,
    FIRST_DRAFT_LETTER,
    LESSONS_FILE,
    MASTER_FILE,
    ProfileError,
    application_address,
    is_assigned_folder,
    load_profile,
)
from lifeos.modules.applications.render import RenderError, render
from lifeos.modules.applications.review import cv_markdown, letter_markdown, package_yaml
from lifeos.modules.applications.service import INDEX_FILE, write_comments
from lifeos.modules.reviews.handoff import SentRound, where
from lifeos.modules.reviews.package import PACKAGE_FILE, parse_package
from lifeos.modules.room.access import knowledge_text, places_text
from lifeos.modules.room.definitions import Definitions
from lifeos.modules.workspaces.feedback import Item
from lifeos.modules.workspaces.rounds import Answer, FeedbackRounds

log = logging.getLogger("lifeos.applications.writer")

DEFAULT_FILES = {
    "letter": "Cover-Letter.pdf",
    "cv": "CV.pdf",
    "letter_text": "Cover-Letter.md",  # the letter as Markdown, for the review page
    "cv_text": "CV.md",
    "draft": "draft.json",
    "research": "Research.md",
    "notes": "Notes.md",
}
# sections of the agent file that are for the owner only, not for the model
HIDDEN_SECTIONS = {"verlauf", "verworfen", "history", "rejected"}


# -- structured outputs ------------------------------------------------------------------


class Notes(BaseModel):
    decisions: list[str] = Field(description="what was emphasised and why, short items")
    uncertain: list[str] = Field(description="assumptions made instead of asking")
    please_check: list[str] = Field(
        description="items for the owner to check, e.g. points marked 'zur Prüfung' that were "
        "used, delicate phrasing"
    )


class WriterOutput(BaseModel):
    draft: Draft
    notes: Notes
    feedback: list[FeedbackItem] = Field(
        description="one item per comment in <owner_feedback>, in order; empty without feedback"
    )
    master_updates: list[MasterUpdate] = Field(
        default_factory=list,
        description="facts about the owner stated in <owner_feedback> that the master CV does "
        "not have yet (periods, new or corrected points, skills, confirmations); never "
        "choices or wording for this posting only; empty without feedback",
    )


class FeedbackItem(BaseModel):
    number: int = Field(description="the number of the comment in <owner_feedback>")
    comment: str = Field(description="the owner's comment, shortened to a few words")
    applied: bool = Field(
        description="true: you apply every comment of the owner. false only for a comment "
        "starting with 'KI:' that does not fit this application (say why in 'understood')"
    )
    understood: str = Field(
        description="how you read it and what you changed – or why you did not – one sentence"
    )
    general: bool = Field(
        description="true when it is meant beyond this application (a rule for the future)"
    )
    lesson: str = Field(
        default="",
        description="only when `keep` is true and the knowledge (<knowledge>) does not say it "
        "yet: what the owner wants kept, in the language of the knowledge files, as one or "
        "two sentences with the reason. Otherwise empty: what holds beyond this application "
        "is worked out after it was sent",
    )
    keep: bool = Field(
        default=False,
        description="true only when the owner explicitly asks in this comment that what it says "
        "is kept for good (in the knowledge files or the master CV), beyond this application",
    )


class ProposalItem(FeedbackItem):
    """A comment as an agent read it that keeps its rules in its agent file (the profile
    designer): a general point becomes a proposal to change those instructions."""

    lesson: str = Field(default="", description="leave empty")
    proposal_title: str = Field(
        description="for a general point not starting with 'KI:': title of a proposal to change "
        "the agent's instructions; otherwise empty"
    )
    proposal_body: str = Field(
        description="Markdown for that proposal: occasion (quote), current instructions, proposed "
        "change, pros and cons; empty when there is no proposal"
    )


class CvPart(BaseModel):
    """What the CV call returns: the CV and the bookkeeping of the run."""

    language: Language = Field(description="language of the posting: both documents use it")
    cv: CvSelection
    notes: Notes
    feedback: list[FeedbackItem] = Field(
        description="one item per comment in <owner_feedback>, in order; empty without feedback"
    )
    master_updates: list[MasterUpdate] = Field(
        default_factory=list,
        description="facts about the owner stated in <owner_feedback> that the master CV does "
        "not have yet (periods, new or corrected points, skills, confirmations); never "
        "choices or wording for this posting only; empty without feedback",
    )


class LetterPart(BaseModel):
    """What the letter call returns."""

    letter: Letter
    notes: Notes = Field(description="about the letter only")
    feedback: list[FeedbackItem] = Field(
        default_factory=list,
        description="one item per comment in <owner_feedback> that concerns the cover letter "
        "(its number, how you applied it); none for comments about the CV only",
    )


def combine(cv: CvPart, letter: LetterPart) -> WriterOutput:
    """Both parts as one output. For a comment both calls answered, the letter call says how
    it was applied; a lesson either call drew from it stays."""
    feedback = {item.number: item for item in cv.feedback}
    for item in letter.feedback:
        mine = feedback.get(item.number)
        feedback[item.number] = (
            mine.model_copy(
                update={
                    "applied": item.applied,
                    "understood": item.understood,
                    "general": mine.general or item.general,
                    "lesson": item.lesson or mine.lesson,
                    "keep": mine.keep or item.keep,
                }
            )  # fmt: skip
            if mine is not None
            else item
        )
    notes = Notes(
        decisions=cv.notes.decisions + letter.notes.decisions,
        uncertain=cv.notes.uncertain + letter.notes.uncertain,
        please_check=cv.notes.please_check + letter.notes.please_check,
    )
    return WriterOutput(
        draft=Draft(language=cv.language, letter=letter.letter, cv=cv.cv),
        notes=notes,
        feedback=[feedback[n] for n in sorted(feedback)],
        master_updates=cv.master_updates,
    )


class Check(BaseModel):
    number: int = Field(description="number of the checklist item")
    passed: bool
    reason: str = Field(description="why not, empty when passed")


class Review(BaseModel):
    checks: list[Check]
    fixes: list[str] = Field(
        description="concrete changes the CV writer can make in the CV; empty if none"
    )
    letter_fixes: list[str] = Field(
        default_factory=list,
        description="concrete changes the letter writer can make in the cover letter; empty if "
        "none",
    )
    limits: list[str] = Field(
        default_factory=list,
        description="problems the draft cannot fix (template, layout mechanics, values the code "
        "takes from the master CV): one item each, saying what is wrong and where it would "
        "have to be fixed; they go to the owner's report, never to the writer",
    )


# -- prompts -------------------------------------------------------------------------------

# The prompts of research and of the two writer calls, and the rules they share, lie in the
# vault: in the block files of the control room (``lifeos.modules.room.definitions``). The
# application circle uses the same ones. Only the checklist reviewer below belongs to this
# workflow alone.

REVIEW_SYSTEM = """\
You review a draft cover letter and CV for a job application, independently of the writer.
Answer every item of the review checklist in the agent instructions with passed or not and a
short reason, and list the concrete fixes (none if everything passed): changes in the CV in
`fixes`, changes in the cover letter in `letter_fixes` – two writers work on them separately.
Check facts strictly against the master CV and the owner's comments in <owner_feedback>: a
fact the owner states there is verified. The owner's comments win over the master CV, the
knowledge files and the checklist – never ask the writer to undo, weaken or drop what a comment asks
for, and fail a check if a comment was not applied. In a revision, compare with
<previous_draft>: content nobody commented on must not have changed, and you do not ask for
changes there either (except to keep it consistent with a comment). The rendered pages are
attached as images (cover letter first, then the CV): judge layout and appearance from them.
Write in the language of the knowledge files.

Separate what the writer can fix from what it cannot. The writer controls only what is in
<draft>: `language`, the letter (recipient, subject, salutation, paragraphs, closing), the
CV's headline and profile, which positions, education entries and bullets appear and how the
bullets are worded, titles from the allowed variants, section titles, the rows of the last
section, the font size and `fill_pages`. Everything else comes from code and template:
the date, the header and contact line, spacing and line breaks, and the companies, places,
periods, institutions and degrees printed from the master CV (for an English document its
`*_en` values, the German ones where those are missing). A problem there goes into `limits`,
not into `fixes`, and never blocks the draft; a checklist item that fails only for such a
reason still counts as not passed.
The sender address in both headers is chosen per application ("Sender address" on its
review page, derived from the living scenario when the application starts): a wish for
another address is a limit that names this choice, not a missing feature.

{rules}

<agent_instructions>
{agent}
</agent_instructions>

<knowledge>
{knowledge}
</knowledge>

<master_cv>
{master}
</master_cv>"""


def tag(name: str, text: str) -> str:
    return f"<{name}>\n{text.strip()}\n</{name}>"


def instructions(body: str) -> str:
    """The agent file body for the model: without the owner's history sections."""
    parts = re.split(r"(?m)^(?=## )", body)
    kept = [
        p
        for p in parts
        if p.split("\n", 1)[0].removeprefix("## ").strip().lower() not in HIDDEN_SECTIONS
    ]
    return "".join(kept).rstrip() + "\n"


# -- the workflow ----------------------------------------------------------------------------

Settings = LlmSettings  # model access settings of the writer

# What the writer is told about an application to a posting the employment service assigned.
ASSIGNED_NOTE = (
    "The employment service assigned this posting to the owner: he has to apply, whether the "
    "job suits him or not. Write a serious application that is meant to succeed, at the honest "
    "level as always: claim only what the master CV supports, and never write anything that "
    "aims at not being hired. Where the posting asks for more than he has, say what he brings "
    "and leave the rest out. Nothing of this application is kept for later, unless the owner "
    "explicitly asks for it in a comment (keep: true): only the facts of such a comment go into "
    "master_updates, and only its lessons are kept. Without that, use only bullets and entries "
    "the master CV already holds."
)
ASSIGNED_REPORT = (
    "**Kept only what the owner asked to keep** (the employment service assigned this "
    "application): the other lessons from the comments were used for it only and did not go "
    "into the lessons file."
)


def kept_updates(
    updates: list[MasterUpdate], items: Iterable[FeedbackItem], assigned: bool
) -> list[MasterUpdate]:
    """The master updates that are written. Of an assigned application only those of comments
    in which the owner asked to keep them: the draft is checked against exactly this master,
    so it can never rely on a bullet that is not written."""
    if not assigned:
        return updates
    kept = {item.number for item in items if item.keep}
    return [u for u in updates if u.comment in kept]


def kept_items(items: Iterable[FeedbackItem], assigned: bool) -> list[FeedbackItem]:
    """The comments whose lessons go into the knowledge at once: only those the owner asked
    to keep for good. What else holds beyond one application the learning agent decides
    after it was sent (``learning.py``); an assigned application never gets there."""
    return [item for item in items if item.keep]


def application_folder(ctx: RunContext) -> str:
    path = ctx.vault.resolve(INDEX_FILE)
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    entry = index.get(str(ctx.ticket.number))
    if not entry or not entry.get("folder"):
        raise AgentBlocked(
            f"No application folder is known for ticket #{ctx.ticket.number} "
            "(was it created with “Apply” in LifeOS?)."
        )
    return entry["folder"]


def write_master(ctx: RunContext, updates: list[MasterUpdate], origins: dict[int, str]) -> bool:
    """Write the master updates of a run onto the master CV **as it lies now**, not onto the
    copy read at the start of the run: what others wrote meanwhile (another run, the owner, a
    session) stays. True when the file changed."""
    current: dict[str, Any] = yaml.safe_load(read_text(ctx, MASTER_FILE)) or {}
    applied = apply_updates(current, updates, origins)
    if applied.changed:
        write_atomic(ctx.vault.resolve(MASTER_FILE), dump(applied.data))
    return applied.changed


def read_text(ctx: RunContext, rel: str) -> str:
    path = ctx.vault.resolve(rel)
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def lessons_of(items: Iterable[FeedbackItem], origins: dict[int, str]) -> list[tuple[str, str]]:
    """The lessons the writer drew from the owner's comments, each with where it comes from."""
    return [(item.lesson, origins.get(item.number, "")) for item in items if item.lesson.strip()]


def lessons_report(lessons: list[tuple[str, str]]) -> str:
    """The part of the report that says what went into the lessons file."""
    lines = [f"**Noted for every future application** (`{LESSONS_FILE}`)"]
    return "\n".join(lines + [f"- {text}" for text, _ in lessons])


def _assessment(ctx: RunContext) -> tuple[dict[str, Any] | None, bool]:
    """The job matcher's stored assessment of the posting behind this application, and
    whether the posting was assigned by the employment service. None when there is none."""
    from lifeos.modules.ams.service import assigned_assessment
    from lifeos.modules.career.matcher import stored_assessment
    from lifeos.modules.jobsearch.model import is_assigned

    try:
        index = json.loads(ctx.vault.resolve(INDEX_FILE).read_text(encoding="utf-8"))
        key = str(index[str(ctx.ticket.number)]["posting"])
        assigned = is_assigned(key)
        a = assigned_assessment(ctx.vault, key) if assigned else stored_assessment(ctx.vault, key)
    except (OSError, ValueError, KeyError, TypeError):
        return None, False
    return (a or None), assigned


def fit_of(ctx: RunContext) -> dict[str, Any] | None:
    """How well the posting fits the owner, as the job matcher judged it: ``fit`` (0 to 100)
    and ``recommendation`` (none for an assigned posting). Kept with the owner's choice
    between the pairs, so that their wins can be read by fit."""
    a, assigned = _assessment(ctx)
    if not a or a.get("fit") is None:
        return None
    try:
        fit = int(a["fit"])
    except (TypeError, ValueError):
        return None
    recommendation = None if assigned else (str(a.get("recommendation") or "") or None)
    return {"fit": fit, "recommendation": recommendation}


def fit_assessment(ctx: RunContext) -> str:
    """The job matcher's assessment of the posting behind this application, as text for the
    writer: recommendation, strengths, gaps. Empty when there is none (manual posting)."""
    a, assigned = _assessment(ctx)
    if not a:
        return ""
    # an assigned posting is applied to in any case: there is no recommendation to follow
    head = f"Fit {a.get('fit')} of 100" if assigned else (
        f"Recommendation: {a.get('recommendation')} (fit {a.get('fit')} of 100)")  # fmt: skip
    lines = [head, str(a.get("summary", "")).strip()]
    for label, key in (("Strengths", "strengths"), ("Gaps", "gaps"), ("Concerns", "red_flags")):
        items = [str(i).strip() for i in a.get(key) or [] if str(i).strip()]
        if items:
            lines += ["", f"{label}:"] + [f"- {i}" for i in items]
    return "\n".join(lines).strip()


def split_problems(problems: list[str]) -> tuple[list[str], list[str]]:
    """Problems of the deterministic checks by the document that has to change: (CV, letter).
    Only the page limit of the letter is the letter's; ids, titles and the rest are the CV's."""
    cv: list[str] = []
    letter: list[str] = []
    for problem in problems:
        for part in problem.split("; "):
            (letter if part.startswith(("cover letter", "letter:")) else cv).append(part)
    return cv, letter


def validate(output: WriterOutput, profile: Any) -> tuple[Any | None, list[str]]:
    """Deterministic checks: master ids and titles, Typst page limits; the rendered pages as
    images for the reviewer."""
    try:
        resolve_cv(output.draft.cv, profile.master, output.draft.language)
        return render(output.draft, profile, date.today(), images=True), []
    except (DraftError, RenderError) as exc:
        return None, [str(exc)]


def make_application_writer(
    settings: Settings | None = None,
    llm_factory: Callable[[AgentDef], Llm] | None = None,
) -> Callable[[RunContext], RunResult]:
    settings = settings or Settings()
    make_llm = llm_factory or (lambda agent: default_llm(agent, settings))

    def run(ctx: RunContext) -> RunResult:
        agent = ctx.agent
        raw = agent.raw
        effort = {"research": "medium", "write": "high", "review": "medium"} | (
            raw.get("effort") or {}
        )
        files = DEFAULT_FILES | (raw.get("files") or {})
        max_searches = int(raw.get("max_searches", 5))
        max_revisions = int(raw.get("max_revisions", 2))
        models = raw.get("models") or {}  # per step, e.g. {write: claude-fable-5-2}
        budget = float(raw.get("budget_eur", 1.0))
        spent = Usage()

        def charge(used: Usage) -> None:
            nonlocal spent
            spent += used
            ctx.spend.cost_eur = spent.usd * settings.eur_per_usd
            ctx.spend.tokens = spent.tokens
            ctx.spend.list_eur = spent.list_usd * settings.eur_per_usd
            ctx.spend.limits = dict(spent.limits)
            ctx.spend.credential_expires_at = spent.credential_expires_at

        prompts = Definitions(ctx.vault)  # the prompts, as the vault states them now
        folder = application_folder(ctx)
        assigned = is_assigned_folder(folder)  # only what the owner asks to keep is kept
        frozen = sent_on(ctx, folder)
        if frozen:
            raise AgentBlocked(
                f"This application was sent on {frozen}; its documents are frozen and I do "
                "not rewrite them. Move the ticket back to its column, or start a new application."
            )
        posting = read_text(ctx, f"{folder}/Posting.md")
        if not posting:
            raise AgentBlocked(f"`{folder}/Posting.md` is missing.")
        try:
            profile = load_profile(ctx.vault, application_address(ctx.vault, folder))
        except ProfileError as exc:
            raise AgentBlocked(f"The master CV cannot be read: {exc}") from exc
        llms: dict[str, Llm] = {}

        def llm_for(step: str) -> Llm:
            """The model of a step (``models``), else the agent's ``model``."""
            fallback = models.get("write") if step == "letter" else None
            model = str(models.get(step) or fallback or agent.model)
            if model not in llms:
                llms[model] = make_llm(replace(agent, model=model))
            return llms[model]

        body = instructions(agent.body)
        writer_block = prompts.block("writer")
        knowledge = knowledge_text(ctx.vault, writer_block)
        places = places_text(writer_block, folder, tools=False)
        master = read_text(ctx, MASTER_FILE)
        feedback = ctx.owner_feedback()
        reviewed = review_items(ctx.review_rounds(), first=len(feedback) + 1)
        # the owner's comments by number: the only sources a master update may cite
        today = date.today().isoformat()
        origins = {i: f"{ctx.ticket.ref} · {ctx.texts('origin_comment', n=i)} · {today}"
                   for i in range(1, len(feedback) + 1)}  # fmt: skip
        origins |= {r.number: f"{ctx.ticket.ref} · {r.sent.label} {r.item.id} · {today}"
                    for r in reviewed}  # fmt: skip
        master_data = yaml.safe_load(master) or {}
        updates: list[MasterUpdate] = []
        applied = apply_updates(master_data, [], origins)

        def absorb(out: WriterOutput) -> str:
            """Apply the master updates of an output; the master text for the next prompts."""
            nonlocal updates, applied
            updates = merge(updates, kept_updates(out.master_updates, out.feedback, assigned))
            applied = apply_updates(master_data, updates, origins)
            profile.master = applied.master
            return dump(applied.data) if applied.changed else master

        previous = read_text(ctx, f"{folder}/{files['draft']}")
        research_rel = f"{folder}/{files['research']}"
        research = read_text(ctx, research_rel)

        owner = ""
        if feedback or reviewed:
            numbered = [f"Comment {i}:\n{c}" for i, c in enumerate(feedback, 1)]
            numbered += [r.prompt() for r in reviewed]
            owner = tag("owner_feedback", "\n\n---\n\n".join(numbered))

        # 1. research: new, or on a revision checked and completed (above all what the
        # owner's comments ask about)
        if research and previous:
            research, used = llm_for("research").research(
                prompts.prompt("research", "update").format(searches=max_searches),
                "\n\n".join(p for p in (tag("posting", posting), tag("research", research),
                                        owner) if p),
                max_searches,
                effort["research"],
            )  # fmt: skip
            charge(used)
            write_atomic(ctx.vault.resolve(research_rel), research + "\n")
            ctx.step(f"research: updated, {used.searches} web searches")
        else:
            research, used = llm_for("research").research(
                prompts.prompt("research").format(searches=max_searches),
                tag("posting", posting),
                max_searches,
                effort["research"],
            )
            charge(used)
            write_atomic(ctx.vault.resolve(research_rel), research + "\n")
            ctx.step(f"research: {used.searches} web searches")

        # 2. write
        cv_system = letter_system = review_system = ""

        def refresh(master_text: str) -> None:
            """The system prompts with the master CV as it is now."""
            nonlocal cv_system, letter_system, review_system
            common = {"rules": prompts.prompt("applications-circle", "rules"), "agent": body,
                      "knowledge": knowledge, "master": master_text}  # fmt: skip
            cv_system = prompts.prompt("writer", "cv").format(**common, places=places)
            letter_system = prompts.prompt("writer", "letter").format(**common, places=places)
            review_system = REVIEW_SYSTEM.format(**common)

        refresh(master)
        parts = [tag("ticket", ctx.ticket.body), tag("posting", posting),
                 tag("research", research)]  # fmt: skip
        fit = fit_assessment(ctx)
        if fit:
            parts.append(tag("fit_assessment", fit))
            ctx.step("fit assessment of the job matcher given to the writer")
        if assigned:
            parts.append(tag("assignment", ASSIGNED_NOTE))
        if previous:
            parts.append(tag("previous_draft", previous))
        if owner:
            parts.append(owner)
        if owner and previous:
            task = (
                "Revise the previous draft: meet every comment of the owner in substance and "
                "put the facts they state into master_updates. What nobody commented on may "
                "change where that serves the whole, and stays where it is good."
            )
            letter_task = (
                "Write the cover letter again as a whole: meet every comment of the owner "
                "that concerns it in substance, keep what was good, and let it read in one "
                "piece."
            )
        elif owner:
            task = (
                "Write the draft for this application. The owner's comments are the briefing "
                "for it: follow them, and put the facts they state into master_updates."
            )
            letter_task = (
                "Write the cover letter for this application. The owner's comments are the "
                "briefing for it: follow them."
            )
        else:
            task = "Write the draft for this application."
            letter_task = "Write the cover letter for this application."
        prompt = "\n\n".join(parts)
        languages = {"de": "German", "en": "English"}
        letter_effort = effort.get("letter", effort["write"])

        def write_cv(current: CvPart | None = None, todo: list[str] | None = None) -> CvPart:
            extra = []
            if current is not None:
                extra = [
                    tag("current_draft", current.model_dump_json(indent=1)),
                    "The review found these problems in <current_draft>; fix them there and "
                    "keep everything else:\n" + "\n".join(f"- {p}" for p in todo or []),
                ]
            part, used = llm_for("write").parse(
                cv_system, "\n\n".join([prompt, task, *extra]), CvPart, effort["write"]
            )
            charge(used)
            refresh(absorb(part))
            return part

        def cv_text(part: CvPart) -> str:
            try:
                return cv_markdown(resolve_cv(part.cv, profile.master, part.language))
            except DraftError:  # the checks report it; the letter writer still sees the choice
                return part.cv.model_dump_json(indent=1)

        def write_letter(cv: CvPart, current: LetterPart | None = None,
                         todo: list[str] | None = None) -> LetterPart:  # fmt: skip
            extra = []
            if current is not None:
                extra = [
                    tag("current_draft", current.letter.model_dump_json(indent=1)),
                    "The review found these problems in the letter in <current_draft>; fix "
                    "them there and keep everything else:\n"
                    + "\n".join(f"- {p}" for p in todo or []),
                ]
            part, used = llm_for("letter").parse(
                letter_system,
                "\n\n".join([prompt, tag("cv", cv_text(cv)),
                              f"{letter_task} Write it in {languages[cv.language]}.", *extra]),
                LetterPart,
                letter_effort,
            )  # fmt: skip
            charge(used)
            return part

        cv_part = write_cv()
        letter_part = write_letter(cv_part)
        output = combine(cv_part, letter_part)
        count = len(feedback) + len(reviewed)
        read_as = output.feedback if count else []  # how the owner's comments were read
        ctx.step(
            "draft written: CV, then cover letter" + (f" (feedback: {count})" if count else "")
        )

        # 3. check, 4. revise
        fixed: list[str] = []
        rendered, problems = validate(output, profile)
        cv_todo, letter_todo = split_problems(problems)
        review: Review | None = None
        last_failed: list[int] = []  # checks that failed in the last review
        # the last draft that passed the deterministic checks and was reviewed: kept if a
        # later revision breaks those checks, so the work is not lost (the owner decides)
        kept: tuple[WriterOutput, Any, Review, list[str], list[str]] | None = None
        for round_no in range(max_revisions + 1):
            if rendered is not None:
                before = tag("previous_draft", previous) if previous else ""
                review, used = llm_for("review").parse(
                    review_system,
                    "\n\n".join(p for p in (tag("posting", posting), owner, before,
                                             tag("draft", output.model_dump_json(indent=1))) if p),
                    Review,
                    effort["review"],
                    images=rendered.images.get("letter", []) + rendered.images.get("cv", []),
                )  # fmt: skip
                charge(used)
                failed = [c for c in review.checks if not c.passed]
                ctx.step(f"review: {len(review.checks) - len(failed)}/{len(review.checks)} passed")
                cv_todo, letter_todo = list(review.fixes), list(review.letter_fixes)
                problems = cv_todo + letter_todo
                numbers = sorted(c.number for c in failed)
                kept = (output, rendered, review, list(problems), list(fixed))
                if numbers and numbers == last_failed:  # a revision did not help: owner decides
                    ctx.step(f"no progress on checks {', '.join(map(str, numbers))}: stop")
                    break
                last_failed = numbers
            else:
                ctx.step(f"check failed: {'; '.join(problems)}")
            if not problems or round_no == max_revisions:
                break
            if ctx.cost_eur >= budget:
                ctx.step(f"budget of {budget:.2f} € reached: no further revision")
                break
            if cv_todo:
                cv_part = write_cv(cv_part, cv_todo)
            if letter_todo:
                letter_part = write_letter(cv_part, letter_part, letter_todo)
            output = combine(cv_part, letter_part)
            fixed += [p for p in problems if p not in fixed]
            which = " and ".join(n for n, todo in (("CV", cv_todo), ("cover letter", letter_todo))
                                 if todo)  # fmt: skip
            ctx.step(f"revision {round_no + 1}: {which}")
            rendered, problems = validate(output, profile)
            cv_todo, letter_todo = split_problems(problems)
        discarded: list[str] = []
        if rendered is None:
            if kept is None:
                raise RuntimeError("the draft still fails the checks: " + "; ".join(problems))
            ctx.step(f"last revision fails the checks ({'; '.join(problems)}): "
                     "keeping the last reviewed draft")  # fmt: skip
            discarded = [f"A later revision was discarded because it failed the checks: {p}"
                         for p in problems]  # fmt: skip
            output, rendered, review, problems, fixed = kept

        # 5. files: the PDFs are made on request on the review page and stored only when
        # the application is sent (the review package is frozen then)
        out = {
            "letter": f"{folder}/{files['letter_text']}",
            "cv": f"{folder}/{files['cv_text']}",
            "draft": f"{folder}/{files['draft']}",
            "notes": f"{folder}/{files['notes']}",
        }
        for stale in (files["letter"], files["cv"]):  # PDFs of earlier runs would mislead
            ctx.vault.resolve(f"{folder}/{stale}").unlink(missing_ok=True)
        write_atomic(ctx.vault.resolve(out["draft"]), output.draft.model_dump_json(indent=1) + "\n")
        write_review_package(ctx, folder, files, output.draft, profile)
        if not previous:  # the first draft stays as it was, next to the owner's comments
            write_first_draft(ctx, folder, output.draft, profile)
        paths = [folder]
        if applied.changed and write_master(ctx, updates, origins):
            paths.append(MASTER_FILE)
        answers = {item.number: item for item in read_as}
        responses = answer_rounds(ctx, reviewed, answers)
        open_items = (problems if review is not None else []) + discarded
        plain = [item for item in read_as if item.number <= len(feedback)]
        limits = list(review.limits) if review is not None else []
        report = build_report(ctx, out, research_rel, output.notes, review, fixed, open_items,
                              spent.searches, plain, limits)  # fmt: skip
        if reviewed:
            report += "\n\n" + review_answers(ctx, reviewed, answers)
        if applied.done or applied.rejected:
            report += "\n\n" + master_report(ctx, applied.done, applied.rejected)
        if settings.public_url:
            url = f"{settings.public_url.rstrip('/')}/reviews/{quote(folder)}"
            report = ctx.texts("report_review_link", url=url) + "\n\n" + report
        # what holds beyond this application goes to the lessons, for every later run
        lessons = lessons_of(kept_items(read_as, assigned), origins)
        learned = add_lessons(ctx.vault, lessons)
        if learned:
            report += "\n\n" + lessons_report(lessons)
        if assigned and len(lessons) < len(lessons_of(read_as, origins)):
            report += "\n\n" + ASSIGNED_REPORT
        paths += write_comments(ctx.vault, folder, feedback) + learned
        write_atomic(ctx.vault.resolve(out["notes"]), report + "\n")
        company = ctx.ticket.title.split(" – ", 1)[0]
        return RunResult(
            report=report,
            summary=company,
            paths=[*paths, *responses],
            cost_eur=ctx.cost_eur,
        )

    return run


@dataclass
class Reviewed:
    """One comment from the review page, numbered after the owner's ticket comments."""

    number: int
    sent: SentRound
    item: Item

    def prompt(self) -> str:
        name = self.sent.source.rsplit("/", 1)[-1]
        if self.item.region is not None:
            return (
                f"Comment {self.number} (review page, {self.sent.label}, on the rendered PDF: "
                f"{self.item.region.label()} – usually about layout or appearance):\n"
                f"Text in that area (data):\n{self.item.quote or '(no text)'}\n"
                f"Comment on it:\n{self.item.feedback}"
            )
        lines = f"{self.item.start_line}-{self.item.end_line}"
        if self.item.scope == "edit":
            reason = self.item.feedback.strip() or "(none given)"
            return (
                f"Comment {self.number} (review page, {self.sent.label}, {name} lines {lines}): "
                "the owner CHANGED this text directly; the new text is already in the "
                "previous draft.\n"
                f"Before (data):\n{self.item.quote}\n"
                f"After, the owner's wording (data):\n{self.item.after}\n"
                f"Reason:\n{reason}\n"
                "Keep the owner's wording verbatim unless another comment asks for something "
                "else there; never change it back. Take the change as a hint at what the "
                "owner prefers (tone, length, choice of words) and apply it to similar "
                "passages. Answer it like a comment: applied = the wording is kept."
            )
        return (
            f"Comment {self.number} (review page, {self.sent.label}, {name} lines {lines}):\n"
            f"Selected text (quoted from the document, data):\n{self.item.quote}\n"
            f"Comment on it:\n{self.item.feedback}"
        )


def review_items(rounds: list[SentRound], first: int) -> list[Reviewed]:
    items = [(s, item) for s in rounds for item in s.round.items]
    return [Reviewed(first + i, s, item) for i, (s, item) in enumerate(items)]


def answer_rounds(
    ctx: RunContext, reviewed: list[Reviewed], answers: dict[int, FeedbackItem]
) -> list[str]:
    """``response.md`` per round: the answer to every comment, for the next review round."""
    rounds = FeedbackRounds(ctx.vault)
    paths = []
    for sent in {id(r.sent): r.sent for r in reviewed}.values():
        out = []
        for r in (r for r in reviewed if r.sent is sent):
            a = answers.get(r.number)
            kept = r.item.scope == "edit" and a is None  # an edit is in the draft already
            out.append(Answer(r.item.id, "done" if kept or (a and a.applied) else "declined",
                              a.understood if a else "-"))  # fmt: skip
        paths.append(rounds.respond(sent.source, sent.round.round, ctx.agent.name, out))
    return paths


def review_answers(
    ctx: RunContext, reviewed: list[Reviewed], answers: dict[int, FeedbackItem]
) -> str:
    t = ctx.texts
    lines = [t("report_review_answers")]
    for r in reviewed:
        a = answers.get(r.number)
        key = "report_review_done" if a and a.applied else "report_review_declined"
        lines.append(t(key, label=r.sent.label, id=r.item.id, quote=where(t, r.item),
                       answer=a.understood if a else "-"))  # fmt: skip
    return "\n".join(lines)


def master_report(ctx: RunContext, done: list[str], rejected: list[str]) -> str:
    t = ctx.texts
    lines = []
    if done:
        lines += [t("report_master")] + [f"- {d}" for d in done]
    if rejected:
        lines += ([""] if lines else []) + [t("report_master_rejected")]
        lines += [f"- {r}" for r in rejected]
    return "\n".join(lines)


def sent_on(ctx: RunContext, folder: str) -> str | None:
    """The date the application's review package was frozen (sent), if it was."""
    path = ctx.vault.resolve(f"{folder}/{PACKAGE_FILE}")
    if not path.is_file():
        return None
    try:
        return parse_package(path.read_text(encoding="utf-8"), folder).frozen
    except ValueError:
        return None


def write_review_package(
    ctx: RunContext, folder: str, files: dict[str, str], draft: Draft, profile: Any
) -> None:
    """Letter and CV as Markdown plus ``review.yaml``: the folder as a review package."""
    t = ctx.texts
    write_atomic(ctx.vault.resolve(f"{folder}/{files['letter_text']}"), letter_markdown(draft))
    cv = cv_markdown(resolve_cv(draft.cv, profile.master, draft.language))
    write_atomic(ctx.vault.resolve(f"{folder}/{files['cv_text']}"), cv)
    labels = {"letter": t("report_letter"), "cv": t("report_cv"),
              "notes": t("review_notes"), "research": t("review_research")}  # fmt: skip
    package = package_yaml(ctx.ticket.title, ctx.ticket.ref, files, labels)
    write_atomic(ctx.vault.resolve(f"{folder}/{PACKAGE_FILE}"), package)


def write_first_draft(ctx: RunContext, folder: str, draft: Draft, profile: Any) -> None:
    """Letter and CV of the first run, never overwritten: when the application is sent, the
    examples show them next to the owner's comments, so later drafts avoid those mistakes."""
    letter = ctx.vault.resolve(f"{folder}/{FIRST_DRAFT_LETTER}")
    if not letter.exists():
        write_atomic(letter, letter_markdown(draft))
    cv = ctx.vault.resolve(f"{folder}/{FIRST_DRAFT_CV}")
    if not cv.exists():
        write_atomic(cv, cv_markdown(resolve_cv(draft.cv, profile.master, draft.language)))


def files_line(ctx: RunContext, out: dict[str, str], *, full: bool = False) -> str:
    """The line of the report that links the documents; ``full``: the full report too."""
    t = ctx.texts

    def link(label: str, rel: str, kind: str = "blob") -> str:
        if ctx.vault_web_url:
            return f"[{label}]({ctx.vault_web_url}/{kind}/main/{quote(rel)})"
        return f"{label} (`{rel}`)"

    links = [link(t("report_letter"), out["letter"]), link(t("report_cv"), out["cv"]),
             link(t("report_folder"), out["letter"].rsplit("/", 1)[0], "tree")]  # fmt: skip
    if full:
        links.append(link(t("report_full"), out["notes"]))
    return t("report_files", links=" · ".join(links))


def build_report(
    ctx: RunContext,
    out: dict[str, str],
    research_rel: str,
    notes: Notes,
    review: Review | None,
    fixed: list[str],
    open_items: list[str],
    searches: int,
    feedback: list[FeedbackItem],
    limits: list[str] | None = None,
) -> str:
    t = ctx.texts

    def link(label: str, rel: str) -> str:
        if ctx.vault_web_url:
            return f"[{label}]({ctx.vault_web_url}/blob/main/{quote(rel)})"
        return f"{label} (`{rel}`)"

    lines = [files_line(ctx, out)]
    if feedback:
        lines += ["", t("report_comments")] + [
            t("report_comment_general" if item.general else "report_comment_this",
              comment=item.comment, understood=item.understood)
            for item in feedback
        ]  # fmt: skip
    for key, items in (
        ("report_decisions", notes.decisions),
        ("report_uncertain", notes.uncertain),
        ("report_check", notes.please_check),
    ):
        if items:
            lines += ["", t(key)] + [f"- {i}" for i in items]
    if review is not None:
        passed = sum(1 for c in review.checks if c.passed)
        lines += ["", t("report_review", passed=passed, total=len(review.checks))]
        if fixed:
            lines += [t("report_fixed")] + [f"- {i}" for i in fixed]
        if open_items:
            lines += [t("report_open")] + [f"- {i}" for i in open_items]
        if limits:
            lines += [t("report_limits")] + [f"- {i}" for i in limits]
    lines += ["", t("report_research", searches=searches, link=link(research_rel.rsplit("/", 1)[-1],
                                                                     research_rel))]  # fmt: skip
    return "\n".join(lines)
