"""What an application is addressed by: the official page to apply on, the postal address and
the contact person, each with the page it was taken from.

Research looks these up before anybody writes (prompt ``facts`` of its block) and they are
kept in ``facts.yaml`` in the application's folder. The code, not the writer, puts address
and contact person into the cover letter, so every candidate carries the same ones and none
can change them. The owner checks them on the ticket, where each links its source, and finds
them again on the page of sent applications.

A fact is only as good as its page: without a source, or with a job board as its source, it
is never shown as confirmed (:func:`settled`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import yaml
from pydantic import BaseModel, Field, ValidationError

from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.model import Draft, Language, Letter

FACTS_FILE = "facts.yaml"
MAX_HEADS_UP = 5  # what the owner has to know, on the ticket
HEADS_UP_CHARS = 200
Status = Literal["confirmed", "uncertain", "not_found", "owner"]
# job boards and networks: where a posting is found, never where the company says it itself
BOARDS = ("karriere.at", "devjobs.at", "stepstone.at", "stepstone.de", "indeed.com",
          "linkedin.com", "xing.com", "willhaben.at", "hokify.at", "metajob.at", "jobs.at",
          "ams.at", "glassdoor.com", "glassdoor.at", "kununu.com", "monster.at",
          "jooble.org", "talent.com", "adzuna.at")  # fmt: skip
HEADS_UP = (
    f"at most {MAX_HEADS_UP} lines for the owner, one short sentence each, the most important "
    "first: only what he has to decide or check himself before he sends this application (a "
    "claim he must confirm, a question only he can answer, a risk he should know). Not what "
    "you did or left out and why, and nothing on address, contact person or salutation. "
    "Empty when there is nothing"
)


class Fact(BaseModel):
    status: Status = Field(
        default="not_found",
        description="confirmed: you opened a page of the company itself (or an official "
        "register) that states it; uncertain: found, but only elsewhere, outdated or "
        "ambiguous; not_found; owner: the owner stated it himself in <owner_feedback>",
    )
    source: str = Field(default="", description="the full URL of the page that states it")
    note: str = Field(
        default="",
        description="one short sentence, only when the owner has to know it (why uncertain, "
        "which other value exists); else empty; in the language of <owner_feedback> or German",
    )


class ApplyPage(Fact):
    url: str = Field(
        default="",
        description="the page on the company's own site (or its own applicant portal) where "
        "exactly this job can be applied for; when the job is not to be found there, the "
        "company's career page, with status not_found",
    )


class PostalAddress(Fact):
    lines: list[str] = Field(
        default_factory=list[str],
        description="the address lines of the letter: the company with its legal form, "
        "street, postal code and city; no person",
    )


class ContactPerson(Fact):
    name: str = Field(default="", description="with title, e.g. 'Mag. Anna Muster'")
    line: str = Field(
        default="",
        description="the address line in the language of the posting, e.g. 'z. Hd. Frau "
        "Mag. Anna Muster' or 'Attn. Ms Anna Muster'",
    )
    salutation: str = Field(
        default="", description="e.g. 'Sehr geehrte Frau Mag. Muster,'; with the comma"
    )


class Facts(BaseModel):
    """What the letter is addressed by, and where the owner applies."""

    language: Language = Field(
        default="de", description="the language of the posting: of `line` and `salutation`"
    )
    apply: ApplyPage = Field(default_factory=ApplyPage)
    address: PostalAddress = Field(default_factory=PostalAddress)
    contact: ContactPerson = Field(default_factory=ContactPerson)

    def recipient(self, language: str) -> list[str]:
        """The address lines of the letter; empty when no address was found."""
        if self.address.status == "not_found" or not self.address.lines:
            return []
        first, *rest = self.address.lines
        return [first, *([self.contact.line] if self.named(language) else []), *rest]

    def named(self, language: str) -> bool:
        """Whether the letter addresses the person that was found. An uncertain name is used
        too; the ticket tells the owner to check it."""
        return bool(self.contact.status != "not_found" and self.language == language
                    and self.contact.line and self.contact.salutation)  # fmt: skip


def web_url(text: str) -> str:
    """``text`` as a link that is safe to show, or "" when it is no web address."""
    text = text.strip()
    try:
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return ""
    except ValueError:
        return ""
    return quote(text, safe=":/?#[]@!$&'*+,;=%~-._")  # brackets of Markdown links too


def on_board(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == b or host.endswith("." + b) for b in BOARDS)


def _plain(text: str) -> str:
    return " ".join(text.split())


def settled(found: Facts) -> Facts:
    """What was found, with a status it can carry: no confirmation without a page, none by a
    job board, and an application page that is one is no official page."""
    out = found.model_copy(deep=True)
    out.address.lines = [_plain(line) for line in out.address.lines if line.strip()]
    for name in ("name", "line", "salutation"):
        setattr(out.contact, name, _plain(getattr(out.contact, name)))
    out.apply.url = web_url(out.apply.url)
    if on_board(out.apply.url):
        out.apply.url, out.apply.status = "", "not_found"
    values = ((out.apply, out.apply.url), (out.address, out.address.lines),
              (out.contact, out.contact.name))  # fmt: skip
    for fact, value in values:
        fact.source, fact.note = web_url(fact.source), _plain(fact.note)
        if not value:
            fact.status = "not_found"
        elif fact.status == "confirmed":
            source = fact.source or (out.apply.url if fact is out.apply else "")
            if not source or on_board(source):
                fact.status = "uncertain"
    return out


def read_facts(vault: Vault, folder: str) -> Facts | None:
    try:
        data = yaml.safe_load(vault.resolve(f"{folder}/{FACTS_FILE}").read_text(encoding="utf-8"))
        return settled(Facts.model_validate(data)) if isinstance(data, dict) else None
    except (OSError, yaml.YAMLError, ValidationError):
        return None


def write_facts(vault: Vault, folder: str, facts: Facts) -> str:
    rel = f"{folder}/{FACTS_FILE}"
    text = yaml.safe_dump(facts.model_dump(), allow_unicode=True, sort_keys=False)
    write_atomic(vault.resolve(rel), text)
    return rel


def by_hand(before: Facts | None, previous: str) -> dict[str, Any]:
    """The address and the salutation the owner changed himself in the draft he read
    (``previous``, a ``draft.json``): they differ from what ``before`` had put there."""
    if before is None or not previous.strip():
        return {}
    try:
        draft = Draft.model_validate_json(previous)
    except ValidationError:
        return {}
    out: dict[str, Any] = {}
    set_then = before.recipient(draft.language)
    if set_then and draft.letter.recipient != set_then:
        out["recipient"] = draft.letter.recipient
    if (before.named(draft.language)
            and draft.letter.salutation != before.contact.salutation):  # fmt: skip
        out["salutation"] = draft.letter.salutation
    return out


def addressed(letter: Letter, facts: Facts | None, language: str,
              own: dict[str, Any] | None = None) -> Letter:  # fmt: skip
    """The letter with the address and the contact person that were looked up; what the owner
    changed by hand (``own``) stays."""
    changed: dict[str, Any] = {}
    if facts is not None and facts.recipient(language):
        changed["recipient"] = facts.recipient(language)
    if facts is not None and facts.named(language):
        changed["salutation"] = facts.contact.salutation
    return letter.model_copy(update=changed | (own or {}))


def for_the_writer(facts: Facts) -> str:
    """What the writer is told: these lines are not its work."""
    lines = facts.recipient(facts.language) or ["(no address was found: use the posting's)"]
    who = (f"Salutation: {facts.contact.salutation}" if facts.named(facts.language)
           else "No contact person was found: use a neutral salutation.")  # fmt: skip
    return "\n".join([*lines, "", who, "", "Research looked this up. The code puts the address "
                      "and the salutation into the letter: do not look them up, do not "
                      "comment on them."])  # fmt: skip


# -- for the owner --------------------------------------------------------------------------------


def _text(value: str) -> str:
    """Words from the web inside a Markdown line: no links, no markup of their own."""
    return "".join(f"\\{c}" if c in "\\[]*_`<>|#" else c for c in _plain(value))


def _link(label: str, url: str) -> str:
    return f"[{label}]({url})"


def facts_lines(facts: Facts, t: Callable[..., str]) -> list[str]:
    """The three facts for the ticket: value, source, how sure; one line each."""
    out: list[str] = []
    page = facts.apply
    if page.url and page.status != "not_found":
        value = _link(t("facts_apply_job"), page.url)
    elif page.url:
        value = _link(t("facts_apply_careers"), page.url)
    else:
        value = ""
    rows: list[tuple[str, str, Fact]] = [
        ("facts_apply", value, page),
        ("facts_address", _text(", ".join(facts.address.lines)), facts.address),
        ("facts_contact", _text(facts.contact.name), facts.contact),
    ]
    for label, shown, fact in rows:
        parts = [shown] if shown else []
        if fact.source and fact is not page:
            parts.append(_link(t("facts_source"), fact.source))
        parts.append(t(f"facts_{fact.status}"))
        if fact.note:
            parts.append(_text(fact.note))
        out.append(f"- {t(label)} " + " · ".join(parts))
    return out


def heads_up(items: list[str]) -> list[str]:
    """The writer's few lines for the owner, kept few and short."""
    lines = [_plain(i).lstrip("-• ") for i in items if i.strip()]
    return [i if len(i) <= HEADS_UP_CHARS else i[: HEADS_UP_CHARS - 1].rstrip() + "…"
            for i in lines[:MAX_HEADS_UP]]  # fmt: skip
