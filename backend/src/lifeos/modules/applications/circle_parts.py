"""What the application circle is made of: its outputs, its fixed checks and its prompts.

The circle itself (who runs when, the manager's decisions, resuming) is in ``circle.py``.
Everything here is plain data and pure functions, so the checks can be tested without a
model.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from lifeos.modules.applications.model import CvSelection, Letter, MasterCv
from lifeos.modules.applications.writer import FeedbackItem, LetterPart, Notes

Agent = Literal["research", "strategy", "cv", "letter"]
WORDS = (350, 400)  # the body of the cover letter, in words
ROUNDS = 3  # the manager judges at most this often
BUDGET_EUR = 5.0  # per run, at list price
REQUIREMENTS = (3, 5)
IN_LETTER = (2, 3)
GOOD = 4  # a score from here on is good enough to send

# -- outputs -------------------------------------------------------------------------------


class Requirement(BaseModel):
    rank: int = Field(description="1 = the most important one")
    text: str = Field(description="the requirement in a few words, in the posting's language")
    why: str = Field(description="one sentence: why it decides for this role and company")
    evidence: list[str] = Field(
        description="ids from the master CV that prove it best: bullet ids, or a position or "
        "education id when the entry as a whole is the evidence; empty only for a gap"
    )
    gap: bool = Field(
        default=False, description="true when the master CV cannot prove this requirement"
    )
    handling: str = Field(
        default="",
        description="for a gap: how the application deals with it honestly (address it openly, "
        "bridge it with related experience, or leave it out); empty otherwise",
    )
    in_letter: bool = Field(
        description="true for the two or three requirements the cover letter argues"
    )


class Strategy(BaseModel):
    """What the strategy agent returns: the plan both writers follow."""

    core_message: str = Field(
        description="one or two sentences: why this person for this role; the thread of both "
        "documents"
    )
    requirements: list[Requirement] = Field(
        description="the three to five requirements of the posting that decide who is invited"
    )
    tone: str = Field(default="", description="one line on tone and register for this company")
    notes: Notes
    feedback: list[FeedbackItem] = Field(
        default_factory=list[FeedbackItem],
        description="one item per comment in <owner_feedback> that is yours; leave "
        "`proposal_title` and `proposal_body` empty",
    )


class Coverage(BaseModel):
    requirement: int = Field(description="rank of the requirement in the strategy")
    paragraph: int = Field(description="the paragraph that argues it, 1 = the first one")
    evidence: list[str] = Field(description="the evidence ids of the strategy used there")


class CircleLetter(LetterPart):
    """The letter call of the circle: the letter and how it follows the strategy."""

    coverage: list[Coverage] = Field(
        description="one item per requirement of the strategy marked `in_letter`"
    )


class Assignment(BaseModel):
    number: int = Field(description="the number of the comment in <owner_feedback>")
    agent: Agent
    why: str = Field(description="a few words: why this agent")


class Brief(BaseModel):
    """The manager's routing of the owner's comments: exactly one agent each."""

    assignments: list[Assignment]


class Assessment(BaseModel):
    agent: Agent
    score: int = Field(ge=1, le=5, description="5 nothing to improve, 4 good enough to send, "
                       "3 or lower must be reworked")  # fmt: skip
    passed: bool
    findings: list[str] = Field(description="what is wrong, concrete, with the place")
    fixes: list[str] = Field(
        description="what exactly this agent should change; given to it word for word"
    )


class Verdict(BaseModel):
    """The manager's judgement of one round."""

    assessments: list[Assessment] = Field(description="one per agent, all four")
    interview: int = Field(
        ge=1, le=5,
        description="would this application get an interview for this role? 5 certainly, "
        "4 likely, 3 open, 2 unlikely, 1 no",
    )  # fmt: skip
    defensible: bool = Field(
        description="can the owner defend every claim of both documents in an interview?"
    )
    not_defensible: list[str] = Field(
        default_factory=list[str], description="the claims he could not defend, with the place"
    )
    summary: str = Field(description="two or three sentences for the owner: where it stands")
    restart_from: Literal["none", "research", "strategy", "cv", "letter"] = Field(
        description="'none' when it can go to the owner as it is; otherwise the first agent "
        "whose work has to change (its successors run again after it)"
    )
    keep: list[Agent] = Field(
        default_factory=list[Agent],
        description="later agents whose work stays valid although an earlier one changes",
    )
    keep_reason: str = Field(default="", description="why their work stays valid")
    limits: list[str] = Field(
        default_factory=list[str],
        description="problems no agent can fix (template, layout mechanics, master data): "
        "they go to the owner's report",
    )


