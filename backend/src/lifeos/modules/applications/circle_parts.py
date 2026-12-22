"""What the application circle is made of: its outputs and its fixed checks.

The circle itself (who runs when, the reviewer's decision, resuming) is in ``circle.py``.
Everything here is plain data and pure functions, so the checks can be tested without a
model. The prompts and the rubrics are not here: they lie in the vault, in the block and
contract files of the control room (``lifeos.modules.room.definitions``), and the numbers
below are only the defaults for what those files leave open.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from lifeos.modules.applications.facts import HEADS_UP
from lifeos.modules.applications.model import ChosenEducation, ChosenPosition, Letter
from lifeos.modules.applications.render import MIN_FILL
from lifeos.modules.applications.writer import LetterPart

Agent = Literal["research", "writer"]
ORDER: tuple[Agent, ...] = ("research", "writer")
WORDS = (150, 480)  # a safety net for the body of the cover letter, in words, not a target
REVISIONS = 1  # the writer revises this often after a review; then the owner decides
POINTS = 5  # the reviewer gives the writer at most this many points
BUDGET_EUR = 5.0  # per run, at list price
GOOD = 4  # a score from here on is good enough to send

# -- outputs -------------------------------------------------------------------------------


class WriterLetter(LetterPart):
    """The writer's letter call: the letter, and the thread it follows."""

    plan: str = Field(
        description="the thread of this application in two or three sentences: why this "
        "person for this role, the two or three points that carry the letter, and the "
        "strongest evidence for the most important one. For the owner and the reviewer; "
        "it is not printed"
    )
    project_sheet: str = Field(
        default="",
        description="only when <project_sheets> is given: the slug of the project sheet that "
        'goes out with this application, or "none"',
    )
    heads_up: list[str] = Field(default_factory=list[str], description=HEADS_UP)


class Assignment(BaseModel):
    number: int = Field(description="the number of the comment in <owner_feedback>")
    agent: Agent
    why: str = Field(description="a few words: why this agent")


class Brief(BaseModel):
    """The reviewer's routing of the owner's comments: exactly one agent each."""

    assignments: list[Assignment]


class Assessment(BaseModel):
    agent: Agent
    score: int = Field(ge=1, le=5, description="5 nothing to improve, 4 good enough to send, "
                       "3 or lower clearly weaker than the sent applications")  # fmt: skip
    findings: list[str] = Field(description="what is wrong, concrete, with the place")


class Point(BaseModel):
    """One change for the writer."""

    document: Literal["cv", "letter"]
    where: str = Field(description="the place, e.g. 'paragraph 2' or 'profile'")
    quote: str = Field(description="the words concerned, quoted exactly (a few words)")
    problem: str = Field(description="why it weakens the application")
    change: str = Field(description="the direction: what this place has to achieve "
                        "instead. Never a sentence to paste in: the writer finds the "
                        "words")  # fmt: skip
    view: Literal["owner", "company"] = Field(
        description="owner: found against the owner's standard (the knowledge files); "
        "company: found reading as the person who hires"
    )


class ReviewPoint(BaseModel):
    point: str = Field(description="what stands in the way of the invitation, and where")
    why: str = Field(description="why it matters to the person who hires, in a sentence")


class ReviewNotes(BaseModel):
    """The reviewer's work since 2026-12-19: it reads the application and gives the writer
    points. It changes nothing itself; the writer decides what to take, with its reasons."""

    invite: int = Field(
        ge=1, le=5,
        description="the documents as you got them: would you invite? 5 certainly, "
        "4 likely, 3 open, 2 unlikely, 1 no",
    )  # fmt: skip
    judgement: str = Field(description="two or three sentences for the owner: what you saw")
    points: list[ReviewPoint] = Field(
        default_factory=list[ReviewPoint],
        description="what would make the invitation more likely, the most important first; "
        "empty when you would change nothing",
    )


class Answer(BaseModel):
    point: int = Field(description="the number of the reviewer's point")
    taken: bool = Field(description="true if you worked it in")
    why: str = Field(description="one sentence: why you took it, or why not")


class Revision(BaseModel):
    """The writer's answer to the review, in the same conversation as its letter: what it
    took and why, and the final cover letter and head of the CV."""

    answers: list[Answer] = Field(description="one per point of the reviewer")
    headline: str = Field(description="the line under the name on the CV, as it goes out")
    profile: str = Field(description="the profile text at the top of the CV, as it goes out")
    letter: Letter
    project_sheet: str = Field(
        default="",
        description='the slug of the project sheet that goes out, "none", or empty to keep '
        "your earlier choice",
    )
    positions: list[ChosenPosition] = Field(
        default_factory=list[ChosenPosition],
        description="only the CV positions you change, each whole as in <cv_selection> (id, "
        "title, all its points); empty = all stay as they are",
    )
    education: list[ChosenEducation] = Field(
        default_factory=list[ChosenEducation],
        description="only the education entries you change, each whole; empty = keep",
    )
    cut: list[str] = Field(
        default_factory=list[str],
        description="what you removed from the letter or the CV that no point asked for, each "
        "with why in one sentence; empty if you removed nothing else",
    )
    heads_up: list[str] = Field(default_factory=list[str], description=HEADS_UP)


