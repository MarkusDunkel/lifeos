"""Data of a job application: personal data, the master CV and one draft.

The master CV (vault, YAML) holds every position, education entry and bullet with a
stable id. A draft only *selects* from it: positions and bullets by id, titles from the
allowed variants. Companies, places and periods always come from the master, so the
writer cannot invent them. Facts the owner gives in review comments reach the master
first (``master.py``), so the draft can use them in the same run.

``check: true`` marks an entry or bullet that still has to be confirmed by the owner;
``origin`` says where a fact came from (e.g. the review comment that added it).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

Language = Literal["de", "en"]

MONTHS_DE = (
    "Jänner", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)  # fmt: skip


MONTHS_EN = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
# German words in the master's periods and their English form
PERIOD_EN = dict(zip(MONTHS_DE, MONTHS_EN, strict=True)) | {
    "Januar": "January", "seit": "since", "Seit": "Since", "heute": "present",
    "laufend": "ongoing", "bis": "to",
}  # fmt: skip
SECTIONS = {
    "de": {"experience": "Arbeitserfahrung", "education": "Ausbildung",
           "more": "Fähigkeiten und Interessen", "technical": "Technische Kenntnisse",
           "interests": "Interessen", "languages": "Sprachen", "cv": "Lebenslauf"},
    "en": {"experience": "Experience", "education": "Education",
           "more": "Skills and Interests", "technical": "Technical skills",
           "interests": "Interests", "languages": "Languages", "cv": "CV"},
}  # fmt: skip


def german_date(day: date) -> str:
    """Austrian long date: "17. November 2026"."""
    return f"{day.day}. {MONTHS_DE[day.month - 1]} {day.year}"


def long_date(day: date, language: str = "de") -> str:
    """The date of the letter: "17. November 2026" or "17 November 2026"."""
    if language == "en":
        return f"{day.day} {MONTHS_EN[day.month - 1]} {day.year}"
    return german_date(day)


def localize_period(period: str, language: str = "de") -> str:
    """A period of the master CV ("Februar 2026 – November 2026", "seit September 2026") in
    the language of the documents. The master is kept in German; only fixed words change."""
    if language != "en":
        return period
    return re.sub(r"[A-Za-zÄÖÜäöü]+", lambda m: PERIOD_EN.get(m.group(), m.group()), period)


class DraftError(ValueError):
    """A draft refers to something the master CV does not contain."""


# -- vault data ----------------------------------------------------------------------


class Address(BaseModel):
    """A sender address the owner applies from."""

    key: str
    label: str = ""
    street: str = ""
    city: str = ""


class Personal(BaseModel):
    name: str
    street: str = ""  # of the chosen address (see ``at``); alone in files without addresses
    city: str = ""
    addresses: list[Address] = Field(default_factory=list)  # the first is the default
    phone: str = ""
    phone_link: str = ""
    email: str = ""
    github: str = ""
    linkedin: str = ""
    photo: str | None = None

    def address(self, key: str | None) -> Address | None:
        """The address ``key``; unknown or none: the default. None without addresses."""
        if not self.addresses:
            return None
        return next((a for a in self.addresses if a.key == key), self.addresses[0])

    def at(self, key: str | None) -> Personal:
        """These data with street and city of the address ``key``."""
        chosen = self.address(key)
        if chosen is None:
            return self
        return self.model_copy(update={"street": chosen.street, "city": chosen.city})


class Bullet(BaseModel):
    id: str
    text: str
    url: str | None = None
    check: bool = False
    origin: str | None = None


class Position(BaseModel):
    id: str
    title: str
    title_variants: list[str] = Field(default_factory=list)
    company: str
    place: str = ""
    place_en: str = ""  # for documents in English, e.g. "Vienna"; empty = `place`
    period: str
    bullets: list[Bullet] = Field(default_factory=list)
    check: bool = False
    origin: str | None = None


class Education(BaseModel):
    id: str
    institution: str
    degree: str
    detail: str = ""
    # for documents in English; empty = the German value
    institution_en: str = ""
    degree_en: str = ""
    detail_en: str = ""
    period: str
    inline: bool = False
    bullets: list[Bullet] = Field(default_factory=list)
    check: bool = False
    origin: str | None = None


class SkillGroup(BaseModel):
    label: str = Field(description="e.g. 'Softwareentwicklung'")
    items: str = Field(description="comma-separated, e.g. 'Python, SQL, Git'")


class Skills(BaseModel):
    technical: str = ""
    groups: list[SkillGroup] = Field(default_factory=list)  # shown instead of `technical`
    interests: str = ""
    languages: str = ""
    origin: str | None = None


class MasterCv(BaseModel):
    headline_examples: list[str] = Field(default_factory=list)
    profile_examples: list[str] = Field(default_factory=list)
    positions: list[Position]
    education: list[Education] = Field(default_factory=list)
    skills: Skills = Field(default_factory=Skills)


# -- a draft (written by the AI, reviewed by the user) -------------------------------------


class ChosenBullet(BaseModel):
    base: str = Field(description="id of the master bullet this point is based on")
    text: str = Field(description="the point as it appears in this CV (may be reworded)")


class ChosenPosition(BaseModel):
    id: str = Field(description="id of a master position")
    title: str = Field(description="the master title or one of its title_variants")
    bullets: list[ChosenBullet]


class ChosenEducation(BaseModel):
    id: str = Field(description="id of a master education entry")
    bullets: list[ChosenBullet] = Field(default_factory=list)


class CvSections(BaseModel):
    experience: str = "Arbeitserfahrung"
    education: str = "Ausbildung"
    more: str = "Weiteres zu meiner Person"


class CvLayout(BaseModel):
    """Layout of the CV; the template spreads the content evenly over the page(s) anyway."""

    font_size: float = Field(default=10.0, ge=8.0, le=12.0, description="body text in pt")
    fill_pages: bool = Field(
        default=True, description="spread the content evenly so the last page is filled"
    )


class CvSelection(BaseModel):
    headline: str = Field(description="line under the name, tailored to the position")
    profile: str = Field(description="one or two sentences between the header rules")
    positions: list[ChosenPosition]
    education: list[ChosenEducation]
    technical_skills: str = Field(default="", description="empty = master value")
    skill_groups: list[SkillGroup] = Field(
        default_factory=list,
        description="technical skills in groups, one line each; empty = master groups",
    )
    sections: CvSections = Field(default_factory=CvSections)
    more_rows: list[SkillGroup] = Field(
        default_factory=list,
        description="the rows of the last section, each 'label: items' (e.g. 'Softwareentwicklung:"
        " Python, SQL', 'Sprachen: …'); they replace the default rows (technical skills, "
        "interests, languages); empty = default rows from the master",
    )
    layout: CvLayout = Field(default_factory=CvLayout)


class Letter(BaseModel):
    recipient: list[str] = Field(description="address lines: company, 'z. Hd. …', street, city")
    subject: str
    salutation: str = Field(description="e.g. 'Sehr geehrte Frau Kreuzer,'")
    paragraphs: list[str]
    closing: str = "Mit freundlichen Grüßen"


class Draft(BaseModel):
    language: Language = Field(
        default="de",
        description="language of both documents = language of the posting; the code sets the "
        "date, the periods and the `*_en` values of the master CV accordingly",
    )
    letter: Letter
    cv: CvSelection


# -- resolving a draft against the master --------------------------------------------------


def _bullets(chosen: list[ChosenBullet], master: list[Bullet], where: str) -> list[dict]:
    known = {b.id: b for b in master}
    out = []
    for item in chosen:
        base = known.get(item.base)
        if base is None:
            raise DraftError(f"{where}: unknown bullet id {item.base!r}")
        out.append({"text": item.text, "url": base.url})
    return out


def resolve_cv(cv: CvSelection, master: MasterCv, language: str = "de") -> dict[str, Any]:
    """The CV as the template needs it; fails on anything not backed by the master.

    For ``language="en"`` the periods are localized and the ``*_en`` values of the master
    replace the German ones where they are set.
    """
    en = language == "en"
    positions = {p.id: p for p in master.positions}
    education = {e.id: e for e in master.education}
    out_positions = []
    for chosen in cv.positions:
        pos = positions.get(chosen.id)
        if pos is None:
            raise DraftError(f"unknown position id {chosen.id!r}")
        if chosen.title not in (pos.title, *pos.title_variants):
            allowed = ", ".join(repr(t) for t in (pos.title, *pos.title_variants))
            raise DraftError(
                f"title {chosen.title!r} is not allowed for position {pos.id!r}"
                f" (use one of {allowed} verbatim, never a translation)"
            )
        out_positions.append(
            {
                "title": chosen.title,
                "company": pos.company,
                "place": (en and pos.place_en) or pos.place,
                "period": localize_period(pos.period, language),
                "bullets": _bullets(chosen.bullets, pos.bullets, pos.id),
            }
        )
    out_education = []
    for chosen in cv.education:
        edu = education.get(chosen.id)
        if edu is None:
            raise DraftError(f"unknown education id {chosen.id!r}")
        out_education.append(
            {
                "institution": (en and edu.institution_en) or edu.institution,
                "degree": (en and edu.degree_en) or edu.degree,
                "detail": (en and edu.detail_en) or edu.detail,
                "period": localize_period(edu.period, language),
                "inline": edu.inline,
                "bullets": _bullets(chosen.bullets, edu.bullets, edu.id),
            }
        )
    return {
        "headline": cv.headline,
        "profile": cv.profile,
        "positions": out_positions,
        "education": out_education,
        "sections": cv.sections.model_dump(),
        "rows": more_rows(cv, master, language),
        "layout": cv.layout.model_dump(),
    }


def more_rows(cv: CvSelection, master: MasterCv, language: str = "de") -> list[dict]:
    """Rows of the last section: ``{label, items, indent}``; a row without items is a heading.

    The draft's own rows win; otherwise technical skills (grouped if there are groups),
    interests and languages from the master, with the draft's tailored skills.
    """
    if cv.more_rows:
        return [{"label": r.label, "items": r.items, "indent": False} for r in cv.more_rows]
    skills = master.skills
    groups = cv.skill_groups or skills.groups
    technical = cv.technical_skills.strip() or skills.technical
    rows: list[dict] = []
    names = SECTIONS.get(language, SECTIONS["de"])
    if groups:
        rows.append({"label": names["technical"], "items": "", "indent": False})
        rows += [{"label": g.label, "items": g.items, "indent": True} for g in groups]
    elif technical:
        rows.append({"label": names["technical"], "items": technical, "indent": False})
    for label, value in (
        (names["interests"], skills.interests),
        (names["languages"], skills.languages),
    ):
        if value:
            rows.append({"label": label, "items": value, "indent": False})
    return rows
