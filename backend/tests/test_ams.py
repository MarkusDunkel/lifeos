"""Referrals of the employment service: upload, reading, assessment, the application, and
that nothing of it reaches the pool or the learning."""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from test_application_circle import Script, World, letter
from test_application_writer import EMPTY_NOTES, FOLDER
from test_application_writer import vault as writer_vault  # noqa: F401 - the writer's vault
from test_applications_board import FakeGitHub
from test_applications_render import draft
from test_career_matcher import AGENT_FILE, verdict
from test_career_prefilter import DATA, OVERVIEW, PERSONAL, QA

from lifeos.agents.llm import LlmSettings, Usage
from lifeos.agents.team import AgentBlocked
from lifeos.core.db import Database
from lifeos.core.files import FileStore
from lifeos.core.vault import Vault
from lifeos.modules.ams.model import Place, ReferralReading
from lifeos.modules.ams.router import build_router
from lifeos.modules.ams.service import (
    AGENT,
    ASSESSING,
    FAILED,
    READING,
    READY,
    RECORDS_DIR,
    AmsError,
    AmsReader,
    AmsService,
    assigned_assessment,
)
from lifeos.modules.applications.board import ACTIVE, setup_board
from lifeos.modules.applications.circle_parts import Assignment, Brief
from lifeos.modules.applications.master import MasterUpdate
from lifeos.modules.applications.model import Draft, resolve_cv
from lifeos.modules.applications.profile import (
    ASSIGNED_DIR,
    ASSIGNED_STAGES,
    DRAFTS_DIR,
    LESSONS_FILE,
    MASTER_FILE,
    PERSONAL_FILE,
    is_application_folder,
    is_assigned_folder,
    is_sent_folder,
    load_profile,
    stage_dirs,
)
from lifeos.modules.applications.service import (
    INDEX_FILE,
    ApplicationError,
    Applications,
)
from lifeos.modules.applications.writer import CvPart, FeedbackItem
from lifeos.modules.career.designer import past_applications
from lifeos.modules.career.matcher import Matcher
from lifeos.modules.career.prefilter import FitIndex
from lifeos.modules.career.profiles import OVERVIEW_FILE, PROFILES_DIR
from lifeos.modules.jobsearch.decisions import DECISIONS_FILE
from lifeos.modules.jobsearch.model import Posting, is_assigned
from lifeos.modules.jobsearch.router import build_router as jobs_router
from lifeos.modules.jobsearch.source import PushedSource
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.room.applications import ApplicationRoom
from lifeos.modules.room.service import Room
from lifeos.modules.room.store import RoomStore
from lifeos.modules.sent.service import SENT_FILE, read_records

READER_FILE = f"---\nname: {AGENT}\ntitle: Referral reader\nrunner: job\n---\n\nRead with care.\n"
LETTER = """Employment Service Example Town

Example Town, 3 March 2026
Order number: 1234567

Dear applicant, we are pleased to pass this vacancy on to you. Please report back
within 8 days.

A. Example

1 Senior Data Engineer (all genders)
Place: Graz
You build data pipelines with SQL and Python for Example Data GmbH.
The minimum salary is 4,500 EUR gross per month.
"""


def blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.fixture(scope="module")
def letter_pdf(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    """A referral letter with a text layer (invented)."""
    import typst

    source = tmp_path_factory.mktemp("letter") / "letter.typ"
    source.write_text('#set page(paper: "a4")\n' + LETTER.replace("\n", " \\\n"), encoding="utf-8")
    return typst.compile(str(source))


def reading(**changes: Any) -> ReferralReading:
    fields: dict[str, Any] = {
        "is_referral": True, "order_number": "1234567", "letter_date": "2026-03-03",
        "office": "Employment Service Example Town", "advisor": "A. Example",
        "company": "Example Data GmbH", "title": "Senior Data Engineer (all genders)",
        "locations": [Place(city="Graz", region="Steiermark")], "salary_amount": 4500.0,
        "employment": ["full-time"], "apply_url": "https://example.org/jobs/1",
        "apply_how": "Via the web form, with CV and certificates.",
        "description": "## Your role\n\n- Data pipelines with SQL and Python",
    }  # fmt: skip
    return ReferralReading(**(fields | changes))


class FakeLlm:
    """Answers from a list; remembers what it was asked."""

    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.calls: list[dict[str, Any]] = []

    def research(self, system: str, prompt: str, max_searches: int, effort: str):
        return "Example Data GmbH, 200 people.", Usage(0.01, 1)

    def parse(self, system: str, prompt: str, schema: type, effort: str, images=None,
              documents=None):  # fmt: skip
        self.calls.append({"schema": schema.__name__, "system": system, "prompt": prompt,
                           "documents": documents})  # fmt: skip
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, Usage(0.02, 0)


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    root = tmp_path / "vault"
    for rel, text in {
        f"{PROFILES_DIR}/data/Profile.md": DATA,
        f"{PROFILES_DIR}/qa/Profile.md": QA,
        OVERVIEW_FILE: OVERVIEW,
        PERSONAL_FILE: PERSONAL,
        MASTER_FILE: "positions: []\n",
        "agents/job-matcher.md": AGENT_FILE,
        f"agents/{AGENT}.md": READER_FILE,
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return Vault.open(root)


@pytest.fixture
def files(tmp_path: Path) -> FileStore:
    return FileStore.open(tmp_path / "files")


@pytest.fixture
def gh() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def apps(vault: Vault, gh: FakeGitHub) -> Applications:
    board = setup_board(gh, "me/board", None)
    return Applications(vault, JobStore(vault), lambda: gh, "me/board", board,
                        timezone="Europe/Vienna")  # fmt: skip


@pytest.fixture
def service(vault: Vault, files: FileStore, apps: Applications) -> AmsService:
    return AmsService(vault, files, apps, timezone="Europe/Vienna")


def reader(vault: Vault, files: FileStore) -> AmsReader:
    store = JobStore(vault)
    fit = FitIndex(vault, store, [PushedSource("ams", "AMS", steps=("skills_from_text",))])
    return AmsReader(vault, files, Matcher(vault, store, fit, "Europe/Vienna"), fit)


def run(vault: Vault, files: FileStore, llm: FakeLlm) -> list[str]:
    return reader(vault, files).run(lambda agent: llm, LlmSettings())


def ready(service: AmsService, pdf: bytes) -> str:
    """Upload a letter, let the worker read and assess it; returns the id."""
    rid = service.upload(pdf)["id"]
    events = run(service.vault, service.files, FakeLlm([reading(), verdict("no", 35)]))
    assert events == [f"read {rid}: 2026-03-03 Example Data GmbH – Senior Data Engineer",
                      f"assessed {rid}"]  # fmt: skip
    return rid


# -- kept apart -----------------------------------------------------------------------------


def test_the_pool_refuses_assigned_postings(vault: Vault) -> None:
    store = JobStore(vault)
    assigned = Posting(source="ams", id="abc", url="", title="Data Engineer")
    assert is_assigned("ams:abc") and is_assigned("ams") and not is_assigned("devjobs:abc")
    with pytest.raises(ValueError, match="never enter the pool"):
        store.add([assigned])
    with pytest.raises(ValueError, match="never enter the pool"):
        store.apply_listing("ams", {"abc": None})
    app = FastAPI()
    app.include_router(jobs_router(store, "UTC"))
    client = TestClient(app)
    assert client.post("/api/jobsearch/postings/ams/abc/decision",
                       json={"decision": "yes"}).status_code == 400  # fmt: skip


def test_assigned_applications_have_a_tree_of_their_own() -> None:
    folder = f"{ASSIGNED_DIR}/Drafts/2026-03-03 Example – Tester"
    assert is_application_folder(folder) and is_assigned_folder(folder)
    assert stage_dirs(folder) == ASSIGNED_STAGES and not is_sent_folder(folder)
    assert is_sent_folder(f"{ASSIGNED_DIR}/Sent/x") and not is_assigned_folder(f"{DRAFTS_DIR}/x")
    assert not is_application_folder(ASSIGNED_DIR) and not is_application_folder(f"{folder}/x")


# -- upload ---------------------------------------------------------------------------------


def test_an_upload_is_kept_and_waits_for_the_worker(service: AmsService) -> None:
    item = service.upload(blank_pdf())
    assert item["state"] == READING and item["posting"] is None
    assert service.pdf(item["id"]) == blank_pdf()
    assert item["pdfUrl"] == f"/api/ams/referrals/{item['id']}/pdf"
    assert service.upload(blank_pdf())["id"] == item["id"]  # the same file: the same referral
    listed = service.list()
    assert [i["id"] for i in listed["items"]] == [item["id"]]
    assert listed["open"] == 1 and listed["reader"] and listed["configured"]


def test_only_pdfs_are_taken(service: AmsService) -> None:
    with pytest.raises(AmsError, match="not a PDF") as err:
        service.upload(b"hello")
    assert err.value.status == 422
    with pytest.raises(AmsError, match="not found"):
        service.pdf("0" * 12)
    with pytest.raises(AmsError, match="not found"):
        service.pdf("../x")


def test_a_wrong_upload_can_be_removed(service: AmsService) -> None:
    rid = service.upload(blank_pdf())["id"]
    service.delete(rid)
    assert service.list()["items"] == []


# -- reading --------------------------------------------------------------------------------


def test_the_worker_reads_the_letter_into_the_vault(service: AmsService, letter_pdf: bytes) -> None:
    rid = service.upload(letter_pdf)["id"]
    llm = FakeLlm([reading(), AgentBlocked("the plan's limit is reached")])
    events = run(service.vault, service.files, llm)
    assert events[1] == f"{rid} waits: the plan's limit is reached"  # not an attempt
    asked = llm.calls[0]
    assert "Order number: 1234567" in asked["prompt"] and asked["documents"] is None
    assert "Read with care." in asked["system"]

    name = "2026-03-03 Example Data GmbH – Senior Data Engineer"
    text = service.vault.resolve(f"{RECORDS_DIR}/{name}.md").read_text(encoding="utf-8")
    assert "order: '1234567'" in text and "## Your role" in text
    item = service.item(rid)
    assert item["state"] == ASSESSING and item["error"] == ""
    assert (item["received"], item["reportBy"]) == ("2026-03-03", "2026-03-11")
    assert item["posting"] == {
        "title": "Senior Data Engineer (all genders)", "company": "Example Data GmbH",
        "place": "Graz", "salary": {"amount": 4500.0, "unit": "MONTH", "currency": "EUR"},
        "employment": ["full-time"], "url": "https://example.org/jobs/1",
    }  # fmt: skip
    assert item["apply"]["how"].startswith("Via the web form")


def test_a_scan_is_read_by_the_model_itself(service: AmsService) -> None:
    service.upload(blank_pdf())
    llm = FakeLlm([reading(), verdict()])
    run(service.vault, service.files, llm)
    assert llm.calls[0]["documents"] == [blank_pdf()]


def test_what_is_no_referral_fails_for_good(service: AmsService) -> None:
    rid = service.upload(blank_pdf())["id"]
    events = run(service.vault, service.files, FakeLlm([reading(is_referral=False)]))
    assert events == [f"{rid} failed: this is not a referral letter of the employment service"]
    assert service.item(rid)["state"] == FAILED
    assert reader(service.vault, service.files).due() == []
    assert service.list()["open"] == 0
    assert service.retry(rid)["state"] == READING  # the owner may let it try again


def test_the_same_order_is_not_taken_twice(service: AmsService, letter_pdf: bytes) -> None:
    ready(service, letter_pdf)
    second = service.upload(blank_pdf())["id"]  # the same letter, scanned
    run(service.vault, service.files, FakeLlm([reading()]))
    item = service.item(second)
    assert item["state"] == FAILED and "order 1234567 was uploaded before" in item["error"]


def test_a_broken_reading_is_tried_three_times(service: AmsService) -> None:
    rid = service.upload(blank_pdf())["id"]
    for _ in range(3):
        assert service.item(rid)["state"] == READING
        run(service.vault, service.files, FakeLlm([RuntimeError("the answer was cut off")]))
    item = service.item(rid)
    assert item["state"] == FAILED and "cut off" in item["error"]


# -- assessment -----------------------------------------------------------------------------


def test_the_posting_is_assessed_like_a_recommended_one(
    service: AmsService, letter_pdf: bytes
) -> None:
    rid = service.upload(letter_pdf)["id"]
    llm = FakeLlm([reading(), verdict("no", 35)])
    run(service.vault, service.files, llm)
    asked = llm.calls[1]
    assert asked["schema"] == "Assessment" and "Title: Senior Data Engineer" in asked["prompt"]
    assert "he applies in any case" in asked["prompt"]  # the question is not whether to apply
    item = service.item(rid)
    assert item["state"] == READY
    assert item["assessment"]["strengths"] == ["SQL"] and item["assessment"]["gaps"] == ["Spark"]
    assert item["assessment"]["fit"] == 35 and "recommendation" not in item["assessment"]
    assert item["fit"]["profile"] == "data"
    assert assigned_assessment(service.vault, f"ams:{rid}")["summary"] == "Solid data role."
    assert assigned_assessment(service.vault, "devjobs:a1") is None


# -- the application ------------------------------------------------------------------------


def test_apply_now_starts_the_application_in_active(
    service: AmsService, gh: FakeGitHub, letter_pdf: bytes
) -> None:
    rid = ready(service, letter_pdf)
    started = service.apply(rid)
    folder = started["folder"]
    assert folder.startswith(f"{ASSIGNED_DIR}/Drafts/")  # named after the day it was started
    assert folder.endswith(" Example Data GmbH – Senior Data Engineer")
    assert started["active"] and gh.items["PI1"]["values"]["Status"] == ACTIVE
    assert "Assigned by the employment service (AMS)" in gh.issues["I1"]["body"]
    vault = service.vault
    assert "## Your role" in vault.resolve(f"{folder}/Posting.md").read_text(encoding="utf-8")
    summary = vault.resolve(f"{folder}/Application.md").read_text(encoding="utf-8")
    assert f"posting: ams:{rid}" in summary and "assigned: ams" in summary
    entry = json.loads(vault.resolve(INDEX_FILE).read_text(encoding="utf-8"))["1"]
    assert entry["posting"] == f"ams:{rid}" and entry["assigned"] == "ams"

    item = service.item(rid)
    assert item["application"] == {"issue": 1, "url": "https://example.org/i/1",
                                   "folder": folder, "status": "draft"}  # fmt: skip
    assert service.list()["open"] == 0
    with pytest.raises(AmsError, match="already in application") as err:
        service.apply(rid)
    assert err.value.status == 409
    with pytest.raises(AmsError, match="application was started"):
        service.delete(rid)
    with pytest.raises(ApplicationError, match="started from its referral"):
        service.applications.start(f"ams:{rid}")


def test_the_ticket_is_moved_last_and_a_refusal_is_said(
    service: AmsService, gh: FakeGitHub, letter_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lifeos.connectors.github.client import GitHubError

    rid = ready(service, letter_pdf)
    seen: list[bool] = []
    plain = gh.set_field

    def set_field(project: str, item: str, field: Any, value: Any) -> None:
        if value == ACTIVE:  # the folder and the index are there when the writer may start
            seen.append("1" in service.applications.index())
            raise GitHubError("the board says no")
        plain(project, item, field, value)

    monkeypatch.setattr(gh, "set_field", set_field)
    started = service.apply(rid)
    assert seen == [True] and started["active"] is False
    assert service.item(rid)["application"]["issue"] == 1  # the application exists all the same


def test_a_deleted_ticket_frees_the_referral(service: AmsService, letter_pdf: bytes) -> None:
    rid = ready(service, letter_pdf)
    folder = service.apply(rid)["folder"]
    assert service.applications.forget(1, "was deleted on GitHub")
    assert service.item(rid)["application"] is None and service.list()["open"] == 1
    name = folder.rsplit("/", 1)[-1]
    assert service.vault.resolve(f"{ASSIGNED_DIR}/Archive/{name}/Application.md").is_file()
    assert service.apply(rid)["issue"] == 2


def test_a_lost_snapshot_is_written_again(service: AmsService, letter_pdf: bytes) -> None:
    rid = ready(service, letter_pdf)
    folder = service.apply(rid)["folder"]
    service.vault.resolve(f"{folder}/Posting.md").unlink()
    assert service.applications.resnapshot(1) == "snapshot written again"
    assert "## Your role" in service.vault.resolve(f"{folder}/Posting.md").read_text("utf-8")


def test_reporting_back_is_noted(service: AmsService, letter_pdf: bytes) -> None:
    rid = ready(service, letter_pdf)
    assert service.item(rid)["reported"] == ""
    assert len(service.set_reported(rid, True)["reported"]) == 10  # the day
    assert service.set_reported(rid, False)["reported"] == ""


# -- nothing is learned ---------------------------------------------------------------------


def test_nothing_reaches_the_pool_or_the_learning(
    service: AmsService, files: FileStore, letter_pdf: bytes
) -> None:
    vault = service.vault
    store = JobStore(vault)
    rid = ready(service, letter_pdf)
    folder = service.apply(rid)["folder"]

    conn = store.db.connect()
    for table in ("job_postings", "job_assessments", "job_trace", "job_findings"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0  # noqa: S608
    assert not vault.resolve(DECISIONS_FILE).exists()
    matcher = Matcher(vault, store, FitIndex(vault, store), "Europe/Vienna")
    assert matcher.load() == {}
    app = FastAPI()
    app.include_router(jobs_router(store, "UTC", matcher=matcher))
    client = TestClient(app)
    cards = client.get("/api/jobsearch/recommendations").json()
    assert all(cards[group] == [] for group in ("open", "yes", "picked", "no"))
    assert client.get("/api/jobsearch/postings").json()["total"] == 0
    assert past_applications(SimpleNamespace(vault=vault)) == "(none)"  # type: ignore[arg-type]

    # sent: it moves within its own tree, the download finds it, and no learning becomes due
    apps = service.applications
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=True)
    rooms = ApplicationRoom(room, vault, files, apps)
    rooms.started(1, apps.index()["1"])
    moved = apps._to_sent(1, folder)  # noqa: SLF001
    sent = apps.index()["1"]["folder"]
    assert sent.startswith(f"{ASSIGNED_DIR}/Sent/") and folder in moved
    vault.resolve(f"{sent}/{SENT_FILE}").write_text("sent: 2026-03-05\n", encoding="utf-8")
    assert [r["folder"] for r in read_records(vault)] == [sent]
    assert service.item(rid)["application"]["status"] == "sent"
    assert rooms.learn_due(1) is None and room.learning_due() == []
    assert past_applications(SimpleNamespace(vault=vault)) == "(none)"  # type: ignore[arg-type]


def assigned_world(vault: Vault, tmp_path: Path) -> tuple[World, str, str]:
    """The writer's test application, moved into the tree of the assigned ones."""
    assigned = FOLDER.replace(DRAFTS_DIR, ASSIGNED_STAGES[0])
    vault.resolve(assigned).parent.mkdir(parents=True)
    shutil.move(str(vault.resolve(FOLDER)), str(vault.resolve(assigned)))
    index = {"1": {"folder": assigned, "title": "Data Engineer", "company": "Beispiel AG"}}
    vault.resolve(INDEX_FILE).write_text(json.dumps(index), encoding="utf-8")
    master = vault.resolve(MASTER_FILE).read_text(encoding="utf-8")
    return World(vault, tmp_path), assigned, master


LESSON = "Never name a salary unless the posting asks for it."
KAFKA = MasterUpdate(comment=1, op="add_bullet", entry="acme", bullet="acme-kafka",
                     text="Streaming mit Kafka")  # fmt: skip


def read_as(keep: bool) -> FeedbackItem:
    return FeedbackItem(number=1, comment="never a salary; Kafka", applied=True, general=True,
                        understood="holds from now on", lesson=LESSON, keep=keep)  # fmt: skip


def cv_with(bullet: str, keep: bool) -> CvPart:
    return CvPart(language="de", cv=draft(bullet=bullet).cv, notes=EMPTY_NOTES,
                  feedback=[read_as(keep)], master_updates=[KAFKA])  # fmt: skip


def test_the_writer_keeps_nothing_of_an_assigned_application_unasked(
    writer_vault: Vault,  # noqa: F811
    tmp_path: Path,
) -> None:
    vault = writer_vault
    world, assigned, master = assigned_world(vault, tmp_path)
    world.gh.add_comment("I1", "In general: never name a salary. I did Kafka streaming.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="a rule")])
    # the first CV relies on the new bullet: the check runs against the master as it will be
    # written, without the fact, and sends the writer back before anything reaches the owner
    llm = Script(Brief=[brief], CvPart=[cv_with("acme-kafka", False), cv_with("acme-sql", False)],
                 WriterLetter=[letter(feedback=[read_as(False)])])  # fmt: skip
    world.run(llm)
    assert world.last.outcome == "passed"
    assert "unknown bullet id 'acme-kafka'" in llm.prompts("CvPart")[1]
    assert vault.resolve(f"{assigned}/Cover-Letter.md").is_file()
    assert not vault.resolve(LESSONS_FILE).exists()
    assert vault.resolve(MASTER_FILE).read_text(encoding="utf-8") == master
    report = world.gh.comments[-1][1]
    assert "Kept only what the owner asked to keep" in report
    assert "Noted for every future application" not in report
    told = llm.prompts("WriterLetter")[0]
    assert "<assignment>" in told and "never write anything that aims at not being hired" in told
    # what the owner reads is made from the files as they lie in the vault
    shown = json.loads(vault.resolve(f"{assigned}/draft.json").read_text(encoding="utf-8"))
    resolve_cv(Draft.model_validate(shown).cv, load_profile(vault).master)


def test_the_writer_keeps_what_the_owner_asks_to_keep(
    writer_vault: Vault,  # noqa: F811
    tmp_path: Path,
) -> None:
    vault = writer_vault
    world, assigned, _ = assigned_world(vault, tmp_path)
    world.gh.add_comment("I1", "Keep this for good, AMS or not: no salary. I did Kafka.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="a rule")])
    llm = Script(Brief=[brief], CvPart=[cv_with("acme-kafka", True)],
                 WriterLetter=[letter(feedback=[read_as(True)])])  # fmt: skip
    world.run(llm)
    assert world.last.outcome == "passed"
    assert "acme-kafka" in vault.resolve(MASTER_FILE).read_text(encoding="utf-8")
    assert LESSON in vault.resolve(LESSONS_FILE).read_text(encoding="utf-8")
    assert "Kept only what the owner asked to keep" not in world.gh.comments[-1][1]
    # the PDFs of the review page resolve against the written master
    shown = json.loads(vault.resolve(f"{assigned}/draft.json").read_text(encoding="utf-8"))
    resolve_cv(Draft.model_validate(shown).cv, load_profile(vault).master)


# -- the API --------------------------------------------------------------------------------


def test_the_api(service: AmsService, letter_pdf: bytes) -> None:
    app = FastAPI()
    app.include_router(build_router(service))

    @app.exception_handler(AmsError)
    async def _ams(_: Any, exc: AmsError) -> Any:
        from fastapi.responses import JSONResponse

        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    client = TestClient(app)
    assert client.get("/api/ams/referrals").json()["items"] == []
    assert client.put("/api/ams/referrals", content=b"no pdf").status_code == 422
    rid = client.put("/api/ams/referrals", content=letter_pdf).json()["id"]
    shown = client.get(f"/api/ams/referrals/{rid}/pdf")
    assert shown.content == letter_pdf and shown.headers["content-type"] == "application/pdf"
    assert client.post(f"/api/ams/referrals/{rid}/apply").status_code == 409  # not read yet
    run(service.vault, service.files, FakeLlm([reading(), verdict()]))
    assert client.put(f"/api/ams/referrals/{rid}/reported", json={"reported": True}).json()[
        "reported"
    ]
    assert client.post(f"/api/ams/referrals/{rid}/apply").json()["issue"] == 1
    assert client.delete(f"/api/ams/referrals/{rid}").status_code == 409
    assert client.post("/api/ams/referrals/nope/retry").status_code == 404


def test_a_run_keeps_what_others_wrote_to_the_master_meanwhile(
    writer_vault: Vault,  # noqa: F811
    tmp_path: Path,
) -> None:
    """The master is read at the start of a run; its updates go onto the file as it lies at
    the end, so a change made meanwhile (another run, a session) is not overwritten."""
    vault = writer_vault
    world, _, _ = assigned_world(vault, tmp_path)
    world.gh.add_comment("I1", "Keep this for good: I did Kafka.")
    brief = Brief(assignments=[Assignment(number=1, agent="writer", why="a fact")])
    master = vault.resolve(MASTER_FILE)

    class Meanwhile(Script):
        def parse(self, system: str, prompt: str, schema: type, effort: str, images=None):
            if schema.__name__ == "WriterLetter" and "acme-meanwhile" not in master.read_text(
                encoding="utf-8"
            ):
                text = master.read_text(encoding="utf-8").replace(
                    "    bullets:\n",
                    "    bullets:\n      - id: acme-meanwhile\n        text: Written meanwhile\n",
                    1,
                )
                master.write_text(text, encoding="utf-8")
            return super().parse(system, prompt, schema, effort, images)

    llm = Meanwhile(Brief=[brief], CvPart=[cv_with("acme-kafka", True)],
                    WriterLetter=[letter(feedback=[read_as(True)])])  # fmt: skip
    world.run(llm)
    assert world.last.outcome == "passed"
    text = master.read_text(encoding="utf-8")
    assert "acme-meanwhile" in text and "acme-kafka" in text
