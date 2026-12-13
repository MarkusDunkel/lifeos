from __future__ import annotations

import json
import logging
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import anyio
from fastapi.testclient import TestClient
from mcp.client.client import Client

from lifeos.agents.assistant_work import changed_since, git_changes
from lifeos.agents.claude_code import ClaudeCodeError
from lifeos.core.config import Settings
from lifeos.core.vault import Vault
from lifeos.main import create_app
from lifeos.mcp_server.http import MaskPath
from lifeos.mcp_server.talk import build_talk_mcp
from lifeos.modules.room.definitions import Definitions, defaults
from lifeos.modules.talk.gardener import BLOCK, Gardener
from lifeos.modules.talk.lookup import TalkService
from lifeos.modules.talk.store import TalkStore, parse_note

TOKEN = "k" * 40
VIENNA = ZoneInfo("Europe/Vienna")
KB = "ready/knowledge"

OVERVIEW = """# Overview

| Profile | Title | Weight % | Status |
|---|---|---|---|
| `ai-solutions` | AI Solutions Engineer | 70 | active |
| `data-platform` | Data Platform Engineer | 30 | active |

| Skill | Level | Aliases | Note |
|---|---|---|---|
| LLM APIs / RAG / Tool Use | 1 | Retrieval-Augmented Generation | |
| Software architecture | 2 | | |
| Spark | 0 | | |
"""
AI_PROFILE = """# AI Solutions Engineer

| Skill | Share | Reason |
|---|---|---|
| LLM APIs / RAG / Tool Use | core | asked everywhere |
| Software architecture | core | system design |
| Kubernetes | edge | nice to have |
"""
DATA_PROFILE = """# Data Platform Engineer

| Skill | Share | Reason |
|---|---|---|
| Spark | core | pipelines |
| Software architecture | secondary | platform design |
"""
RAG_NOTE = """---
topic: RAG architecture
aliases: [Retrieval-Augmented Generation]
stage: explained
relevance: high
skills:
  - profile: ai-solutions
    skill: LLM APIs / RAG / Tool Use
neighbours: [Agentic RAG, Vector databases, Event Sourcing]
last_talked: 2026-12-10
---
# RAG architecture

## In short
Retrieve first, then generate.
"""
ES_NOTE = """---
topic: Event Sourcing
stage: heard
relevance: medium
neighbours: [CQRS, Agentic RAG]
last_talked: 2026-12-11
---
# Event Sourcing
"""


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    write(root, f"{KB}/Career/Profiles/Overview.md", OVERVIEW)
    write(root, f"{KB}/Career/Profiles/ai-solutions/Profile.md", AI_PROFILE)
    write(root, f"{KB}/Career/Profiles/data-platform/Profile.md", DATA_PROFILE)
    write(root, f"{KB}/Learning/Knowledge/RAG architecture.md", RAG_NOTE)
    write(root, f"{KB}/Learning/Knowledge/Event Sourcing.md", ES_NOTE)
    write(root, f"{KB}/Learning/Parking.md", "# Parking\n\n- Vim plugins – serves no profile\n")
    write(root, f"{KB}/Learning/How I learn.md", "- Likes examples from plant engineering.\n")
    return root


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


def service(root: Path, clock: Clock | None = None, committed: list[str] | None = None):
    vault = Vault.open(root)
    store = TalkStore(
        vault, "Europe/Vienna", now=clock or Clock(datetime(2026, 12, 13, 14, 32, tzinfo=VIENNA)),
        committer=(lambda paths, msg: committed.append(msg)) if committed is not None else None,
    )  # fmt: skip
    return TalkService(vault, store), store


def payload(result) -> dict:
    if getattr(result, "structured_content", None):
        data = result.structured_content
        return data.get("result", data) if isinstance(data, dict) else data
    return json.loads(result.content[0].text)


# -- the store ---------------------------------------------------------------------------------


def test_a_note_is_one_line_in_the_days_file(tmp_path: Path) -> None:
    root = make_vault(tmp_path)
    committed: list[str] = []
    talk, store = service(root, committed=committed)
    talk.note("Event  Sourcing", "explained the event store\nunaided")
    talk.note("CQRS", "new to him")
    text = (root / KB / "Learning/Talks/2026-12-13.md").read_text(encoding="utf-8")
    assert text == (
        "# Talks on 2026-12-13\n\n"
        "- 14:32 · **Event Sourcing** · explained the event store unaided\n"
        "- 14:32 · **CQRS** · new to him\n"
    )
    assert committed == ["talk: note on Event Sourcing\n", "talk: note on CQRS\n"]
    assert [x.topic for x in store.lines()] == ["Event Sourcing", "CQRS"]


