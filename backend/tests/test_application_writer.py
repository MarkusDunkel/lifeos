from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_agents import APPS, FakeGit, FakeGitHub, mirrored, team
from test_applications_render import MASTER, PERSONAL, draft

from lifeos.agents import comments
from lifeos.core.vault import Vault
from lifeos.modules.applications.model import ChosenBullet
from lifeos.modules.applications.profile import (
    GUIDE_FILE,
    LESSONS_FILE,
    MASTER_FILE,
    PERSONAL_FILE,
)
from lifeos.modules.applications.service import INDEX_FILE
from lifeos.modules.applications.writer import (
    Check,
    CvPart,
    FeedbackItem,
    LetterPart,
    Notes,
    Review,
    Usage,
    WriterOutput,
    make_application_writer,
    usage_usd,
)

EMPTY_NOTES = Notes(decisions=[], uncertain=[], please_check=[])
NAME = "2026-01-01 Beispiel AG – Data Engineer"
FOLDER = f"ready/knowledge/Career/Applications/Drafts/{NAME}"
SENT = f"ready/knowledge/Career/Applications/Sent/{NAME}"  # where it lies once sent
WRITER = """---
name: writer
title: Writer
runner: workflow
workflow: application-writer
board: apps
max_searches: 3
max_revisions: 2
budget_eur: 5
files: {letter: Letter.pdf, cv: Resume.pdf}
---

## Workflow

1. Research, write, review.

## Review checklist

1. Facts from the master CV?
2. Concrete company reference?
"""


class FakeLlm:
    """Scripted model: research text, then writer outputs and reviews in order."""

    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[str, str, str]] = []  # (kind, system, prompt)
        self.images: list[list[bytes]] = []  # per parse call

    def research(self, system, prompt, max_searches, effort):
        self.calls.append(("research", system, prompt))
        return "Beispiel AG builds data platforms.\n\nSources: https://example.org", Usage(0.05, 2)

    def parse(self, system, prompt, schema, effort, images=None):
        self.calls.append((schema.__name__, system, prompt))
        self.images.append(images or [])
        if schema is LetterPart:  # the letter of the scripted output the CV came from
            whole = self.last
            return LetterPart(letter=whole.draft.letter, notes=EMPTY_NOTES), Usage(0.05, 0)
        out = self.outputs.pop(0)
        if schema is CvPart:  # scripted as a whole draft: the CV call returns its CV part
            assert isinstance(out, WriterOutput), (schema, out)
            self.last = out
            part = CvPart(language=out.draft.language, cv=out.draft.cv, notes=out.notes,
                          feedback=out.feedback, master_updates=out.master_updates)  # fmt: skip
            return part, Usage(0.05, 0)
        assert isinstance(out, schema), (schema, out)
        return out, Usage(0.10, 0)


def output(bullet: str = "acme-sql", feedback: list | None = None) -> WriterOutput:
    return WriterOutput(
        draft=draft(bullet=bullet),
        notes=Notes(decisions=["SQL betont"], uncertain=["Ansprechperson geraten"],
                    please_check=["Gehalt weggelassen"]),
        feedback=feedback or [],
    )  # fmt: skip


def review(*failed: int, fixes: list[str] | None = None) -> Review:
    return Review(
        checks=[Check(number=n, passed=n not in failed, reason="") for n in (1, 2)],
        fixes=fixes or [],
    )


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    root = tmp_path / "vault"
    files = {
        "boards/apps.md": APPS.replace("agent: writer", "agent: writer"),
        "agents/writer.md": WRITER,
        PERSONAL_FILE: PERSONAL,
        MASTER_FILE: MASTER,
        GUIDE_FILE: "# Guide\n\n- Write concretely.\n",
        f"{FOLDER}/Posting.md": "# Data Engineer – Beispiel AG\n\nWe need SQL.\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    index = {"1": {"folder": FOLDER, "title": "Data Engineer", "company": "Beispiel AG"}}
    (root / INDEX_FILE).parent.mkdir(parents=True, exist_ok=True)
    (root / INDEX_FILE).write_text(json.dumps(index), encoding="utf-8")
    return Vault.open(root)


class CommentingGitHub(FakeGitHub):
    def issue_comments(self, issue_id: str) -> list[dict[str, Any]]:
        mine = [body for subject, body in self.comments if subject == issue_id]
        return [{"id": str(i), "body": body, "createdAt": ""} for i, body in enumerate(mine)]


@pytest.fixture
def gh() -> CommentingGitHub:
    fake = CommentingGitHub()
    fake.add_project(4, ["New", "Active", "In Review"])
    fake.add_project(3, ["Todo"])
    return fake


def run(gh, vault, llm) -> list[str]:
    workflow = make_application_writer(llm_factory=lambda agent: llm)
    return team(gh, vault, "apps", {"application-writer": workflow}, git=FakeGit()).poll()


def test_writes_documents_and_reports(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review()])
    events = run(gh, vault, llm)

    assert events == ["#1 writer: done – Beispiel AG"]
    assert gh.values(item) == {"Status": "In Review"}
    assert [c[0] for c in llm.calls] == ["research", "CvPart", "LetterPart", "Review"]
    kind, system, prompt = llm.calls[1]
    assert "<master_cv>" in system and "acme-sql" in system and "Write concretely." in system
    assert "<posting>" in prompt and "We need SQL." in prompt
    assert "Beispiel AG builds data platforms." in prompt  # research goes to the writer
    assert "<owner_feedback>" not in prompt

    folder = vault.resolve(FOLDER)
    assert not (folder / "Letter.pdf").exists() and not (folder / "Resume.pdf").exists()
    assert (folder / "Cover-Letter.md").is_file() and (folder / "CV.md").is_file()
    assert json.loads((folder / "draft.json").read_text(encoding="utf-8"))["letter"]
    assert "data platforms" in (folder / "Research.md").read_text(encoding="utf-8")

    report = gh.comments[-1][1]
    assert "SQL betont" in report and "Ansprechperson geraten" in report
    assert "Gehalt weggelassen" in report and "2 of 2 checks passed" in report
    assert "https://github.com/someone/vault/blob/main/" in report and "Cover-Letter.md" in report
    assert "0.25 €" not in report  # cost is in the footer, in EUR
    assert "0.23 €" in report  # (0.05 + 0.10 + 0.10) USD × 0.9


