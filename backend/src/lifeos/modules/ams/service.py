"""Referrals of the employment service (AMS): postings the owner has to apply to.

The office sends a PDF: a cover letter (date, order number, "report back within 8 days"),
the posting, and a form for the company. The owner uploads it; the worker reads it, assesses
the posting like a recommended one, and the owner starts the application from here.

These postings are not his choice, so they are kept apart from everything he chose:

- they never enter the job pool (``job_postings``): no recommendation, no catalogue entry,
  no decision, nothing for the learning loops;
- their applications lie in ``Career/Applications/AMS/`` and nothing is learned from them.

Where things lie:

- the PDF in the file store, ``ams/<id>.pdf`` (``id``: the first 12 hex digits of its SHA-256);
- the referral in the vault, ``Career/AMS/<letter date> <company> – <title>.md``: the facts
  in the front matter, the posting as the body;
- machine state (attempts, errors, the fit, the assessment) in ``.lifeos/ams/<id>.json``.

The state of a referral follows from what is there: the PDF without a record is being read,
a record without an assessment is being assessed.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from lifeos.core.extract import to_markdown
from lifeos.core.extract.text import ExtractError, dump_front, front_matter
from lifeos.core.files import AMS_DIR, FileStore, pdf_pages
from lifeos.core.vault import STATE, Vault, write_atomic
from lifeos.modules.ams.model import ReferralReading
from lifeos.modules.applications.profile import CAREER, is_sent_folder
from lifeos.modules.applications.service import (
    ApplicationError,
    Applications,
    Assigned,
    folder_name,
)
from lifeos.modules.jobsearch.model import Location, Posting, Salary

log = logging.getLogger("lifeos.ams")

SOURCE = "ams"  # the source name of these postings (never in the pool)
AGENT = "ams-reader"  # agents/ams-reader.md: the model that reads the letters
RECORDS_DIR = f"{CAREER}/AMS"
STATE_DIR = f"{STATE}/ams"
MAX_UPLOAD = 20 * 1024 * 1024
MAX_ATTEMPTS = 3  # per stage; after that the owner retries by hand
ID_RE = re.compile(r"^[0-9a-f]{12}$")
READING, ASSESSING, READY, FAILED = "reading", "assessing", "ready", "failed"

READ_SYSTEM = """You read a referral letter of the Austrian employment service (AMS,
"Vermittlungsvorschlag") and return its facts.

The letter has three parts: the cover letter of the office (date, order number, who signed,
within how many days to report back), the posting it passes on, and a form the company fills
in. Take the facts as they are written; leave a field empty when the letter does not say it.
Never guess. The company is often named only in the running text of the posting.

`description` is the posting itself as Markdown, word for word and in its language, with
its lists as lists. Leave out the cover letter, the form and the page furniture (page
numbers, reference lines, addresses of the office).

A document that is not such a letter: `is_referral` false, everything else empty.