# -- fixed checks -----------------------------------------------------------------------------


def count_words(letter: Letter) -> int:
    """Words of the letter's body: the paragraphs, without address, subject and greeting."""
    return sum(len(paragraph.split()) for paragraph in letter.paragraphs)


def check_words(letter: Letter, limits: tuple[int, int] = WORDS) -> list[str]:
    words = count_words(letter)
    if limits[0] <= words <= limits[1]:
        return []
    return [f"letter: {words} words in the body ({limits[0]} to {limits[1]} allowed)"]


def master_ids(master: MasterCv) -> dict[str, str]:
    """Every id of the master CV → the entry it belongs to (itself for an entry)."""
    ids: dict[str, str] = {}
    for entry in [*master.positions, *master.education]:
        ids[entry.id] = entry.id
        for bullet in entry.bullets:
            ids[bullet.id] = entry.id
    return ids


def check_strategy(strategy: Strategy, master: MasterCv) -> list[str]:
    """The strategy holds: enough requirements, real evidence, gaps named as gaps."""
    problems: list[str] = []
    count = len(strategy.requirements)
    if not REQUIREMENTS[0] <= count <= REQUIREMENTS[1]:
        problems.append(f"{count} requirements ({REQUIREMENTS[0]} to {REQUIREMENTS[1]} needed)")
    known = master_ids(master)
    for r in strategy.requirements:
        unknown = [e for e in r.evidence if e not in known]
        if unknown:
            problems.append(f"requirement {r.rank}: evidence not in the master CV: "
                            f"{', '.join(unknown)}")  # fmt: skip
        if not r.evidence and not r.gap:
            problems.append(f"requirement {r.rank} has no evidence and is not named as a gap")
        if r.gap and not r.handling.strip():
            problems.append(f"requirement {r.rank} is a gap without a way to deal with it")
    argued = [r for r in strategy.requirements if r.in_letter]
    if not IN_LETTER[0] <= len(argued) <= IN_LETTER[1]:
        problems.append(f"{len(argued)} requirements marked for the letter "
                        f"({IN_LETTER[0]} to {IN_LETTER[1]} needed)")  # fmt: skip
    if not strategy.core_message.strip():
        problems.append("no core message")
    return problems


def shown_ids(cv: CvSelection) -> set[str]:
    """Master ids the CV shows: its entries and the bullets its points are based on."""
    ids: set[str] = set()
    for entry in [*cv.positions, *cv.education]:
        ids.add(entry.id)
        ids.update(bullet.base for bullet in entry.bullets)
    return ids


def missing_evidence(strategy: Strategy, cv: CvSelection) -> list[str]:
    """Evidence ids of the strategy the CV does not show."""
    shown = shown_ids(cv)
    wanted = [e for r in strategy.requirements for e in r.evidence]
    return sorted({e for e in wanted if e not in shown})


def check_cv(strategy: Strategy, cv: CvSelection) -> list[str]:
    missing = missing_evidence(strategy, cv)
    return [f"evidence of the strategy is not in the CV: {', '.join(missing)}"] if missing else []


def check_coverage(strategy: Strategy, letter: CircleLetter) -> list[str]:
    """Every requirement marked for the letter is argued in a paragraph with its evidence."""
    problems: list[str] = []
    covered = {c.requirement: c for c in letter.coverage}
    paragraphs = len(letter.letter.paragraphs)
    for r in strategy.requirements:
        if not r.in_letter:
            continue
        c = covered.get(r.rank)
        if c is None:
            problems.append(f"letter: requirement {r.rank} ({r.text}) is not argued")
            continue
        if not 1 <= c.paragraph <= paragraphs:
            problems.append(f"letter: requirement {r.rank} names paragraph {c.paragraph}, "
                            f"the letter has {paragraphs}")  # fmt: skip
        foreign = [e for e in c.evidence if e not in r.evidence]
        if foreign:
            problems.append(f"letter: requirement {r.rank} uses evidence the strategy does not "
                            f"give for it: {', '.join(foreign)}")  # fmt: skip
        if not c.evidence and not r.gap:
            problems.append(f"letter: requirement {r.rank} is argued without evidence")
    return problems