class Review(BaseModel):
    """The reviewer's judgement of a draft until 2026-12-18: the few changes that matter
    most. Kept so that runs of that time can still be read."""

    defensible: bool = Field(
        description="can the owner defend every claim of both documents in an interview?"
    )
    not_defensible: list[str] = Field(
        default_factory=list[str], description="the claims he could not defend, with the place"
    )
    points: list[Point] = Field(
        description=f"at most {POINTS}, the most important first; empty when no change would "
        "make a real difference"
    )
    research: list[str] = Field(
        default_factory=list[str],
        description="facts about the company the letter needs that are missing or wrong in "
        "the research notes, to be looked up before the writer revises; usually empty",
    )
    limits: list[str] = Field(
        default_factory=list[str],
        description="what no change of the documents can fix: gaps the master CV does not "
        "close, the template, the sender address; they go to the owner's report",
    )
    assessments: list[Assessment] = Field(description="one each: research, writer")
    quality: int = Field(
        ge=1, le=5,
        description="compared with the best sent applications, in argument, language and "
        "form: 5 better, 4 as good, 3 weaker in a way the owner would notice, 2 clearly "
        "weaker, 1 not usable",
    )  # fmt: skip
    invite: int = Field(
        ge=1, le=5,
        description="as the person who hires for this role: would you invite? 5 certainly, "
        "4 likely, 3 open, 2 unlikely, 1 no",
    )  # fmt: skip
    summary: str = Field(description="two or three sentences for the owner: where it stands")


# -- fixed checks -----------------------------------------------------------------------------


def count_words(letter: Letter) -> int:
    """Words of the letter's body: the paragraphs, without address, subject and greeting."""
    return sum(len(paragraph.split()) for paragraph in letter.paragraphs)


def check_words(letter: Letter, limits: tuple[int, int] = WORDS) -> list[str]:
    words = count_words(letter)
    if limits[0] <= words <= limits[1]:
        return []
    return [f"letter: {words} words in the body ({limits[0]} to {limits[1]} allowed)"]


def check_fill(pages: int | None, fill: float, least: float = MIN_FILL) -> list[str]:
    """A CV on two pages fills its second page at least half: a page with a few lines on it
    looks unfinished. ``fill`` is how far down the text goes (render.last_page_fill)."""
    if not pages or pages < 2 or fill >= least:
        return []
    return [f"CV: the second page is filled only {fill:.0%} down (at least {least:.0%}): "
            "choose more relevant entries or points from the master CV so that it fills, or "
            "shorten the CV to one page"]  # fmt: skip


def check_lines(lonely: list[str]) -> list[str]:
    """Lines of the CV that end with one or two words on their own (render.lonely_ends).
    A soft check: the writer is asked once to reword, nothing fails on it."""
    return [f'CV: a text breaks badly, its last line holds only "{end.split(" / ")[-1]}" '
            f"({end}): reword that text a little, shorter or longer, so that its last line "
            "is not one or two words; keep what it says" for end in lonely]  # fmt: skip


DASH = re.compile(r"(\S+)\s*[\u2013\u2014]\s+(\S+)")


def check_dashes(texts: list[str], document: str = "letter") -> list[str]:
    """Dashes in running text (a fixed preference of the owner: he never wants them there).
    A dash between figures or dates is a range and stays. A soft check like
    :func:`check_lines`: the writer is asked once to reword, nothing fails on it."""
    found: list[str] = []
    for text in texts:
        for before, after in DASH.findall(text):
            if before[-1].isdigit():  # "2022 – 2024", "10 – 15 %": a range
                continue
            found.append(f'{document}: a dash in the running text ("{before} – {after}"): the '
                         "owner never wants dashes there; reword the sentence with a comma, a "
                         "colon or as two sentences and keep what it says")  # fmt: skip
    return found


def fact_of(problem: str) -> str:
    """The criterion of an agent's contract a problem of the fixed checks belongs to (the
    ids in the contract files ``A1 Research notes`` and ``A2 Draft``)."""
    if problem.startswith("letter: ") and "words in the body" in problem:
        return "letter-words"
    if problem.startswith("CV: the second page is filled"):
        return "cv-fill"
    if problem == "the research notes are empty":
        return "notes"
    if problem == "no source named in the research notes":
        return "sources"
    return "renders"


def clockwise(start: str) -> list[str]:
    """The agents that run from ``start`` on, in the circle's order."""
    return list(ORDER[ORDER.index(start) :])


def review_markdown(review: Review) -> str:
    """The reviewer's judgement for the owner to read."""
    lines = ["# Reviewer's judgement", "", review.summary, "",
             f"Defensible: {'yes' if review.defensible else 'no'} · as good as the sent ones: "
             f"{review.quality} of 5 · would invite: {review.invite} of 5", ""]  # fmt: skip
    if review.points:
        lines += ["## Points for the writer", ""]
        for i, p in enumerate(review.points, 1):
            doc = "CV" if p.document == "cv" else "Letter"
            lines += [f"{i}. {doc}, {p.where} ({p.view}): „{p.quote}“: {p.problem}",
                      f"   → {p.change}"]  # fmt: skip
        lines.append("")
    for title, items in (("Not defensible", review.not_defensible),
                         ("To look up", review.research),
                         ("Limits (for the owner)", review.limits)):  # fmt: skip
        if items:
            lines += [f"## {title}", ""] + [f"- {item}" for item in items] + [""]
    return "\n".join(lines).rstrip() + "\n"