def test_lines_are_read_between_two_minutes(tmp_path: Path) -> None:
    root = make_vault(tmp_path)
    clock = Clock(datetime(2026, 12, 12, 23, 59, tzinfo=VIENNA))
    talk, store = service(root, clock)
    talk.note("A", "one")
    clock.now = datetime(2026, 12, 13, 0, 1, tzinfo=VIENNA)
    talk.note("B", "two")
    clock.now = datetime(2026, 12, 13, 9, 0, tzinfo=VIENNA)
    talk.note("C", "three")
    assert [x.topic for x in store.lines(after="2026-12-12T23:59")] == ["B", "C"]
    assert [x.topic for x in store.lines(until="2026-12-13T00:01")] == ["A", "B"]
    assert store.closed_minute() == "2026-12-13T08:59"


def test_a_note_without_front_matter_is_named_by_its_file() -> None:
    note = parse_note("# Something\n", "x/Knowledge/Outbox pattern.md")
    assert note.topic == "Outbox pattern" and note.stage == "" and note.neighbours == []


# -- the lookup --------------------------------------------------------------------------------


def test_lookup_finds_a_note_by_alias_and_says_what_it_serves(tmp_path: Path) -> None:
    talk, _ = service(make_vault(tmp_path))
    found = talk.lookup("retrieval-augmented generation")
    assert found["in_hub"] is True and found["topic"] == "RAG architecture"
    assert found["note"]["stage"] == "explained"
    assert "Retrieve first" in found["note"]["text"]
    assert found["relevance"] == "high"
    assert found["serves_skills"][0]["skill"] == "LLM APIs / RAG / Tool Use"
    assert found["serves_skills"][0]["profiles"] == ["AI Solutions Engineer (core)"]
    assert found["serves_skills"][0]["own_level"] == 1


def test_lookup_of_an_unknown_topic_ties_it_to_a_skill_by_its_words(tmp_path: Path) -> None:
    talk, _ = service(make_vault(tmp_path))
    found = talk.lookup("Agentic RAG")
    assert found["in_hub"] is False and found["relevance"] == "high"
    edge = talk.lookup("Kubernetes")
    assert edge["relevance"] == "low"
    unknown = talk.lookup("Sourdough")
    assert unknown["relevance"] == "unknown" and "relevance_hint" in unknown
    parked = talk.lookup("vim plugins")
    assert parked["relevance"] == "low" and parked["parked"] is True


def test_lookup_shows_todays_notes_that_are_not_in_the_hub_yet(tmp_path: Path) -> None:
    root = make_vault(tmp_path)
    talk, store = service(root)
    talk.note("Event sourcing", "unsure on snapshots")
    talk.note("CQRS", "new")
    assert talk.lookup("Event Sourcing")["notes_not_yet_in_the_hub"] == [
        "2026-12-13 14:32 · Event sourcing · unsure on snapshots"
    ]
    store.log("2026-12-13T14:32", "done")
    assert talk.lookup("Event Sourcing")["notes_not_yet_in_the_hub"] == []


def test_the_frontier_is_what_the_hub_points_at_without_holding_it(tmp_path: Path) -> None:
    talk, store = service(make_vault(tmp_path))
    frontier = talk.frontier(store.notes())
    # named by a high and a medium note; then the neighbour of the high one; then the medium's
    assert [f["topic"] for f in frontier] == ["Agentic RAG", "Vector databases", "CQRS"]
    assert frontier[0]["next_to"] == ["Event Sourcing", "RAG architecture"]


def test_the_start_says_what_counts_now(tmp_path: Path) -> None:
    talk, _ = service(make_vault(tmp_path))
    start = talk.start()
    assert [p["profile"] for p in start["profiles"]] == [
        "AI Solutions Engineer", "Data Platform Engineer",
    ]  # fmt: skip
    assert start["profiles"][0]["core_skills"] == [
        "LLM APIs / RAG / Tool Use", "Software architecture",
    ]  # fmt: skip
    assert start["learn_now"][0]["skill"] == "LLM APIs / RAG / Tool Use"
    assert start["recent_topics"][0]["topic"] == "Event Sourcing"
    assert start["hub_topics"] == 2
    assert "plant engineering" in start["how_he_learns"]


