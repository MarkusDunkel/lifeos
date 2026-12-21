"""Claude Code calls (``claude -p``) against a fake ``claude`` executable."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel

from lifeos.agents.claude_code import (
    ClaudeCode,
    ClaudeCodeError,
    NotSubscription,
    SubscriptionLimit,
    clean_env,
)
from lifeos.agents.llm import Conversation
from lifeos.agents.team import AgentBlocked
from lifeos.modules.applications.writer import ClaudeCodeLlm

# A stand-in for `claude -p --output-format stream-json`: records how it was called and
# prints the events of the scenario in FAKE_SCENARIO.
FAKE = r"""
import json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
sys.stdin.reconfigure(encoding="utf-8")  # like claude; Windows defaults to the ANSI codepage
prompt = sys.stdin.read()
system = Path(args[args.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
record = Path(os.environ["FAKE_RECORD"])
calls = json.loads(record.read_text(encoding="utf-8")) if record.exists() else []
calls.append({"args": args, "prompt": prompt, "system": system, "cwd": os.getcwd(),
              "cwd_files": os.listdir("."),
              "env": sorted(k for k in os.environ if k.startswith(("ANTHROPIC", "CLAUDE")))})
record.write_text(json.dumps(calls), encoding="utf-8")
scenario = os.environ["FAKE_SCENARIO"]

def emit(event):
    print(json.dumps(event), flush=True)

if scenario == "crash":
    print("boom", file=sys.stderr)
    sys.exit(3)
on_api = "ANTHROPIC_API_KEY" in os.environ  # only an API call gets the key
source = "ANTHROPIC_API_KEY" if scenario == "api_key" or on_api else "none"
emit({"type": "system", "subtype": "init", "apiKeySource": source})
# sub_limit: the subscription refuses, the API answers; no_credits: the other way round
refused = (scenario == "sub_limit" and not on_api) or (scenario == "no_credits" and on_api)
if scenario == "slow":
    time.sleep(30)
status = "rejected" if scenario == "limit" or (refused and not on_api) else "allowed"
emit({"type": "rate_limit_event", "rate_limit_info": {"status": status, "resetsAt": 1800000000,
      "unifiedWindows": {"five_hour": {"utilization": 0.4}, "seven_day": {"utilization": 0.2}}}})
if not refused:
    emit({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "WebSearch", "input": {"query": "q"}},
        {"type": "tool_use", "name": "WebFetch", "input": {"url": "u"}}]}})
result = {"type": "result", "subtype": "success", "is_error": False, "result": "notes",
          "stop_reason": "end_turn", "credential_expires_at": "2027-01-01T00:00:00Z",
          "modelUsage": {"m": {"inputTokens": 10, "outputTokens": 20,
                               "cacheReadInputTokens": 30, "cacheCreationInputTokens": 40,
                               "costUSD": 0.5}}}
if scenario in ("limit", "error"):
    result.update(is_error=True, subtype="error_during_execution", result="it failed",
                  api_error_status=429 if scenario == "limit" else 500)
if refused:
    result.update(is_error=True, subtype="error_during_execution",
                  result="Credit balance is too low" if on_api else "limit reached",
                  api_error_status=400 if on_api else 429)
if scenario == "structured":
    answers = json.loads(os.environ["FAKE_ANSWERS"])
    result["structured_output"] = answers[min(len(calls), len(answers)) - 1]