def test_review_findings_lead_to_a_revision(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review(2, fixes=["Firmenbezug konkretisieren"]), output(), review()])
    run(gh, vault, llm)
    # a fix in the CV: only the CV is written again
    assert [c[0] for c in llm.calls] == ["research", "CvPart", "LetterPart", "Review", "CvPart",
                                         "Review"]  # fmt: skip
    assert "Firmenbezug konkretisieren" in llm.calls[4][2]
    report = gh.comments[-1][1]
    assert "Firmenbezug konkretisieren" in report and "2 of 2 checks passed" in report


def test_invented_bullet_is_caught_before_review(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    bad = output()
    bad.draft.cv.positions[0].bullets.append(ChosenBullet(base="made-up", text="Erfunden"))
    llm = FakeLlm([bad, output(), review()])
    run(gh, vault, llm)
    assert [c[0] for c in llm.calls] == ["research", "CvPart", "LetterPart", "CvPart", "Review"]
    assert "made-up" in llm.calls[3][2]


def test_still_invalid_after_revisions_blocks(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    bad = output()
    bad.draft.cv.positions[0].bullets.append(ChosenBullet(base="made-up", text="Erfunden"))
    llm = FakeLlm([bad, bad, bad])
    assert "error" in run(gh, vault, llm)[0]
    assert gh.values(item)["AI"] == "blocked"
    assert "made-up" in gh.comments[-1][1]


def test_a_revision_that_breaks_the_checks_keeps_the_last_reviewed_draft(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    bad = output()
    bad.draft.cv.positions[0].title = "Translated Title"
    llm = FakeLlm([output(), review(2, fixes=["Firmenbezug konkretisieren"]), bad, bad])
    events = run(gh, vault, llm)
    assert events == ["#1 writer: done – Beispiel AG"]
    assert gh.values(item) == {"Status": "In Review"}
    report = gh.comments[-1][1]
    assert "1 of 2 checks passed" in report and "Firmenbezug konkretisieren" in report
    assert "Translated Title" in report and "never a translation" in report
    kept = json.loads(vault.resolve(f"{FOLDER}/draft.json").read_text(encoding="utf-8"))
    assert kept["cv"]["positions"][0]["title"] != "Translated Title"


def test_revision_uses_owner_feedback_and_updates_the_research(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    gh.add_comment("I1", "Bitte die Einleitung kürzer und die Adresse recherchieren.")
    gh.values(item)["Status"] = "Active"
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    assert [c[0] for c in llm.calls] == ["research", "CvPart", "LetterPart", "Review"]
    _, research_system, research_prompt = llm.calls[0]
    assert "update the research notes" in research_system
    assert "<research>" in research_prompt and "data platforms" in research_prompt  # so far
    assert "Adresse recherchieren" in research_prompt  # the owner's comments steer it
    prompt = llm.calls[1][2]
    assert "<owner_feedback>" in prompt and "Einleitung kürzer" in prompt
    assert "<previous_draft>" in prompt and "What nobody commented on may change" in prompt
    assert "Übernommen" not in prompt and comments.marker("writer") not in prompt
    review_prompt = llm.calls[3][2]
    assert "<previous_draft>" in review_prompt  # the reviewer checks what stayed
    assert llm.images[2] and llm.images[2][0][1:4] == b"PNG"  # and sees the pages


def test_feedback_is_reported_as_read_and_general_points_become_lessons(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    gh.add_comment("I1", "Einleitung kürzer.")
    gh.add_comment("I1", "Und generell: nie das Gehalt nennen.")
    gh.values(item)["Status"] = "Active"
    lesson = "Nie ein Gehalt nennen, außer das Inserat verlangt es."
    read = [
        FeedbackItem(number=1, comment="Einleitung kürzer", applied=True, understood="Gekürzt.",
                     general=False),
        FeedbackItem(number=2, comment="nie das Gehalt nennen", applied=True,
                     understood="Gilt künftig immer.", general=True, lesson=lesson,
                         keep=True),
    ]  # fmt: skip
    llm = FakeLlm([output(feedback=read), review()])
    run(gh, vault, llm)
    assert "Comment 1:\nEinleitung kürzer." in llm.calls[1][2]
    report = gh.comments[-1][1]
    assert "“Einleitung kürzer” → for this ticket: Gekürzt." in report
    assert "“nie das Gehalt nennen” → general: Gilt künftig immer." in report
    # the lesson goes to the lessons file, with where it comes from, and the report names it
    assert f"**Noted for every future application** (`{LESSONS_FILE}`)\n- {lesson}" in report
    lessons = vault.resolve(LESSONS_FILE).read_text(encoding="utf-8")
    assert "## Neu, noch nicht eingeordnet\n\n" in lessons
    assert f"- {lesson} (Herkunft: someone/board#1 · " in lessons
    assert "Einleitung" not in lessons  # only what holds beyond this application
    # no proposal ticket for the assistant any more
    assert [i["title"] for i in gh.issues.values()] == ["Beispiel AG – Data Engineer"]
    assert "Proposals in the inbox" not in report
    # what the owner wrote on the ticket is kept next to the documents
    said = vault.resolve(f"{FOLDER}/Comments.md").read_text(encoding="utf-8")
    assert "## On the ticket\n\n1. Einleitung kürzer.\n2. Und generell: nie das Gehalt" in said

    # the next run reads the lesson with the knowledge and does not note it a second time
    gh.add_comment("I1", "Schluss kürzer.")
    gh.values(item)["Status"] = "Active"
    again = FakeLlm([output(feedback=read), review()])
    run(gh, vault, again)
    assert lesson in again.calls[1][1] and lesson in again.calls[2][1]
    assert vault.resolve(LESSONS_FILE).read_text(encoding="utf-8").count(lesson) == 1
    assert "Noted for every future application" not in gh.comments[-1][1]


def test_unknown_folder_asks(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Other – Role", Status="Active")
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")  # issue #2, not in index
    vault.resolve(INDEX_FILE).write_text("{}", encoding="utf-8")
    events = run(gh, vault, FakeLlm([]))
    assert all("blocked" in e for e in events)
    assert "folder" in gh.comments[-1][1]


def test_usage_cost() -> None:
    class U:
        input_tokens = 1_000_000
        output_tokens = 100_000
        cache_creation_input_tokens = 0
        cache_read_input_tokens = 1_000_000

        class server_tool_use:  # noqa: N801
            web_search_requests = 3

    used = usage_usd("claude-opus-5-5", U)
    assert used.searches == 3
    assert round(used.usd, 2) == round(4 + 2 + 0.2 + 0.03, 2)


def test_billing_selects_the_model_access(monkeypatch) -> None:
    from lifeos.agents.config import parse_agent
    from lifeos.modules.applications.writer import (
        AnthropicLlm,
        ClaudeCodeLlm,
        Settings,
        default_llm,
    )

    head = "---\nname: w\nmodel: claude-opus-5-5\n"
    sub = parse_agent(head + "billing: subscription\n---\nbody", "agents/w.md")
    llm = default_llm(sub, Settings(claude_command="/opt/claude --debug", claude_timeout=60))
    assert isinstance(llm, ClaudeCodeLlm)
    assert llm.cli.command == ["/opt/claude", "--debug"] and llm.cli.timeout == 60
    assert llm.model == "claude-opus-5-5"
    api = parse_agent(head + "---\nbody", "agents/w.md")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")  # the client needs one to start
    assert isinstance(default_llm(api, Settings()), AnthropicLlm)


def test_writer_leaves_a_review_package(gh, vault) -> None:
    from lifeos.modules.reviews.service import ReviewService

    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    package = ReviewService(vault, generators={}).package(FOLDER)
    assert package["ticket"] == "someone/board#1"
    labels = [d["label"] for d in package["documents"]]
    assert labels == ["Cover letter", "CV", "Notes", "Research"]
    letter, cv = package["documents"][0], package["documents"][1]
    assert letter["source"].endswith("/Cover-Letter.md") and letter["view"] == "pdf-generated"
    assert letter["content"].startswith("# ") and "Mit freundlichen Grüßen" in letter["content"]
    assert cv["content"].startswith("# ") and "## Arbeitserfahrung" in cv["content"]


def test_review_feedback_is_read_from_the_rounds_and_answered(gh, vault) -> None:
    from lifeos.modules.reviews.service import ReviewService
    from lifeos.modules.workspaces.rounds import FeedbackRounds

    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    gh.issue = lambda repo, number: {"id": "I1", "url": "https://github.com/x/issues/1"}
    service = ReviewService(vault, generators={}, github=lambda: gh)
    rid = service.start(FOLDER, 0)["round"]
    service.add_item(FOLDER, 0, rid, start_line=1, end_line=1, scope="blocks",
                     feedback="Betreff zu lang.")  # fmt: skip
    rid2 = service.start(FOLDER, 1)["round"]
    service.add_item(FOLDER, 1, rid2, start_line=1, end_line=1, scope="blocks",
                     feedback="Titel passt nicht.")  # fmt: skip
    service.send(FOLDER)
    assert gh.values(item)["Status"] == "In Review"  # sending does not move the ticket
    gh.add_comment("I1", "Und kürzer bitte.")  # a plain comment as well
    gh.values(item)["Status"] = "Active"

    read = [
        FeedbackItem(number=1, comment="kürzer", applied=True, understood="Gekürzt.",
                     general=False),
        FeedbackItem(number=2, comment="Betreff", applied=True, understood="Betreff gekürzt.",
                     general=False),
        FeedbackItem(number=3, comment="Titel", applied=False,
                     understood="Der Titel steht so im Master-Lebenslauf.",
                     general=False),
    ]  # fmt: skip
    llm = FakeLlm([output(feedback=read), review()])
    run(gh, vault, llm)

    prompt = llm.calls[1][2]
    assert "Comment 1:\nUnd kürzer bitte." in prompt
    assert "Comment 2 (review page, Cover letter, Cover-Letter.md lines 1-1)" in prompt
    assert "Betreff zu lang." in prompt and "Comment 3 (review page, CV," in prompt
    assert "Feedback from the review" not in prompt  # the summary is not read twice
    report = gh.comments[-1][1]
    assert "“kürzer” → for this ticket: Gekürzt." in report
    assert "Cover letter F1" in report and "✅ done: Betreff gekürzt." in report
    assert "↩️ not done: Der Titel steht so im Master-Lebenslauf." in report
    rounds = FeedbackRounds(vault)
    answers = rounds.response(f"{FOLDER}/Cover-Letter.md", rid)
    assert [(a.id, a.status, a.text) for a in answers] == [("F1", "done", "Betreff gekürzt.")]
    assert rounds.response(f"{FOLDER}/CV.md", rid2)[0].status == "declined"


def test_area_comment_prompt_names_page_and_area() -> None:
    from lifeos.modules.applications.writer import Reviewed
    from lifeos.modules.reviews.handoff import SentRound
    from lifeos.modules.workspaces.feedback import Item, Region, Round

    item = Item("F2", 0, 0, "rendered-region", "", "Logo kleiner.", region=Region(1, 5, 5, 20, 8))
    sent = SentRound("Cover letter", f"{FOLDER}/Cover-Letter.md",
                     Round("r", "s", "x", "sealed", "", "F3", items=[item]))  # fmt: skip
    prompt = Reviewed(4, sent, item).prompt()
    assert prompt.startswith("Comment 4 (review page, Cover letter, on the rendered PDF: page 1 ·")
    assert "(no text)" in prompt and "Logo kleiner." in prompt


def test_pdfs_of_earlier_runs_are_removed_and_sent_applications_are_not_rewritten(
    gh, vault
) -> None:
    from lifeos.modules.reviews.service import ReviewService

    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    folder = vault.resolve(FOLDER)
    (folder / "Letter.pdf").write_bytes(b"%PDF old")  # from the time PDFs were stored
    run(gh, vault, FakeLlm([output(), review()]))
    assert not (folder / "Letter.pdf").exists()

    fake = {
        "application-letter": lambda v, p: b"%PDF letter",
        "application-cv": lambda v, p: b"%PDF cv",
    }
    ReviewService(vault, generators=fake).freeze(FOLDER, "2026-02-01")
    gh.values(item)["Status"] = "Active"
    llm = FakeLlm([])
    [event] = run(gh, vault, llm)
    assert event.startswith("#1 writer: blocked – This application was sent on 2026-02-01")
    assert "start a new application" in gh.comments[-1][1]
    assert llm.calls == [] and (folder / "Cover-Letter.pdf").read_bytes() == b"%PDF letter"


def test_sent_moves_the_application_to_sent_and_freezes_the_pdfs(gh, vault) -> None:
    from types import SimpleNamespace

    from lifeos.modules.applications.service import Applications
    from lifeos.modules.jobsearch.store import JobStore

    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    (vault.resolve(FOLDER) / "Application.md").write_text(
        "# Application\n\n## History\n\n- 2026-01-01: new\n", encoding="utf-8"
    )
    commits: list = []
    moves: list = []
    apps = Applications(vault, JobStore(vault), None, None, None,
                        committer=lambda paths, msg: commits.append((paths, msg)))  # fmt: skip
    apps.on_moved = lambda number, folder: moves.append((number, folder))

    note = apps.sent(SimpleNamespace(number=1))

    assert note == "frozen: Cover-Letter.pdf, CV.pdf"
    folder = vault.resolve(SENT)
    assert not vault.resolve(FOLDER).exists() and moves == [(1, SENT)]
    assert apps.index()["1"]["folder"] == SENT
    assert (folder / "Cover-Letter.pdf").read_bytes().startswith(b"%PDF")
    assert (folder / "CV.pdf").read_bytes().startswith(b"%PDF")
    # the sent application is its own example: nothing is copied anywhere else
    assert "Mit freundlichen Grüßen" in (folder / "Cover-Letter.md").read_text(encoding="utf-8")
    assert '"base": "acme-sql"' in (folder / "draft.json").read_text(encoding="utf-8")
    assert not vault.resolve("ready/knowledge/Career/Applications/Examples").exists()
    assert not (folder / "Comments.md").exists()  # the owner never commented
    history = (folder / "Application.md").read_text(encoding="utf-8")
    assert "sent; frozen: Cover-Letter.pdf, CV.pdf" in history
    [(paths, message)] = commits
    assert {FOLDER, SENT, f"{SENT}/review.yaml"} <= set(paths)
    assert message == f"application: sent – {NAME}\n"
    assert apps.sent(SimpleNamespace(number=1)) == "already frozen"
    assert moves == [(1, SENT)] and len(commits) == 1  # in place already: nothing moves
    assert apps.sent(SimpleNamespace(number=9)) == "no review package, nothing frozen"


def test_owner_facts_update_the_master_and_the_reviewer_sees_the_comments(gh, vault) -> None:
    import yaml

    from lifeos.modules.applications.master import MasterUpdate

    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    gh.add_comment("I1", "Die Stelle bei ACME endet 2026: bitte '2024 – 2026'.")
    gh.values(item)["Status"] = "Active"
    read = [FeedbackItem(number=1, comment="Zeitraum", applied=True, understood="Übernommen.",
                         general=False)]  # fmt: skip
    out = output(feedback=read)
    out.master_updates = [
        MasterUpdate(comment=1, op="set_period", entry="acme", text="2024 – 2026"),
        MasterUpdate(comment=5, op="set_period", entry="tu", text="1999"),  # no such comment
    ]
    llm = FakeLlm([out, review()])
    run(gh, vault, llm)

    review_prompt = llm.calls[3][2]
    assert "<owner_feedback>" in review_prompt and "endet 2026" in review_prompt
    assert "2024 – 2026" in llm.calls[3][1]  # the reviewer checks against the updated master
    master = yaml.safe_load(vault.resolve(MASTER_FILE).read_text(encoding="utf-8"))
    acme = master["positions"][0]
    assert acme["period"] == "2024 – 2026"
    assert acme["origin"].startswith("someone/board#1 · comment 1 · ")
    assert master["education"][0]["period"] == "2018 – 2020"
    cv = vault.resolve(f"{FOLDER}/CV.md").read_text(encoding="utf-8")
    assert "2024 – 2026" in cv  # used in the same run
    report = gh.comments[-1][1]
    assert "Master CV updated" in report and "period of acme → 2024 – 2026" in report
    assert "Not taken into the master CV" in report and "comment 5 is not from" in report


def test_without_owner_updates_the_master_stays_untouched(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    before = vault.resolve(MASTER_FILE).read_text(encoding="utf-8")
    run(gh, vault, FakeLlm([output(), review()]))
    assert vault.resolve(MASTER_FILE).read_text(encoding="utf-8") == before


def test_the_knowledge_and_the_places_reach_both_writers_and_the_reviewer(gh, vault) -> None:
    knowledge = "ready/knowledge/Career/Applications/Knowledge"
    vault.resolve(f"{knowledge}/Cover letter.md").write_text("Kein Konjunktiv.\n", encoding="utf-8")
    vault.resolve(f"{knowledge}/notes.txt").write_text("not Markdown\n", encoding="utf-8")
    start = vault.resolve("ready/knowledge/Career/Applications/START.md")
    start.write_text("# Start here\n", encoding="utf-8")
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    for _, system, _ in llm.calls[1:]:  # the CV call, the letter call, the reviewer
        block = system[system.rindex("<knowledge>\n") : system.rindex("</knowledge>")]
        assert block.index("# Start here") < block.index("Write concretely.")  # as stated
        assert f'<file path="{knowledge}/Cover letter.md">\nKein Konjunktiv.\n</file>' in block
        assert "not Markdown" not in block and "positions:" not in block  # Markdown only
        assert "{knowledge}" not in system and "{places}" not in system
    for _, system, _ in llm.calls[1:3]:
        places = system[system.rindex("<places>\n") : system.rindex("</places>")]
        assert "This run has no file tools" in places
        assert "- read when it helps: `ready/knowledge/Career/Applications/Sent`" in places
        assert f"- yours to change: `{FOLDER}`" in places
    assert "<places>" not in llm.calls[3][1]  # the reviewer of this run reads no other folder
    for gone in ("<example_cvs>", "<example_letters>", "<application_guide>"):
        assert all(gone not in system for _, system, _ in llm.calls)


# -- models per step, plateau stop, briefing, first draft, comments once sent ------------


def with_agent(vault, extra_front: str = "", extra_body: str = "") -> None:
    path = vault.resolve("agents/writer.md")
    text = path.read_text(encoding="utf-8")
    text = text.replace("budget_eur: 5\n", f"budget_eur: 5\n{extra_front}") + extra_body
    path.write_text(text, encoding="utf-8")


def test_each_step_can_have_its_own_model(gh, vault) -> None:
    with_agent(vault, "model: claude-opus-5-5\nmodels: {write: claude-fable-5-2}\n")
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    opus = FakeLlm([review(2, fixes=["Firmenbezug"]), review()])
    fable = FakeLlm([output(), output()])
    made: list[str] = []

    def factory(agent):
        made.append(agent.model)
        return fable if agent.model == "claude-fable-5-2" else opus

    workflow = make_application_writer(llm_factory=factory)
    team(gh, vault, "apps", {"application-writer": workflow}, git=FakeGit()).poll()
    assert [c[0] for c in opus.calls] == ["research", "Review", "Review"]
    assert [c[0] for c in fable.calls] == ["CvPart", "LetterPart", "CvPart"]
    assert made == ["claude-opus-5-5", "claude-fable-5-2"]  # one model access per model


def test_a_revision_without_progress_stops_the_loop(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    stuck = review(2, fixes=["Firmenbezug konkretisieren"])
    llm = FakeLlm([output(), stuck, output(), stuck.model_copy()])
    run(gh, vault, llm)
    assert [c[0] for c in llm.calls] == [
        "research",
        "CvPart",
        "LetterPart",
        "Review",
        "CvPart",
        "Review",
    ]  # max_revisions 2, but no third draft
    report = gh.comments[-1][1]
    assert "1 of 2 checks passed" in report and "Firmenbezug konkretisieren" in report


def test_comments_before_the_first_draft_are_its_briefing(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    gh.add_comment("I1", "Betone SQL, lass das Studium kurz.")
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    prompt = llm.calls[1][2]
    assert "<owner_feedback>" in prompt and "Betone SQL" in prompt
    assert "comments are the briefing" in prompt and "Revise the previous draft" not in prompt
    assert "<previous_draft>" not in prompt
    assert "update the research notes" not in llm.calls[0][1]  # new research, not an update


def test_the_first_draft_is_kept_and_never_overwritten(gh, vault) -> None:
    from lifeos.modules.applications.profile import FIRST_DRAFT_CV, FIRST_DRAFT_LETTER

    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    folder = vault.resolve(FOLDER)
    letter, cv = folder / FIRST_DRAFT_LETTER, folder / FIRST_DRAFT_CV
    assert "Mit freundlichen Grüßen" in letter.read_text(encoding="utf-8")
    assert "## Arbeitserfahrung" in cv.read_text(encoding="utf-8")
    letter.write_text("first version\n", encoding="utf-8")
    gh.add_comment("I1", "Einleitung kürzer.")
    gh.values(item)["Status"] = "Active"
    run(gh, vault, FakeLlm([output(), review()]))
    assert letter.read_text(encoding="utf-8") == "first version\n"


def test_history_sections_of_the_agent_file_are_not_sent_to_the_model(gh, vault) -> None:
    with_agent(vault, extra_body="\n## Verlauf\n\n- secret history\n\n## Verworfen\n\n- old idea\n")
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    for _, system, _ in llm.calls[1:]:
        assert "Review checklist" in system
        assert "secret history" not in system and "old idea" not in system


def test_a_sent_application_keeps_the_first_draft_and_the_owners_comments(gh, vault) -> None:
    from types import SimpleNamespace

    from lifeos.core.vault import FEEDBACK
    from lifeos.modules.applications.profile import FIRST_DRAFT_CV, FIRST_DRAFT_LETTER
    from lifeos.modules.applications.service import Applications
    from lifeos.modules.jobsearch.store import JobStore
    from lifeos.modules.reviews.service import ReviewService
    from lifeos.modules.workspaces.rounds import FeedbackRounds

    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    folder = vault.resolve(FOLDER)
    (folder / FIRST_DRAFT_LETTER).write_text("# Erster Brief\n\nZu lang.\n", encoding="utf-8")
    gh.issue = lambda repo, number: {"id": "I1", "url": "https://github.com/x/issues/1"}
    service = ReviewService(vault, generators={}, github=lambda: gh)
    rid = service.start(FOLDER, 0)["round"]
    service.add_item(FOLDER, 0, rid, start_line=1, end_line=1, scope="blocks",
                     feedback="Betreff\nzu lang.")  # fmt: skip
    service.send(FOLDER)
    assert (vault.root / FEEDBACK / FOLDER).is_dir()
    commits: list = []
    apps = Applications(vault, JobStore(vault), None, None, None,
                        committer=lambda paths, msg: commits.append(paths))  # fmt: skip

    apps.sent(SimpleNamespace(number=1))

    sent = vault.resolve(SENT)
    assert (sent / FIRST_DRAFT_LETTER).read_text(encoding="utf-8") == "# Erster Brief\n\nZu lang.\n"
    assert (sent / FIRST_DRAFT_CV).is_file()
    text = (sent / "Comments.md").read_text(encoding="utf-8")
    assert text.startswith("# The owner's review comments\n")
    assert "## Cover letter\n\n### Round of " in text and "→ Betreff zu lang." in text
    assert "## CV" not in text and "## On the ticket" not in text  # only what was commented
    # the feedback rounds are found by the path of the document: they moved along
    assert not (vault.root / FEEDBACK / FOLDER).exists()
    assert (vault.root / FEEDBACK / SENT).is_dir()
    sealed = FeedbackRounds(vault).sealed(f"{SENT}/Cover-Letter.md", rid)
    assert [i.feedback for i in sealed.items] == ["Betreff\nzu lang."]
    [paths] = commits
    assert {f"{FEEDBACK}/{FOLDER}", f"{FEEDBACK}/{SENT}", f"{SENT}/Comments.md"} <= set(paths)


# -- limits of the draft, fit assessment --------------------------------------------------------


def test_limits_go_to_the_report_and_cause_no_revision(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    found = review(2)  # a check fails, but only for a reason the draft cannot fix
    found.limits = ["Kontaktzeile bricht unschön um (Vorlage)."]
    llm = FakeLlm([output(), found])
    run(gh, vault, llm)
    assert [c[0] for c in llm.calls] == ["research", "CvPart", "LetterPart", "Review"]
    assert gh.values(item) == {"Status": "In Review"}
    assert "writer controls only what is in" in llm.calls[3][1]
    report = gh.comments[-1][1]
    assert "Not fixable in the draft" in report and "Kontaktzeile bricht" in report
    assert "Still open after review" not in report


def test_the_matchers_assessment_reaches_the_writer(gh, vault) -> None:
    from lifeos.modules.career.matcher import save_record
    from lifeos.modules.jobsearch.store import JobStore

    index = vault.resolve(INDEX_FILE)
    data = json.loads(index.read_text(encoding="utf-8"))
    data["1"]["posting"] = "devjobs:abc"
    index.write_text(json.dumps(data), encoding="utf-8")
    record = {"assessment": {"recommendation": "maybe", "fit": 62, "summary": "KI-Rolle.",
                             "strengths": ["SQL aus der Praxis"], "gaps": ["keine LLM-Praxis"],
                             "red_flags": []}}  # fmt: skip
    save_record(JobStore(vault), "devjobs:abc", record)
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    prompt = llm.calls[1][2]
    assert "<fit_assessment>\nRecommendation: maybe (fit 62 of 100)" in prompt
    assert "- SQL aus der Praxis" in prompt and "- keine LLM-Praxis" in prompt
    assert "Concerns" not in prompt
    assert "<fit_assessment>" not in llm.calls[3][2]  # the reviewer judges the documents


def test_the_writer_is_told_about_language_and_that_corrections_are_facts(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    system = llm.calls[1][1]
    assert "Set `language` to the language of the posting" in system
    assert "changes what a point claims is a fact, not wording" in system
    assert "<fit_assessment>" not in llm.calls[1][2]  # none stored for this posting


# -- CV and cover letter in separate calls -------------------------------------------------------


def test_the_letter_is_written_after_the_cv_and_sees_it(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    (_, cv_system, cv_prompt), (_, letter_system, letter_prompt) = llm.calls[1], llm.calls[2]
    assert "You write the CV for one job application" in cv_system
    assert "<cv>" not in cv_prompt
    assert "You write the cover letter for one job application" in letter_system
    assert "The letter argues, it does not list." in letter_system
    assert "<cv>\n# Data Engineering & Analytics" in letter_prompt  # the finished CV, readable
    assert "SQL-Modellierung für Analysen" in letter_prompt
    assert letter_prompt.rstrip().endswith("Write it in German.")
    draft_json = json.loads((vault.resolve(FOLDER) / "draft.json").read_text(encoding="utf-8"))
    assert draft_json["letter"]["subject"] and draft_json["cv"]["headline"]


def test_a_letter_fix_rewrites_only_the_letter(gh, vault) -> None:
    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    found = review(2)
    found.letter_fixes = ["Stärksten Beleg nach vorne."]
    llm = FakeLlm([output(), found, review()])
    run(gh, vault, llm)
    assert [c[0] for c in llm.calls] == ["research", "CvPart", "LetterPart", "Review",
                                         "LetterPart", "Review"]  # fmt: skip
    again = llm.calls[4][2]
    assert "Stärksten Beleg nach vorne." in again and "<current_draft>" in again
    assert "Stärksten Beleg nach vorne." in gh.comments[-1][1]


def test_a_letter_that_is_too_long_goes_back_to_the_letter_writer() -> None:
    from lifeos.modules.applications.writer import split_problems

    cv, letter = split_problems(["cover letter has 2 pages (max. 1); CV has 3 pages (max. 2)",
                                 "unknown bullet id 'x'"])  # fmt: skip
    assert letter == ["cover letter has 2 pages (max. 1)"]
    assert cv == ["CV has 3 pages (max. 2)", "unknown bullet id 'x'"]


def test_letter_answers_to_comments_are_merged() -> None:
    from lifeos.modules.applications.writer import combine

    def item(n, understood, lesson="", general=False):
        return FeedbackItem(
            number=n,
            comment="c",
            applied=True,
            understood=understood,
            general=general or bool(lesson),
            lesson=lesson,
        )

    whole = output(feedback=[item(1, "CV gekürzt."), item(2, "Betrifft den Brief.", "Regel"),
                             item(3, "Im Lebenslauf.", "Vom Lebenslauf")])  # fmt: skip
    cv = CvPart(language="de", cv=whole.draft.cv, notes=whole.notes, feedback=whole.feedback)
    letter = LetterPart(letter=whole.draft.letter, notes=EMPTY_NOTES,
                        feedback=[item(2, "Einstieg neu geschrieben."),
                                  item(3, "Im Brief.", "Vom Brief"),
                                  item(4, "Nur der Brief.", general=True)])  # fmt: skip
    merged = combine(cv, letter).feedback
    assert [(f.number, f.understood) for f in merged] == [
        (1, "CV gekürzt."), (2, "Einstieg neu geschrieben."), (3, "Im Brief."),
        (4, "Nur der Brief.")]  # fmt: skip
    assert merged[1].lesson == "Regel" and merged[1].general  # the CV call's lesson stays
    assert merged[2].lesson == "Vom Brief"  # the letter call says how it was applied
    assert not merged[0].general and merged[3].general and merged[3].lesson == ""


def test_a_revision_writes_the_document_again_as_a_whole(gh, vault) -> None:
    mirrored(gh, vault)
    item = gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    gh.add_comment("I1", "Anschreiben neu schreiben.")
    gh.values(item)["Status"] = "Active"
    llm = FakeLlm([output(), review()])
    run(gh, vault, llm)
    letter_system, letter_prompt = llm.calls[2][1], llm.calls[2][2]
    assert "A revision never patches." in letter_system
    assert "write the letter again as a whole" in letter_system
    assert "Write the cover letter again as a whole" in letter_prompt
    assert "A revision never patches." in llm.calls[3][1]  # the reviewer knows it too


def _review_package(gh, vault):
    from lifeos.modules.reviews.service import ReviewService

    mirrored(gh, vault)
    gh.ticket(4, "Beispiel AG – Data Engineer", Status="Active")
    run(gh, vault, FakeLlm([output(), review()]))
    return ReviewService(vault, generators={}, github=lambda: gh)


def test_the_owner_edits_a_text_on_the_review_page(gh, vault) -> None:
    from lifeos.modules.workspaces.rounds import FeedbackError

    service = _review_package(gh, vault)
    folder = vault.resolve(FOLDER)
    cv = service.package(FOLDER)["documents"][1]
    bullet = next(b for b in cv["blocks"] if (b["field"] or "").endswith("bullets[0].text"))
    locked = [b for b in cv["blocks"] if b["locked"]]
    assert bullet["text"] and locked and all(b["field"] is None for b in locked)
    assert cv["content"].split("\n")[bullet["start"] - 1] == f"- {bullet['text']}"

    # a comment first: the edit must not make its round stale
    rid = service.start(FOLDER, 1)["round"]
    service.add_item(FOLDER, 1, rid, start_line=1, end_line=1, scope="blocks", feedback="Kürzer.")
    result = service.edit(FOLDER, 1, bullet["field"], "  Neu\nformuliert. ", note="aktiver",
                          base=cv["input_sha256"])  # fmt: skip
    assert result["changed"] and result["round"]["round"] == rid and result["round"]["editable"]
    edit = result["round"]["items"][1]
    assert (edit["scope"], edit["quote"], edit["after"]) == ("edit", bullet["text"],
                                                             "Neu formuliert.")  # fmt: skip
    assert edit["field"] == bullet["field"] and edit["feedback"] == "aktiver"
    after = service.package(FOLDER)["documents"][1]
    assert "- Neu formuliert." in after["content"] and after["rounds"][0]["editable"]
    assert after["input_sha256"] != cv["input_sha256"]
    assert "Neu formuliert." in (folder / "draft.json").read_text(encoding="utf-8")
    assert service.package(FOLDER)["documents"][0]["rounds"] == []  # the letter is untouched
    service.update_item(FOLDER, 1, rid, "F1", "Viel kürzer.")  # the comment still works

    # a second edit of the same text is the same item; the stale base is refused
    with pytest.raises(FeedbackError, match="changed meanwhile"):
        service.edit(FOLDER, 1, bullet["field"], "Anders.", base=cv["input_sha256"])
    again = service.edit(FOLDER, 1, bullet["field"], "Noch besser.")["round"]
    assert [i["id"] for i in again["items"]] == ["F1", "F2"]
    assert (
        again["items"][1]["quote"] == bullet["text"] and again["items"][1]["feedback"] == "aktiver"
    )
    # deleting the item takes the edit back
    undone = service.delete_item(FOLDER, 1, rid, "F2")
    assert [i["id"] for i in undone["items"]] == ["F1"]
    assert service.package(FOLDER)["documents"][1]["content"] == cv["content"]

    with pytest.raises(FeedbackError, match="cannot be edited"):
        service.edit(FOLDER, 1, "cv.positions[0].id", "x")
    with pytest.raises(FeedbackError, match="cannot be edited"):
        service.edit(FOLDER, 1, "letter.subject", "x")  # a text of the other document


def test_an_edit_reaches_the_writer_and_the_comments(gh, vault) -> None:
    from types import SimpleNamespace

    from lifeos.modules.applications.profile import FIRST_DRAFT_LETTER
    from lifeos.modules.applications.service import Applications
    from lifeos.modules.applications.writer import review_items
    from lifeos.modules.jobsearch.store import JobStore
    from lifeos.modules.reviews import handoff
    from lifeos.modules.workspaces.feedback import parse

    service = _review_package(gh, vault)
    folder = vault.resolve(FOLDER)
    (folder / FIRST_DRAFT_LETTER).write_text("# Erster Brief\n", encoding="utf-8")
    letter = service.package(FOLDER)["documents"][0]
    block = next(b for b in letter["blocks"] if b["field"] == "letter.paragraphs[0]")
    rid = service.edit(FOLDER, 0, block["field"], "Ich bewerbe mich.", note="direkter")["round"][
        "round"
    ]
    source = f"{FOLDER}/{letter['source'].rsplit('/', 1)[-1]}"
    stored = parse(service.feedback.round_file(source, rid).read_text(encoding="utf-8"))
    item = stored.items[0]
    assert (item.scope, item.field, item.after) == ("edit", block["field"], "Ich bewerbe mich.")
    assert item.quote == block["text"] and item.feedback == "direkter"

    prompt = review_items([handoff.SentRound("Anschreiben", source, stored)], first=1)[0].prompt()
    assert "CHANGED this text directly" in prompt and "Ich bewerbe mich." in prompt
    assert block["text"] in prompt and "direkter" in prompt
    summary = handoff.summary(comments.Texts(), [handoff.SentRound("Anschreiben", source, stored)],
                              None)  # fmt: skip
    assert "✏️" in summary and "⇒ “Ich bewerbe mich.”" in summary and "→ direkter" in summary

    # never sent as feedback: moving the ticket to Sent still keeps the edit as a lesson
    apps = Applications(vault, JobStore(vault), None, None, None,
                        committer=lambda paths, msg: None)  # fmt: skip
    apps.sent(SimpleNamespace(number=1))
    said = vault.resolve(f"{SENT}/Comments.md").read_text(encoding="utf-8")
    assert "the owner rewrote it as: “Ich bewerbe mich.” (reason: direkter)" in said
    assert service.package(SENT)["documents"][0]["blocks"] == []  # frozen: no more edits
    with pytest.raises(Exception, match="was sent"):
        service.edit(SENT, 0, block["field"], "Zu spät.")