# -- the MCP server ----------------------------------------------------------------------------


def test_the_two_tools(tmp_path: Path) -> None:
    root = make_vault(tmp_path)
    talk, _ = service(root)
    server = build_talk_mcp(talk)

    async def scenario() -> None:
        async with Client(server) as client:
            assert {t.name for t in (await client.list_tools()).tools} == {"lookup", "note"}
            start = payload(await client.call_tool("lookup", {}))
            assert start["hub_topics"] == 2
            found = payload(await client.call_tool("lookup", {"topic": "event sourcing"}))
            assert found["in_hub"] is True
            kept = payload(await client.call_tool("note", {"topic": "CQRS", "text": "new to him"}))
            assert kept["saved"] is True and "hint" in kept
            empty = payload(await client.call_tool("note", {"topic": " ", "text": "x"}))
            assert empty["saved"] is False and "topic" in empty["error"]

    anyio.run(scenario)
    assert "**CQRS** · new to him" in (root / KB / "Learning/Talks/2026-12-13.md").read_text(
        "utf-8"
    )


def test_http_mount_under_its_own_secret_path(tmp_path: Path) -> None:
    root = make_vault(tmp_path)
    settings = Settings(vault_root=root, session_secret="x" * 40, talk_path_token=TOKEN)
    init = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "1"}},
    }  # fmt: skip
    headers = {"Accept": "application/json, text/event-stream"}
    with TestClient(create_app(settings)) as client:
        ok = client.post(f"/talk/{TOKEN}/", json=init, headers=headers)
        assert ok.status_code == 200
        assert ok.json()["result"]["serverInfo"]["name"] == "LifeOS Talk"
        assert client.post(f"/talk/{'u' * 40}/", json=init, headers=headers).status_code in (
            404,
            405,
        )
        # the study server has its own token and is off here
        assert client.post(f"/mcp/{TOKEN}/", json=init, headers=headers).status_code in (404, 405)


def test_both_servers_run_side_by_side(tmp_path: Path) -> None:
    root = make_vault(tmp_path)
    settings = Settings(vault_root=root, session_secret="x" * 40, talk_path_token=TOKEN,
                        mcp_path_token="m" * 40)  # fmt: skip
    init = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "1"}},
    }  # fmt: skip
    headers = {"Accept": "application/json, text/event-stream"}
    with TestClient(create_app(settings)) as client:
        talk = client.post(f"/talk/{TOKEN}/", json=init, headers=headers)
        study = client.post(f"/mcp/{'m' * 40}/", json=init, headers=headers)
        assert talk.json()["result"]["serverInfo"]["name"] == "LifeOS Talk"
        assert study.json()["result"]["serverInfo"]["name"] == "LifeOS Study"


def test_access_log_masks_the_talk_token() -> None:
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s"',
                               ("1.2.3.4", "POST", f"/talk/{TOKEN}/"), None)  # fmt: skip
    MaskPath(TOKEN).filter(record)
    assert "/talk/***/" in record.getMessage()


# -- the gardener ------------------------------------------------------------------------------

ANSWER: dict[str, Any] = {
    "summary": "Event sourcing got its first real note.",
    "topics": [
        {"topic": "Event Sourcing", "action": "extended", "stage": "explained",
         "relevance": "high", "why": "System design question for the AI profile."},
    ],
    "progress": [
        {"profile": "ai-solutions", "skill": "software architecture", "estimate": 1,
         "evidence": "2026-12-13: explained the event store unaided.",
         "topics": ["Event Sourcing"], "proposal": "Own level 2 looks right; keep it."},
        {"profile": "ai-solutions", "skill": "Quantum computing", "estimate": 3,
         "evidence": "none", "topics": []},
    ],
    "suggestions": ["ai-solutions: add Messaging / Kafka"],
    "open": [],
}  # fmt: skip


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    return done.stdout.decode("utf-8")


