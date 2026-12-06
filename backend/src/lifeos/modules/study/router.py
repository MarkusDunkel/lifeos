from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from lifeos.modules.study.service import StudyError, StudyService

Grade = Literal["correct", "partial", "wrong", "known"]
CardStatus = Literal["new", "wrong", "partial", "learning", "secure"]


class GradeBody(BaseModel):
    result: Grade


# Response models. The service builds plain dicts (the MCP server returns the same ones);
# the router validates them into these models so the shapes are part of the contract.


class ExamOut(BaseModel):
    """One exam date of a subject with the topics (question banks) it covers."""

    date: str
    format: str
    topics: list[str]
    past: bool


class TopicProgressOut(BaseModel):
    cards: int
    secure: int
    seen: int
    dueNow: int
    exam: str | None
    examInDays: float | None
    minutesNeeded: int
    minutesPerDay: int | None


class WeakCardOut(BaseModel):
    id: str
    title: str
    wrong: int
    partial: int


class ProgressOut(BaseModel):
    """Readiness of a subject, overall and per topic."""

    cards: int
    seen: int
    secure: int
    new: int
    readiness: int
    dueNow: int
    nextExam: str | None
    examInDays: float | None
    minutesNeeded: int
    minutesPerDay: int | None
    weak: list[WeakCardOut]
    topics: dict[str, TopicProgressOut]


class BankBase(BaseModel):
    topic: str
    file: str
    code: str
    exam: str | None
    ownExam: bool
    examFormat: str


class BankSummaryOut(BankBase):
    """A question bank in the overview: only the number of its cards."""

    cards: int


class StudyCardOut(BaseModel):
    """A card with the learner's state for it."""

    id: str
    title: str
    fields: dict[str, str]
    status: CardStatus
    box: int
    seen: int
    wrong: int
    partial: int
    known: int
    lastAt: str | None
    lastResult: str | None


class BankOut(BankBase):
    """A question bank on the subject page: every card."""

    cards: list[StudyCardOut]


class SubjectBase(BaseModel):
    key: str
    name: str
    exam: str | None
    examFormat: str
    language: str
    cards: int
    topics: list[str]
    exams: list[ExamOut]


class SubjectSummaryOut(SubjectBase):
    banks: list[BankSummaryOut]
    progress: ProgressOut


class MaterialOut(BaseModel):
    """A learning text; `file` is relative to `ready/knowledge` (the knowledge API edits it)."""

    file: str
    title: str
    topic: str
    sections: list[str]


class SubjectDetailOut(SubjectBase):
    code: str
    subjectFile: str
    banks: list[BankOut]
    material: list[MaterialOut]
    script: list[MaterialOut]
    progress: ProgressOut


class SubjectProgressOut(ProgressOut):
    """The subject's summary and its readiness in one flat object. Where both have a field
    (`cards`, `topics`) the readiness wins, so `topics` is the progress per topic."""

    key: str
    name: str
    exam: str | None
    examFormat: str
    language: str
    exams: list[ExamOut]
    banks: list[BankSummaryOut]


class GradeResultOut(BaseModel):
    corrected: bool
    card: str
    previous: str | None
    result: Grade
    status: CardStatus
    box: int


def build_router(service: StudyService) -> APIRouter:
    router = APIRouter(prefix="/api/study", tags=["study"])

    @router.get("/subjects")
    def subjects() -> list[SubjectSummaryOut]:
        return [SubjectSummaryOut.model_validate(s) for s in service.overview()]

    @router.get("/subjects/{subject}")
    def detail(subject: str) -> SubjectDetailOut:
        try:
            return SubjectDetailOut.model_validate(service.detail(subject))
        except StudyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/{subject}/progress")
    def progress(subject: str) -> SubjectProgressOut:
        try:
            return SubjectProgressOut.model_validate(service.progress(subject))
        except StudyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.post("/{subject}/cards/{card_id}/grade")
    def grade(subject: str, card_id: str, body: GradeBody) -> GradeResultOut:
        """Correct the latest grade of a card, or mark it as known."""
        try:
            target = service.subject(subject)
            if target.card(card_id) is None:
                raise HTTPException(404, f"unknown card '{card_id}' in {target.key}")
        except StudyError as exc:
            raise HTTPException(404, str(exc)) from exc
        try:
            return GradeResultOut.model_validate(
                service.correct(card_id, body.result, subject=target.key)
            )
        except StudyError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router