{agent}"""

# What the assessment is told: the usual question "should he apply?" is already answered.
ASSESS_NOTE = (
    "The employment service assigned this posting to the owner: he applies in any case. Do "
    "not argue whether he should apply. Assess the fit honestly all the same: what speaks "
    "for him, the gaps, the red flags, and what to clarify in an interview."
)


class AmsError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class _Final(Exception):  # noqa: N818 - a reading that no retry will change
    pass


@dataclass
class Record:
    """A referral as the vault holds it."""

    rel: str
    front: dict[str, Any]
    body: str


def pdf_rel(rid: str) -> str:
    return f"{AMS_DIR}/{rid}.pdf"


def state_rel(rid: str) -> str:
    return f"{STATE_DIR}/{rid}.json"


def _read_state(vault: Vault, rid: str) -> dict[str, Any]:
    try:
        data = json.loads(vault.resolve(state_rel(rid)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, Any]", data) if isinstance(data, dict) else {}


def assigned_assessment(vault: Vault, key: str) -> dict[str, Any] | None:
    """The assessment of an assigned posting (``ams:<id>``), for the application writer."""
    source, _, rid = key.partition(":")
    if source != SOURCE or not ID_RE.match(rid):
        return None
    stored: dict[str, Any] = _read_state(vault, rid).get("assessment") or {}
    return stored.get("assessment")


def posting_of(record: Record) -> Posting:
    """The posting of a referral, in the form the job search works with."""
    p: dict[str, Any] = record.front.get("posting") or {}
    salary: dict[str, Any] = p.get("salary") or {}
    places: list[dict[str, Any]] = p.get("locations") or []
    employment: list[Any] = p.get("employment_type") or []
    return Posting(
        source=SOURCE,
        id=str(record.front.get("id") or ""),
        url=str(p.get("url") or ""),
        title=str(p.get("title") or ""),
        company=str(p.get("company") or ""),
        locations=[Location(**loc) for loc in places],
        salary=Salary(amount=float(salary["amount"]), unit=str(salary.get("unit") or "MONTH"))
        if salary.get("amount")
        else None,
        employment_type=[str(e) for e in employment],
        description=record.body.strip(),
    )


def state_of(record: Record | None, state: dict[str, Any]) -> str:
    """Where a referral stands, from what is there."""
    stage = "read" if record is None else "assess"
    done = record is not None and bool(state.get("assessment"))
    if done:
        return READY
    attempts: dict[str, Any] = state.get("attempts") or {}
    if state.get("final") or int(attempts.get(stage, 0)) >= MAX_ATTEMPTS:
        return FAILED
    return READING if record is None else ASSESSING


class AmsStore:
    """What the web service and the reader share: the referrals and their state."""

    def __init__(self, vault: Vault, files: FileStore) -> None:
        self.vault = vault
        self.files = files
        self._lock = threading.Lock()

    def state(self, rid: str) -> dict[str, Any]:
        return _read_state(self.vault, rid)

    def save_state(self, rid: str, state: dict[str, Any]) -> None:
        write_atomic(self.vault.resolve(state_rel(rid)), json.dumps(state, ensure_ascii=False))

    def records(self) -> dict[str, Record]:
        """The referrals of the vault, by id."""
        root = self.vault.resolve(RECORDS_DIR)
        out: dict[str, Record] = {}
        for file in sorted(root.glob("*.md")) if root.is_dir() else []:
            try:
                text = file.read_text(encoding="utf-8")
            except OSError:
                continue
            front = front_matter(text)
            rid = str(front.get("id") or "")
            if not ID_RE.match(rid):
                continue
            body = text[text.find("\n---\n", 4) + 5 :]
            out[rid] = Record(self.vault.relative(file), front, body.strip())
        return out

    def ids(self) -> list[str]:
        """Every referral: the uploaded PDFs and the records (a PDF may have been lost)."""
        folder = self.files.resolve(AMS_DIR)
        pdfs: set[str] = {p.stem for p in folder.glob("*.pdf")} if folder.is_dir() else set()
        return sorted(i for i in pdfs | set(self.records()) if ID_RE.match(i))

    def write_record(self, record: Record) -> None:
        text = dump_front(record.front) + "\n" + record.body.strip() + "\n"
        write_atomic(self.vault.resolve(record.rel), text)


class AmsService(AmsStore):
    """The web side: upload, list, start the application."""

    def __init__(self, vault: Vault, files: FileStore, applications: Applications,
                 committer: Callable[[list[str], str], None] | None = None,
                 timezone: str = "UTC") -> None:  # fmt: skip
        super().__init__(vault, files)
        self.applications = applications
        self.committer = committer
        self.tz = ZoneInfo(timezone)
        applications.assigned_posting = self.posting

    def _today(self) -> str:
        return datetime.now(self.tz).date().isoformat()

    def _checked(self, rid: str) -> str:
        if not ID_RE.match(rid) or rid not in self.ids():
            raise AmsError("referral not found", 404)
        return rid

    # -- reading ------------------------------------------------------------------------------

    def posting(self, key: str) -> Posting | None:
        """The posting behind ``ams:<id>``."""
        record = self.records().get(key.partition(":")[2])
        return posting_of(record) if record else None

    def _application(self, record: Record | None) -> dict[str, Any] | None:
        """The application started from a referral, as long as its ticket exists (a deleted
        ticket frees the referral again)."""
        started: dict[str, Any] = (record.front.get("application") if record else None) or {}
        entry = self.applications.index().get(str(started.get("ticket") or ""))
        if entry is None:
            return None
        folder = str(entry.get("folder") or "")
        return {
            "issue": int(started["ticket"]),
            "url": entry.get("issue_url") or "",
            "folder": folder,
            "status": "sent" if is_sent_folder(folder) else "draft",
        }

    def item(self, rid: str, records: dict[str, Record] | None = None) -> dict[str, Any]:
        record = (records if records is not None else self.records()).get(rid)
        state = self.state(rid)
        front: dict[str, Any] = record.front if record else {}
        out: dict[str, Any] = {
            "id": rid,
            "state": state_of(record, state),
            "error": state.get("error") or "",
            "uploaded": state.get("uploaded") or "",
            "order": str(front.get("order") or ""),
            "received": str(front.get("received") or ""),
            "reportBy": str(front.get("report_by") or ""),
            "office": front.get("office") or "",
            "advisor": front.get("advisor") or "",
            "reported": str(front.get("reported") or ""),
            "pdfUrl": f"/api/ams/referrals/{rid}/pdf"
            if self.files.resolve(pdf_rel(rid)).is_file()
            else None,
            "posting": None,
            "description": record.body if record else "",
            "apply": front.get("apply") or {},
            "fit": state.get("fit"),
            "assessment": None,
            "application": self._application(record),
        }
        if record:
            posting = posting_of(record)
            out["posting"] = {
                "title": posting.title,
                "company": posting.company,
                "place": posting.place(),
                "salary": posting.salary.model_dump() if posting.salary else None,
                "employment": posting.employment_type,
                "url": posting.url,
            }
        stored: dict[str, Any] = state.get("assessment") or {}
        a: dict[str, Any] = stored.get("assessment") or {}
        if a:  # the recommendation is left out: he applies in any case
            out["assessment"] = {
                "fit": a.get("fit"), "bestProfile": a.get("best_profile"),
                "summary": a.get("summary", ""), "strengths": a.get("strengths", []),
                "gaps": a.get("gaps", []), "redFlags": a.get("red_flags", []),
                "questions": a.get("questions", []), "homeOffice": a.get("home_office", ""),
                "at": stored.get("at"),
            }  # fmt: skip
        return out

    def list(self) -> dict[str, Any]:
        from lifeos.agents.config import load_config

        records = self.records()
        items = [self.item(rid, records) for rid in self.ids()]
        # what still has to be applied to comes first, the nearest deadline on top
        items.sort(key=lambda i: i["received"] or i["uploaded"], reverse=True)
        items.sort(key=lambda i: (i["application"] is not None, i["reportBy"] or "9999"))
        missing = self.applications.missing()
        return {
            "items": items,
            "open": sum(1 for i in items if i["application"] is None and i["state"] != FAILED),
            "configured": not missing,
            "missing": missing,
            # without the agent file the worker reads nothing
            "reader": AGENT in load_config(self.vault).agents,
        }

    def pdf(self, rid: str) -> bytes:
        path = self.files.resolve(pdf_rel(self._checked(rid)))
        if not path.is_file():
            raise AmsError("the PDF of this referral is not in the file store", 404)
        return path.read_bytes()

    # -- writing ------------------------------------------------------------------------------

    def upload(self, data: bytes) -> dict[str, Any]:
        """Keep an uploaded referral letter; the worker reads it. The same file again is the
        referral that is there already."""
        if len(data) > MAX_UPLOAD:
            raise AmsError("the file is too large", 413)
        if not pdf_pages(data):
            raise AmsError("this is not a PDF file", 422)
        rid = hashlib.sha256(data).hexdigest()[:12]
        with self._lock:
            path = self.files.resolve(pdf_rel(rid))
            known = path.is_file() or rid in self.records()
            if not path.is_file():  # also when only the PDF was lost: it is back now
                write_atomic(path, data)
            if not known:
                uploaded = datetime.now(UTC).isoformat(timespec="seconds")
                self.save_state(rid, {"uploaded": uploaded})
        return self.item(rid)

    def retry(self, rid: str) -> dict[str, Any]:
        """Let the worker try a failed referral again."""
        self._checked(rid)
        with self._lock:
            state = self.state(rid)
            for key in ("attempts", "error", "final"):
                state.pop(key, None)
            self.save_state(rid, state)
        return self.item(rid)

    def set_reported(self, rid: str, reported: bool) -> dict[str, Any]:
        """Note that the owner told the office where the application stands."""
        with self._lock:
            record = self.records().get(self._checked(rid))
            if record is None:
                raise AmsError("this referral was not read yet", 409)
            record.front["reported"] = self._today() if reported else None
            self.write_record(record)
        if self.committer:
            word = "reported" if reported else "not reported"
            self.committer([record.rel], f"ams: {word} – {_name(record)}\n")
        return self.item(rid)

    def delete(self, rid: str) -> None:
        """Remove a referral (a wrong upload). Not once an application was started."""
        with self._lock:
            record = self.records().get(self._checked(rid))
            if self._application(record) is not None:
                raise AmsError("an application was started from this referral", 409)
            self.files.resolve(pdf_rel(rid)).unlink(missing_ok=True)
            self.vault.resolve(state_rel(rid)).unlink(missing_ok=True)
            if record is not None:
                self.vault.resolve(record.rel).unlink(missing_ok=True)
        if self.committer and record is not None:
            self.committer([record.rel], f"ams: referral removed – {_name(record)}\n")

    def apply(self, rid: str) -> dict[str, Any]:
        """Start the application: ticket (straight to Active), folder, and the note here."""
        with self._lock:
            record = self.records().get(self._checked(rid))
            if record is None:
                raise AmsError("this referral was not read yet", 409)
            running = self._application(record)
            if running is not None:
                raise AmsError(f"already in application: {running['url']}", 409)
            fit: dict[str, Any] = self.state(rid).get("fit") or {}
            scenario = str(fit.get("scenario") or "") or None
            received = str(record.front.get("received") or "") or None
            try:
                started = self.applications.start(
                    assigned=Assigned(posting_of(record), received, scenario)
                )
            except ApplicationError as exc:
                raise AmsError(str(exc), exc.status) from exc
            record.front["application"] = {
                "ticket": started["issue"],
                "url": started["url"],
                "folder": started["folder"],
                "started": self._today(),
            }
            self.write_record(record)
        if self.committer:
            self.committer([record.rel], f"ams: application started – {_name(record)}\n")
        return started


def _name(record: Record) -> str:
    return record.rel.rsplit("/", 1)[-1].removesuffix(".md")


class AmsReader(AmsStore):
    """The worker side: read the uploaded letters and assess their postings."""

    def __init__(self, vault: Vault, files: FileStore, matcher: Any, fit: Any,
                 commit: Callable[[list[str], str], None] | None = None,
                 timezone: str = "UTC") -> None:  # fmt: skip
        """``matcher``: :class:`lifeos.modules.career.matcher.Matcher`; ``fit``: a
        :class:`lifeos.modules.career.prefilter.FitIndex` that knows the source ``ams``."""
        super().__init__(vault, files)
        self.matcher = matcher
        self.fit = fit
        self.commit = commit
        self.tz = ZoneInfo(timezone)

    def due(self) -> list[tuple[str, str]]:
        """What waits: (id, ``reading`` | ``assessing``), the oldest upload first."""
        records = self.records()
        found = [(rid, state_of(records.get(rid), self.state(rid))) for rid in self.ids()]
        waiting = [(rid, s) for rid, s in found if s in (READING, ASSESSING)]
        return sorted(waiting, key=lambda w: str(self.state(w[0]).get("uploaded") or ""))

    def run(self, llm_for: Callable[[Any], Any], settings: Any) -> list[str]:
        """One round: read every letter that waits, then assess one posting (an assessment
        takes minutes, and the other jobs must not wait for several)."""
        from lifeos.agents.config import load_config
        from lifeos.agents.team import AgentBlocked
        from lifeos.modules.career.matcher import AGENT as MATCHER

        agents = load_config(self.vault).agents
        events: list[str] = []

        def attempt(rid: str, step: str, work: Callable[[], str]) -> bool:
            """One step of one referral; False when the round has to stop."""
            try:
                events.append(work())
            except AgentBlocked as exc:  # the plan's limit: not an attempt, wait for it
                events.append(f"{rid} waits: {exc}")
                return False
            except _Final as exc:
                self._failed(rid, step, str(exc), final=True)
                events.append(f"{rid} failed: {exc}")
            except Exception as exc:  # one bad letter must not stop the round
                log.exception("referral %s: %s failed", rid, step)
                self._failed(rid, step, f"{type(exc).__name__}: {exc}"[:500])
                events.append(f"{rid} failed: {exc}")
            return True

        reads = agents.get(AGENT)
        for rid in [r for r, stage in self.due() if stage == READING] if reads else []:
            llm = llm_for(reads)
            if not attempt(rid, "read", lambda rid=rid, llm=llm: (
                    f"read {rid}: {self.read(rid, reads, llm)}")):  # fmt: skip
                return events
        judges = agents.get(MATCHER)
        waiting = [r for r, stage in self.due() if stage == ASSESSING] if judges else []
        for rid in waiting[:1]:

            def assess(rid: str = rid) -> str:
                self.assess(rid, judges, llm_for(judges), settings)
                return f"assessed {rid}"

            attempt(rid, "assess", assess)
        return events

    def _failed(self, rid: str, step: str, error: str, final: bool = False) -> None:
        state = self.state(rid)
        attempts = state.setdefault("attempts", {})
        attempts[step] = int(attempts.get(step, 0)) + 1
        state |= {"error": error, "final": final}
        self.save_state(rid, state)

    def read(self, rid: str, agent: Any, llm: Any) -> str:
        """Read the letter and write the referral into the vault. Returns its name."""
        data = self.files.resolve(pdf_rel(rid)).read_bytes()
        try:
            extracted = to_markdown("referral.pdf", data)
        except ExtractError as exc:
            raise _Final(str(exc)) from exc
        effort: Any = agent.raw.get("effort") or "low"
        if isinstance(effort, dict):
            effort = cast("dict[str, Any]", effort).get("read", "low")
        # the owner's rules for the reader: the section of the agent file, else all of it
        rules = (agent.section("Rules") or agent.section("Regeln") or agent.body).strip()
        # a scan has no text: the model reads the PDF itself
        prompt = ("The referral letter is attached as a PDF." if extracted.empty
                  else f"<referral>\n{extracted.body.strip()}\n</referral>")  # fmt: skip
        reading, _ = llm.parse(
            READ_SYSTEM.format(agent=rules), prompt, ReferralReading, str(effort),
            documents=[data] if extracted.empty else None,
        )  # fmt: skip
        assert isinstance(reading, ReferralReading)
        if not reading.is_referral or not reading.title.strip():
            raise _Final("this is not a referral letter of the employment service")
        order = reading.order_number.strip()
        if order and any(str(r.front.get("order") or "") == order for r in self.records().values()):
            raise _Final(f"the referral for order {order} was uploaded before")
        received = _day(reading.letter_date) or datetime.now(self.tz).date()
        days = min(max(reading.report_days, 1), 60)
        company = reading.company.strip() or "Unknown company"
        salary = None
        if reading.salary_amount:
            salary = {"amount": reading.salary_amount, "unit": reading.salary_unit}
        front: dict[str, Any] = {
            "id": rid,
            "order": order,
            "received": received.isoformat(),
            "report_by": (received + timedelta(days=days)).isoformat(),
            "office": reading.office.strip(),
            "advisor": reading.advisor.strip(),
            "pdf": pdf_rel(rid),
            "posting": {
                "url": reading.apply_url.strip(),
                "title": reading.title.strip(),
                "company": company,
                "locations": [p.model_dump(exclude_defaults=True) for p in reading.locations],
                "salary": salary,
                "employment_type": reading.employment,
            },
            "apply": {"url": reading.apply_url.strip(), "how": reading.apply_how.strip()},
            "reported": None,
        }
        name = folder_name(received.isoformat(), company, reading.title)
        rel, n = f"{RECORDS_DIR}/{name}.md", 2
        while self.vault.resolve(rel).exists():
            rel, n = f"{RECORDS_DIR}/{name} ({n}).md", n + 1
        record = Record(rel, front, reading.description)
        self.write_record(record)
        state = self.state(rid)
        state.pop("error", None)
        self.save_state(rid, state)
        if self.commit:
            self.commit([rel], f"ams: referral – {company}, {reading.title.strip()}\n")
        return name

    def assess(self, rid: str, agent: Any, llm: Any, settings: Any) -> dict[str, Any]:
        """Assess the posting of a referral like a recommended one. The result is kept with
        the referral, never in the pool."""
        record = self.records()[rid]
        posting = posting_of(record)
        fit, _ = self.fit.judge(posting, {}, *self.fit.scorer())
        judged = self.matcher.judge(posting, fit, self.matcher.configured(agent), llm,
                                    settings, kind="assigned",
                                    note=ASSESS_NOTE)  # fmt: skip
        state = self.state(rid)
        state.pop("error", None)
        state |= {"fit": asdict(fit), "assessment": judged}
        self.save_state(rid, state)
        return judged


def _day(text: str) -> date | None:
    with contextlib.suppress(ValueError):
        return date.fromisoformat(text.strip()[:10])
    return None