class FakeClaude:
    """Stands in for Claude Code: ``touch`` changes files as the agent's tools would."""

    def __init__(self, touch, structured: Any = None, error: Exception | None = None) -> None:
        self.touch, self.structured, self.error = touch, structured, error
        self.calls: list[dict[str, Any]] = []

    def __call__(self, seconds: int) -> FakeClaude:
        return self

    def call(self, **kw: Any) -> Any:
        self.calls.append(kw)
        root: Path = kw["workdir"]
        before = git_changes(root)
        self.touch(root)
        uses = [{"name": "Write", "input": {"file_path": str(root / rel)}}
                for rel in changed_since(before, git_changes(root))]  # fmt: skip
        if self.error is not None:
            raise self.error
        return SimpleNamespace(structured=self.structured, tokens=1, tool_uses=uses)


class Garden:
    def __init__(self, tmp_path: Path) -> None:
        self.root = make_vault(tmp_path)
        self.clock = Clock(datetime(2026, 12, 13, 14, 32, tzinfo=VIENNA))
        self.talk, self.store = service(self.root, self.clock)
        self.talk.note("Event Sourcing", "explained the event store unaided")
        self.talk.note("How he learns", "short turns work in the car")
        git(self.root, "init", "--quiet")
        for k, v in (("user.name", "Test"), ("user.email", "test@example.test"),
                     ("core.autocrlf", "false"), ("commit.gpgsign", "false")):  # fmt: skip
            git(self.root, "config", k, v)
        git(self.root, "add", "-A")
        git(self.root, "commit", "--quiet", "-m", "start")
        self.clock.now = datetime(2026, 12, 14, 3, 30, tzinfo=VIENNA)
        self.commits: list[tuple[list[str], str]] = []

    def run(self, claude: FakeClaude) -> str:
        vault = Vault.open(self.root)
        gardener = Gardener(
            vault, self.store, Definitions(vault), claude,  # type: ignore[arg-type]
            commit=lambda paths, message: self.commits.append((paths, message)),
        )  # fmt: skip
        return gardener.run()

    def changes(self) -> list[str]:
        lines = git(self.root, "-c", "core.quotepath=false", "status", "--porcelain",
                    "--untracked-files=all").splitlines()  # fmt: skip
        return sorted(line[3:].strip('"') for line in lines)


def tend(root: Path) -> None:
    write(
        root,
        f"{KB}/Learning/Knowledge/Event Sourcing.md",
        ES_NOTE + "\n## In short\nAn append-only log.\n",
    )
    write(root, f"{KB}/Learning/Knowledge/CQRS.md", "---\ntopic: CQRS\nstage: heard\n---\n# CQRS\n")
    write(root, f"{KB}/Career/Profiles/Overview.md", OVERVIEW + "\nchanged by the agent\n")


def test_the_starter_block_has_the_prompt_the_code_fills() -> None:
    block = defaults().blocks[BLOCK]
    # it lies inside the talks, not on the chain of the applications
    assert (block.process, block.parent) == ("talks", "talks")
    assert BLOCK not in [b.id for b in Definitions().inside("")]
    text = block.prompts["main"].format(
        today="t", knowledge="k", places="p", profiles="pr", hub="h"
    )
    assert "<profiles>\npr\n</profiles>" in text


def test_the_gardener_works_the_notes_in_and_reports_progress(tmp_path: Path) -> None:
    garden = Garden(tmp_path)
    claude = FakeClaude(tend, ANSWER)
    message = garden.run(claude)
    assert message == "2 note(s): 1 topic(s), 2 hub file(s) changed, 1 progress file(s)"

    call = claude.calls[0]
    assert "WebSearch" in call["tools"] and "Bash" not in call["tools"]
    assert "- 14:32 · Event Sourcing · explained the event store unaided" in call["prompt"]
    assert (
        "### AI Solutions Engineer" in call["system"] and "folder: `ai-solutions`" in call["system"]
    )
    assert "- RAG architecture (also: Retrieval-Augmented Generation)" in call["system"]
    assert "plant engineering" in call["system"]  # what it always reads

    # the change outside its places is taken back; the profile's own level stays the owner's
    overview = (garden.root / KB / "Career/Profiles/Overview.md").read_text(encoding="utf-8")
    assert "changed by the agent" not in overview
    progress = (garden.root / KB / "Career/Profiles/ai-solutions/Progress.md").read_text("utf-8")
    assert (
        "| Software architecture | 1 | 2 | 2026-12-13: explained the event store unaided. "
        "| Event Sourcing | Own level 2 looks right; keep it. | 2026-12-14 |" in progress
    )
    assert "Quantum" not in progress

    log = (garden.root / KB / "Learning/Gardener log.md").read_text(encoding="utf-8")
    assert "## 2026-12-14 03:30 · talks until 2026-12-14T03:29" in log
    assert "Quantum computing: not a skill of this profile" in log
    assert f"`{KB}/Career/Profiles/Overview.md`" in log  # named as taken back

    paths, text = garden.commits[0]
    assert text.startswith("agent(talk-gardener): 2 talk note(s) worked in")
    assert set(paths) == {
        f"{KB}/Learning/Knowledge/CQRS.md", f"{KB}/Learning/Knowledge/Event Sourcing.md",
        f"{KB}/Career/Profiles/ai-solutions/Progress.md", f"{KB}/Learning/Gardener log.md",
        f"{KB}/Learning/Talks/2026-12-13.md",
    }  # fmt: skip

    # the next night has nothing to do; a new note is taken then
    assert garden.run(FakeClaude(tend, ANSWER)) == "no new talk notes"
    garden.talk.note("CQRS", "explained read models")
    garden.clock.now = datetime(2026, 12, 15, 3, 30, tzinfo=VIENNA)
    again = FakeClaude(lambda root: None, ANSWER | {"progress": []})
    assert garden.run(again).startswith("1 note(s)")
    assert "Event Sourcing ·" not in again.calls[0]["prompt"]