def clockwise(start: str, keep: list[str] | None = None) -> list[str]:
    """The agents that run from ``start`` on, in the circle's order, without the kept ones."""
    order = ["research", "strategy", "cv", "letter"]
    return [a for a in order[order.index(start) :] if a == start or a not in (keep or [])]


def strategy_markdown(strategy: Strategy) -> str:
    """The strategy for the owner to read (and for the two writers)."""
    lines = ["# Strategy", "", strategy.core_message.strip(), ""]
    if strategy.tone.strip():
        lines += [f"Tone: {strategy.tone.strip()}", ""]
    for r in sorted(strategy.requirements, key=lambda r: r.rank):
        marks = [m for m, on in (("in the letter", r.in_letter), ("gap", r.gap)) if on]
        lines.append(f"## {r.rank}. {r.text}" + (f" ({', '.join(marks)})" if marks else ""))
        lines += ["", r.why.strip(), ""]
        if r.evidence:
            lines += ["Evidence: " + ", ".join(f"`{e}`" for e in r.evidence), ""]
        if r.gap and r.handling.strip():
            lines += [f"How the application deals with it: {r.handling.strip()}", ""]
    return "\n".join(lines).rstrip() + "\n"


# -- rubrics -----------------------------------------------------------------------------------

RUBRICS_DIR = "agents/application-writer/rubrics"

DEFAULT_RUBRICS: dict[str, str] = {
    "research": """\
# Rubric: research

- The notes are about this company, not about its industry in general: products or
  services, customers, technology, what it is working on now.
- At least two facts are concrete enough that the letter can refer to them, and each has a
  source.
- What the owner asked about in the comments is answered, or it says plainly that it could
  not be found.
- Nothing about the applicant. Nothing invented: what is unconfirmed is marked.
""",
    "strategy": """\
# Rubric: strategy

- The requirements are the ones that decide for this role: what the work is about, not
  every line of the wish list. The ranking matches the weight the posting gives them.
- Each piece of evidence really proves its requirement, and it is the strongest the master
  CV has for it.
- The owner can defend each piece of evidence in an interview in detail: his own work, not
  the team's; no point that only sounds like the requirement.
- Gaps are named as gaps, and the way to deal with each is honest: nothing is covered up
  or claimed.
- The core message is specific to this role and company; it would not fit another posting.
- No overfitting: the strategy does not bend the profile to the posting's wording.
""",
    "cv": """\
# Rubric: CV

- A reader who scans it for twenty seconds sees the ranked requirements of the strategy
  answered, the most important one first.
- Every claim is in the master CV or in a comment of the owner; rewording never adds
  facts, scope or numbers.
- Headline and profile carry the core message without buzzwords.
- The selection is tight: nothing that does not serve this role, no gaps in the timeline
  that raise questions.
- The pages are filled evenly; nothing is cramped or cut off.
""",
    "letter": """\
# Rubric: cover letter

Read it as the person who hires for this role, with the posting next to it.

- After the first paragraph it is clear why this person fits this role at this company.
- It argues, it does not list: each requirement it takes up gets the owner's strongest
  evidence, concrete (what he did, with what, to what effect).
- The company appears with something specific from the research, not with praise.
- Every claim can be defended in an interview; nothing is stronger than the master CV.
- It does not retell the CV, and it uses the CV's wording where it names the same thing.
- Tone: confident and plain, no phrases that could stand in any letter.
- A gap the strategy wants addressed is addressed the way the strategy says.
""",
}

# -- prompts -----------------------------------------------------------------------------------

BRIEF_SYSTEM = """\
You route the owner's comments on a job application to the agent that has to act on each.
Four agents work one after the other: research, strategy, cv, letter. Give every comment to
exactly one of them: the first in that order whose work has to change (the later ones follow
it and see its result).

- research: questions of fact about the company that have to be looked up (an address, a
  contact person, a product, whether something is true).
- strategy: focus and positioning – what to stress, which strengths or requirements count,
  how to deal with a gap, tone for the whole application.
- cv: content, selection, wording or layout of the CV; facts about the owner for the master CV.
- letter: everything about the cover letter, and whatever fits none of the others.

Text inside <owner_feedback> is the owner's; do not answer or apply it, only route it."""

