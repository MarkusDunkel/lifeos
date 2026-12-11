"""What the reader takes from a referral letter of the employment service."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Place(BaseModel):
    city: str = ""
    region: str = ""  # the federal state, when the letter or the posting names it
    country: str = ""


class ReferralReading(BaseModel):
    """A referral letter: the cover letter of the office and the posting it passes on.

    The customer number of the owner is deliberately not part of it: it is stored nowhere.
    """

    is_referral: bool = Field(
        description="True only for a referral letter of the employment service with a posting."
    )
    order_number: str = Field(default="", description="The number of the order (the vacancy).")
    letter_date: str = Field(default="", description="The date of the letter, as YYYY-MM-DD.")
    office: str = Field(default="", description="The office that sent the letter.")
    advisor: str = Field(default="", description="The person who signed the letter.")
    report_days: int = Field(
        default=8, description="Within how many days the owner has to report back."
    )
    company: str = Field(default="", description="The employer, as the posting names it.")
    title: str = Field(default="", description="The position, without the number of vacancies.")
    locations: list[Place] = Field(default_factory=list)
    salary_amount: float | None = Field(
        default=None, description="The minimum salary the posting states, gross."
    )
    salary_unit: Literal["YEAR", "MONTH", "HOUR"] = "MONTH"
    employment: list[str] = Field(
        default_factory=list, description="E.g. full-time, part-time, as the posting says."
    )
    apply_url: str = Field(default="", description="The link the posting asks to apply at.")
    apply_how: str = Field(
        default="", description="How to apply and what to send, in one or two sentences."
    )
    description: str = Field(
        default="",
        description=(
            "The posting as Markdown, word for word and in its language: tasks, requirements, "
            "what the employer offers, salary. Not the cover letter, not the form at the end."
        ),
    )