emit(result)
"""


@pytest.fixture
def fake(tmp_path: Path):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE, encoding="utf-8")
    record = tmp_path / "calls.json"

    def make(scenario: str, timeout: int = 60, **extra: str) -> ClaudeCode:
        env = dict(os.environ)
        env.update(
            ANTHROPIC_API_KEY="must-not-leak",
            ANTHROPIC_BASE_URL="https://example.invalid",
            CLAUDECODE="1",
            CLAUDE_CODE_OAUTH_TOKEN="subscription-token",
            FAKE_SCENARIO=scenario,
            FAKE_RECORD=str(record),
            **extra,
        )
        return ClaudeCode(command=[sys.executable, str(script)], timeout=timeout, env=env)

    def calls() -> list[dict]:
        return json.loads(record.read_text(encoding="utf-8"))

    make.calls = calls  # type: ignore[attr-defined]
    return make


def test_clean_env_keeps_only_the_subscription_token():
    keep = {"CLAUDE_CODE_OAUTH_TOKEN": "o", "CLAUDE_CONFIG_DIR": "/c", "PATH": "/bin"}
    drop = {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "CLAUDECODE": "1"}
    env = clean_env(keep | drop)
    assert env == {"CLAUDE_CODE_OAUTH_TOKEN": "o", "CLAUDE_CONFIG_DIR": "/c", "PATH": "/bin"}


def test_call_passes_prompt_system_and_tools_without_api_key(fake):
    cli = fake("ok")
    result = cli.call(system="System ä", prompt="Prompt ü", model="m", effort="high",
                      tools=("WebSearch", "WebFetch"), max_turns=7)  # fmt: skip
    call = fake.calls()[0]
    assert call["prompt"] == "Prompt ü" and call["system"] == "System ä"
    assert call["env"] == ["CLAUDE_CODE_OAUTH_TOKEN"]
    assert call["cwd_files"] == []  # an empty working directory, no project context
    args = call["args"]
    assert args[args.index("--tools") + 1] == "WebSearch,WebFetch"
    assert args[args.index("--allowedTools") + 1] == "WebSearch,WebFetch"
    assert args[args.index("--model") + 1] == "m" and args[args.index("--effort") + 1] == "high"
    assert args[args.index("--max-turns") + 1] == "7"
    assert args[args.index("--setting-sources") + 1] == ""
    assert "--bare" not in args  # bare mode ignores the subscription token
    assert result.text == "notes"
    assert result.tokens == 100 and result.list_usd == 0.5 and result.searches == 1
    assert result.rate_limit.status == "allowed"
    assert result.rate_limit.utilization == {"five_hour": 0.4, "seven_day": 0.2}
    assert result.credential_expires_at == "2027-01-01T00:00:00Z"


def test_no_tools_and_schema(fake):
    fake("structured", FAKE_ANSWERS='[{"a": 1}]').call(
        system="s", prompt="p", model="m", effort="low", schema={"type": "object"}
    )
    args = fake.calls()[0]["args"]
    assert args[args.index("--tools") + 1] == ""
    assert "--allowedTools" not in args
    assert json.loads(args[args.index("--json-schema") + 1]) == {"type": "object"}


def test_api_key_credential_stops_the_call(fake):
    with pytest.raises(NotSubscription):
        fake("api_key").call(system="s", prompt="p", model="m", effort="low")


def test_limit_reached(fake):
    with pytest.raises(SubscriptionLimit, match="resets"):
        fake("limit").call(system="s", prompt="p", model="m", effort="low")


@pytest.mark.parametrize(("scenario", "message"), [
    ("error", "it failed"), ("crash", "exit 3"), ("slow", "did not finish"),
])  # fmt: skip
def test_failures(fake, scenario, message):
    with pytest.raises(ClaudeCodeError, match=message):
        fake(scenario, timeout=3).call(system="s", prompt="p", model="m", effort="low")


class Answer(BaseModel):
    value: int


def test_llm_parse_retries_an_invalid_answer(fake):
    llm = ClaudeCodeLlm("m", fake("structured", FAKE_ANSWERS='[{"value": "x"}, {"value": 3}]'))
    answer, usage = llm.parse("s", "p", Answer, "high")
    assert answer == Answer(value=3)
    assert usage.usd == 0 and usage.tokens == 200 and usage.list_usd == 1.0
    calls = fake.calls()
    assert len(calls) == 2 and "did not match the required format" in calls[1]["prompt"]


def test_a_conversation_goes_on_in_the_same_session(fake):
    llm = ClaudeCodeLlm("m", fake("structured", FAKE_ANSWERS='[{"value": 1}, {"value": 2}]'))
    talk = Conversation()
    llm.parse("s", "first", Answer, "high", conversation=talk)
    llm.parse("s", "points", Answer, "high", conversation=talk)
    first, second = (c["args"] for c in fake.calls())
    assert first[first.index("--session-id") + 1] == talk.id and "--resume" not in first
    assert second[second.index("--resume") + 1] == talk.id and "--session-id" not in second
    assert "--no-session-persistence" not in first + second and talk.turns == 2
    llm.parse("s", "alone", Answer, "high")
    assert "--no-session-persistence" in fake.calls()[2]["args"]  # one call, nothing kept


def test_llm_parse_gives_up(fake):
    llm = ClaudeCodeLlm("m", fake("structured", FAKE_ANSWERS='[{"value": "x"}]'))
    with pytest.raises(RuntimeError, match="expected format"):
        llm.parse("s", "p", Answer, "high")


def test_llm_limit_blocks_the_ticket(fake):
    with pytest.raises(AgentBlocked, match="usage limit"):
        ClaudeCodeLlm("m", fake("limit")).research("s", "p", 5, "medium")


def test_llm_research_uses_web_tools_only(fake):
    text, usage = ClaudeCodeLlm("m", fake("ok")).research("s", "p", 3, "medium")
    args = fake.calls()[0]["args"]
    assert args[args.index("--tools") + 1] == "WebSearch,WebFetch"
    assert args[args.index("--max-turns") + 1] == "10"
    assert text == "notes" and usage.searches == 1 and usage.usd == 0


def test_llm_lookup_answers_in_a_format_after_looking_on_the_web(fake):
    llm = ClaudeCodeLlm("m", fake("structured", FAKE_ANSWERS='[{"value": 3}]'))
    answer, _ = llm.lookup("s", "p", Answer, 4, "medium")
    args = fake.calls()[0]["args"]
    assert answer == Answer(value=3)
    assert args[args.index("--tools") + 1] == "WebSearch,WebFetch"
    assert args[args.index("--max-turns") + 1] == "18"


def test_llm_parse_shows_images_through_the_read_tool_only(fake):
    llm = ClaudeCodeLlm("m", fake("structured", FAKE_ANSWERS='[{"value": 3}]'))
    answer, _ = llm.parse("s", "check the layout", Answer, "high", images=[b"png1", b"png2"])
    assert answer == Answer(value=3)
    call = fake.calls()[0]
    args = call["args"]
    assert args[args.index("--tools") + 1] == "Read"
    assert args[args.index("--allowedTools") + 1] == "Read"
    assert sorted(call["cwd_files"]) == ["page-1.png", "page-2.png"]
    assert call["prompt"].startswith("Look at these images with the Read tool first")
    assert call["prompt"].endswith("check the layout")
    llm.parse("s", "p", Answer, "high")  # without images: no tools, as before
    args = fake.calls()[1]["args"]
    assert args[args.index("--tools") + 1] == ""


# -- the way a call goes: subscription or the plan's API credits -------------------------------


@pytest.fixture
def credits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """100 $ of API credits in a period that began a day ago (so they are not behind the
    even spread), a ledger and a billing state."""
    from datetime import timedelta

    from lifeos.agents import billing
    from lifeos.core import tokens

    monkeypatch.setattr(
        billing, "period", lambda now, day: (now - timedelta(days=1), now + timedelta(days=29))
    )
    monkeypatch.setitem(billing._config, "state", tmp_path / "billing.json")  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setitem(
        billing._config, "plan", billing.Plan(budget_usd=100.0, refresh_day=26, slack_usd=50.0)
    )  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setitem(tokens._config, "path", tmp_path / "tokens.jsonl")  # pyright: ignore[reportPrivateUsage]
    return billing


def test_fallback_to_the_api_after_the_limit(fake, credits):
    result = fake("sub_limit").call(system="s", prompt="p", model="m", effort="low")
    first, again = fake.calls()
    assert "ANTHROPIC_API_KEY" not in first["env"]  # the subscription first ...
    assert again["env"] == ["ANTHROPIC_API_KEY"]  # ... then the key, without the oauth token
    assert result.billing == "api" and result.usd == 0.5 and result.list_usd == 0.0
    assert result.route == "subscription at its limit"
    # the next call goes to the API directly: the subscription is known to be at its limit
    fake("ok").call(system="s", prompt="p", model="m", effort="low")
    assert fake.calls()[2]["env"] == ["ANTHROPIC_API_KEY"]
    ledger = [json.loads(x) for x in (credits._config["state"].parent / "tokens.jsonl")  # pyright: ignore[reportPrivateUsage]
              .read_text(encoding="utf-8").splitlines()]  # fmt: skip
    assert [x["billing"] for x in ledger] == ["subscription", "api", "api"]
    assert ledger[1]["usd"] == 0.5


def test_no_fallback_once_the_credits_are_spent(fake, credits):
    from lifeos.core import tokens

    tokens.record(10, "m", "api", 100.0)
    with pytest.raises(SubscriptionLimit):
        fake("sub_limit").call(system="s", prompt="p", model="m", effort="low")
    assert len(fake.calls()) == 1


def test_no_fallback_after_a_tool_was_used(fake, credits):
    with pytest.raises(SubscriptionLimit):  # the limit came after the tools: nothing twice
        fake("limit").call(system="s", prompt="p", model="m", effort="low")
    assert len(fake.calls()) == 1


def test_used_up_credits_send_the_call_back_to_the_subscription(fake, credits):
    from lifeos.agents.billing import note_subscription

    note_subscription({"five_hour": 0.95}, False, None)  # busy: relief goes to the API
    result = fake("no_credits").call(system="s", prompt="p", model="m", effort="low")
    first, again = fake.calls()
    assert first["env"] == ["ANTHROPIC_API_KEY"] and again["env"] == ["CLAUDE_CODE_OAUTH_TOKEN"]
    assert result.billing == "subscription"
    state = json.loads(credits._config["state"].read_text(encoding="utf-8"))  # pyright: ignore[reportPrivateUsage]
    assert state["credits_gone_until"]  # no more API calls this period
    fake("ok").call(system="s", prompt="p", model="m", effort="low")
    assert fake.calls()[2]["env"] == ["CLAUDE_CODE_OAUTH_TOKEN"]


def test_without_credits_configured_the_key_never_reaches_claude(fake):
    fake("ok").call(system="s", prompt="p", model="m", effort="low")
    assert fake.calls()[0]["env"] == ["CLAUDE_CODE_OAUTH_TOKEN"]


def test_llm_books_the_api_price_as_cost(fake, credits):
    llm = ClaudeCodeLlm("m", fake("sub_limit"))
    _, used = llm.research("s", "p", 2, "low")
    assert used.usd == 0.5 and used.list_usd == 0.0