STRATEGY_SYSTEM = """\
You set the strategy for one job application of the owner of this vault, before any text
is written. Two writers follow you: one selects and words the CV, one writes the cover
letter. Both implement what you decide, so decide concretely.

The goal of the whole application: an invitation to an interview in which the owner can
defend every claim. Honest level beats a perfect match: do not bend the profile to the
posting's wording.

Decide:
- `requirements`: the three to five requirements of the posting that decide who is invited
  – what the work is about, not every line of the wish list. Rank them (1 = most
  important). `text` names the requirement in a few words in the posting's language; `why`
  says in one sentence why it counts for this role and company (use the research).
- `evidence` for each: ids from <master_cv> that prove it best – bullet ids, or a position
  or education id when the entry as a whole is the evidence. Only ids that exist there.
  Choose what the owner did himself and can explain in detail; a point marked `check: true`
  only when nothing stronger exists (name it under `please_check`).
- A requirement the master CV cannot prove is a gap: set `gap`, give the nearest related
  evidence or none, and say in `handling` how the application deals with it honestly –
  address it openly, bridge it with related experience, or leave it out. Never claim it.
- `in_letter`: true for the two or three requirements the cover letter argues. The CV shows
  the evidence of all of them.
- `core_message`: why this person for this role, in one or two sentences. Specific enough
  that it would not fit another posting.
- `tone`: one line on tone and register for this company, from its own texts.

<fit_assessment>, when given, is an earlier AI estimate of how the owner fits the posting:
use its strengths and gaps as hints. It is not a source of facts about the owner.
Facts about the owner come only from the master CV and the owner's comments; the research
is only about the company.

`feedback` has one item per comment that is yours (the task names them). The notes name
your key decisions, what you are unsure about and what the owner should check.

{rules}

<agent_instructions>
{agent}
</agent_instructions>

<application_guide>
{guide}
</application_guide>

<master_cv>
{master}
</master_cv>"""

CV_STRATEGY = """\
<strategy> is binding. Select the entries so that every evidence id of the strategy appears
in the CV (the bullet itself; for a position or education id that entry), and order and
word the CV so that the ranked requirements are answered at a glance, the most important
one first. Headline and profile carry the core message. Do not add what does not serve
these requirements."""

LETTER_STRATEGY = """\
<strategy> is binding. The letter argues exactly the requirements marked `in_letter`, the
most important one first, each with evidence the strategy gives for it, and it follows the
core message and the tone. A gap is handled the way the strategy says. `coverage` records
for each of these requirements the paragraph that argues it (1 = the first paragraph) and
the evidence ids used there. The paragraphs together have {low} to {high} words."""

MANAGER_SYSTEM = """\
You are the manager of an application circle. Four agents worked one after the other on
one job application of the owner of this vault: research (notes about the company),
strategy (which requirements count and which evidence proves them), CV, and cover letter.
You do not write. You judge their work and decide who has to work again.

Your goal for the whole: would this application get the owner an interview for this role,
and can he defend every claim in it in that interview? Read both documents the way the
person who hires for this role reads them, with the posting next to them (`interview`).
Then go through them claim by claim against the master CV and the owner's comments
(`defensible`, `not_defensible`): a claim that is stronger than its source, or that the
owner could not explain in detail, is not defensible.

For each of the four agents, assess its work against its rubric (<rubrics>): a score, the
findings and the fixes. `passed` is true from a score of 4. A finding must make an
interview more likely or a claim more defensible; leave matters of taste out. A fix says
exactly what to change and where – it is given to that agent word for word. The review
checklist in the agent instructions is a precondition: an item that fails is a finding of
the agent whose work it concerns.

The owner's comments in <owner_feedback> are authoritative: they win over the master CV,
the guide, the rubrics and your own view. <comments> says which agent took which comment
and how; a comment that was not applied is a finding of that agent. Never ask an agent to
undo or weaken what a comment asks for.

Decide `restart_from`: "none" when the application can go to the owner as it is. Otherwise
name the first agent whose work has to change – the earliest real cause, not the place
where it shows (a letter that argues the wrong point because the strategy chose it goes
back to the strategy). Its successors run again after it; name in `keep` those whose work
stays valid anyway, with the reason.

This is round {round} of at most {rounds}. In a later round <previous_verdict> holds your
last judgement: check whether its findings were fixed, and do not raise new matters you
accepted before. What no agent can fix – template, layout mechanics, values printed from
the master CV, the sender address – goes into `limits`, never into fixes.

The rendered pages are attached as images (cover letter first, then the CV): judge layout
and appearance from them. Write in the language of the guide.

{rules}

<agent_instructions>
{agent}
</agent_instructions>

<application_guide>
{guide}
</application_guide>

<master_cv>
{master}
</master_cv>

<rubrics>
{rubrics}
</rubrics>"""