def test_a_second_report_replaces_the_row_of_its_skill(tmp_path: Path) -> None:
    garden = Garden(tmp_path)
    garden.run(FakeClaude(tend, ANSWER))
    garden.talk.note("RAG", "defended chunking choices")
    garden.clock.now = datetime(2026, 12, 15, 3, 30, tzinfo=VIENNA)
    progress = [
        {"profile": "ai-solutions", "skill": "Software architecture", "estimate": 2,
         "evidence": "now defended", "topics": ["Event Sourcing", "CQRS"]},
        {"profile": "ai-solutions", "skill": "LLM APIs / RAG / Tool Use", "estimate": 2,
         "evidence": "defended chunking", "topics": ["RAG architecture"], "proposal": "Set 2."},
    ]  # fmt: skip
    garden.run(FakeClaude(lambda root: None, ANSWER | {"progress": progress}))
    text = (garden.root / KB / "Career/Profiles/ai-solutions/Progress.md").read_text("utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| ") and "---" not in line][1:]
    assert [r.split(" | ")[0] for r in rows] == [
        "| LLM APIs / RAG / Tool Use",
        "| Software architecture",
    ]
    assert (
        "| Software architecture | 2 | 2 | now defended | Event Sourcing, CQRS |  | 2026-12-15 |"
        in text
    )


def test_a_run_that_breaks_leaves_nothing_behind(tmp_path: Path) -> None:
    garden = Garden(tmp_path)
    try:
        garden.run(FakeClaude(tend, error=ClaudeCodeError("timeout")))
    except ClaudeCodeError:
        pass
    else:
        raise AssertionError("the error must reach the job")
    # its places are clean again; what it wrote elsewhere stays for git to show
    assert garden.changes() == [f"{KB}/Career/Profiles/Overview.md"]
    assert garden.store.worked_until() is None and garden.commits == []


def test_an_answer_in_the_wrong_form_takes_the_hub_changes_back(tmp_path: Path) -> None:
    garden = Garden(tmp_path)
    try:
        garden.run(FakeClaude(tend, {"summary": "no topics"}))
    except RuntimeError as exc:
        assert "expected format" in str(exc)
    else:
        raise AssertionError("a broken answer is an error")
    assert garden.changes() == [] and garden.store.worked_until() is None


def test_the_job_is_daily_and_quiet_without_notes(tmp_path: Path) -> None:
    from lifeos.core.git_sync import GitSync
    from lifeos.worker.jobs import build_jobs, talk_gardener_job
    from lifeos.worker.scheduler import Daily

    root = make_vault(tmp_path)
    settings = Settings(vault_root=root, session_secret="x" * 40, talk_gardener_at="03:30")
    jobs = {j.name: j for j in build_jobs(settings, GitSync(root, None))}
    assert isinstance(jobs["talk-gardener"].schedule, Daily)
    result = talk_gardener_job(settings, GitSync(root, None))()
    assert (result.status, result.message) == ("skipped", "no new talk notes")
    off = Settings(vault_root=root, session_secret="x" * 40)
    assert "talk-gardener" not in {j.name for j in build_jobs(off, GitSync(root, None))}
