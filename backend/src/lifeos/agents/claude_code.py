"""Model calls through Claude Code (``claude -p``), on the owner's Claude subscription or,
when :mod:`lifeos.agents.billing` says so, on the API credits that come with the plan.

Each call runs ``claude`` non-interactively in an empty temporary directory, without
settings, MCP servers, session files or project context. The caller decides which built-in
tools are available (none, or only web search and fetch for research), so the model can
only return text or structured data; files and board writes stay with the code.

**Which credential.** Claude Code bills to an API key whenever one is in its environment.
A subscription call therefore removes every ``ANTHROPIC_*`` and ``CLAUDE*`` variable except
the subscription token (``CLAUDE_CODE_OAUTH_TOKEN``, created with ``claude setup-token``) and
the config directory, and it stops the process as soon as Claude Code reports a credential
other than the subscription — before the first model request is answered. An API call gets
``ANTHROPIC_API_KEY`` instead of the subscription token and must report that key.

**Never standing still.** Before each call :func:`lifeos.agents.billing.choose` picks the
way. A call the subscription refuses at its limit is made again on the API, and an API call
refused for lack of credits again on the subscription — both only when the refused call had
not used a tool yet, so nothing it did is done twice.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lifeos.agents import billing
from lifeos.core import tokens

log = logging.getLogger("lifeos.agents.claude_code")

# Variables passed on to Claude Code; all other ANTHROPIC_* / CLAUDE* ones are removed.
KEEP_ENV = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")
SUBSCRIPTION_SOURCE = "none"  # init event `apiKeySource` when no API key is in use
WEB_TOOLS = ("WebSearch", "WebFetch")
FILE_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep")  # no Bash: the code applies changes
ALL_TOOLS = ("default",)  # every built-in tool, incl. the shell and the web
DEFAULT_TIMEOUT = 15 * 60


class ClaudeCodeError(RuntimeError):
    """The call failed: process error, API error, timeout or unexpected output."""


class NotSubscription(ClaudeCodeError):  # noqa: N818 - reads better at the raise site
    """Claude Code would bill an API key instead of the subscription."""


class SubscriptionLimit(ClaudeCodeError):  # noqa: N818
    """The subscription's usage limit is reached; the call was not answered."""

    def __init__(self, message: str, tool_uses: int = 0) -> None:
        super().__init__(message)
        self.tool_uses = tool_uses  # tools the call used before it was stopped


class ApiRefused(ClaudeCodeError):  # noqa: N818
    """The API did not answer an API call: credits used up (``gone``) or a rate limit."""

    def __init__(self, message: str, gone: bool, tool_uses: int = 0) -> None:
        super().__init__(message)
        self.gone = gone
        self.tool_uses = tool_uses


class Refused(ClaudeCodeError):  # noqa: N818
    """The model declined the request."""


@dataclass
class RateLimit:
    status: str = ""
    utilization: dict[str, float] = field(default_factory=dict)  # window -> 0..1
    resets_at: int | None = None  # unix seconds


@dataclass
class CallResult:
    text: str = ""
    structured: Any = None
    tokens: int = 0  # all tokens processed (input, cache reads and writes, output)
    list_usd: float = 0.0  # what the call would cost at API list prices (not billed)
    searches: int = 0
    rate_limit: RateLimit | None = None
    credential_expires_at: str | None = None
    tool_uses: list[dict[str, Any]] = field(default_factory=list)  # {"name", "input"} in order
    billing: str = billing.SUBSCRIPTION  # the way the call went
    usd: float = 0.0  # billed: the API price when it went to the API credits
    route: str = ""  # why it went that way


def clean_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for Claude Code: no API keys, no settings of a parent session."""
    source = os.environ if env is None else env
    return {
        k: v
        for k, v in source.items()
        if k in KEEP_ENV or not (k.startswith("ANTHROPIC") or k.startswith("CLAUDE"))
    }


class ClaudeCode:
    """Runs single ``claude -p`` calls; see the module docstring."""

    def __init__(
        self,
        command: Sequence[str] = ("claude",),
        timeout: int = DEFAULT_TIMEOUT,
        env: dict[str, str] | None = None,
    ) -> None:
        self.command = list(command)
        self.timeout = timeout
        source = dict(os.environ) if env is None else env
        self.env = clean_env(source)
        self.api_key = (source.get("ANTHROPIC_API_KEY") or "").strip()

    def _env(self, way: str) -> dict[str, str]:
        if way == billing.SUBSCRIPTION:
            return self.env
        env = {k: v for k, v in self.env.items() if k != "CLAUDE_CODE_OAUTH_TOKEN"}
        return env | {"ANTHROPIC_API_KEY": self.api_key}

    def call(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        effort: str,
        tools: Sequence[str] = (),
        schema: dict[str, Any] | None = None,
        max_turns: int | None = None,
        workdir: Path | None = None,
        unrestricted: bool = False,
        session: str | None = None,
        resume: bool = False,
    ) -> CallResult:
        """One call. ``workdir`` is where file tools work (default: an empty directory);
        Claude Code does not edit files outside its working directory without a prompt,
        which a non-interactive call never answers. ``unrestricted`` skips all permission
        prompts (``bypassPermissions``): every given tool may do anything the process may.
        ``session``: the call is kept as this conversation (a UUID); with ``resume`` it goes on
        where the last call of that conversation ended, with everything said before."""
        with tempfile.TemporaryDirectory(
            prefix="lifeos-claude-", ignore_cleanup_errors=True
        ) as tmp:
            if workdir is None:
                workdir = Path(tmp) / "work"
                workdir.mkdir()
            system_file = Path(tmp) / "system.md"
            system_file.write_text(system, encoding="utf-8")
            args = [
                *self.command,
                "-p",
                "--output-format", "stream-json",
                "--verbose",
                *(
                    ["--resume" if resume else "--session-id", session]
                    if session else ["--no-session-persistence"]
                ),
                "--setting-sources", "",
                "--strict-mcp-config",
                "--model", model,
                "--effort", effort,
                "--system-prompt-file", str(system_file),
                "--tools", ",".join(tools),
            ]  # fmt: skip
            if unrestricted:
                args += ["--permission-mode", "bypassPermissions"]
            elif tools:
                args += ["--allowedTools", ",".join(tools)]
            if schema is not None:
                args += ["--json-schema", json.dumps(schema)]
            if max_turns is not None:
                args += ["--max-turns", str(max_turns)]
            stderr = Path(tmp) / "stderr.txt"
            route = billing.choose(bool(self.api_key))
            if route.way == billing.API:
                try:
                    return self._run(args, prompt, workdir, stderr, model, billing.API, route)
                except ApiRefused as exc:
                    if exc.gone:
                        billing.note_credits_gone()
                    if exc.tool_uses:
                        raise
                    log.warning("API call refused (%s); on the subscription instead", exc)
                    args = _again(args, session, resume)
                    route = billing.Route(billing.SUBSCRIPTION, "API refused the call")
            try:
                return self._run(args, prompt, workdir, stderr, model, billing.SUBSCRIPTION, route)
            except SubscriptionLimit as exc:
                if exc.tool_uses or not billing.can_fall_back(bool(self.api_key)):
                    raise
                log.warning("%s On the API credits instead.", exc)
                again = billing.Route(billing.API, "subscription at its limit")
                return self._run(_again(args, session, resume), prompt, workdir, stderr, model,
                                 billing.API, again)  # fmt: skip

    def _run(
        self,
        args: list[str],
        prompt: str,
        workdir: Path,
        stderr_path: Path,
        model: str = "",
        way: str = billing.SUBSCRIPTION,
        route: billing.Route | None = None,
    ) -> CallResult:
        with stderr_path.open("w", encoding="utf-8") as stderr:
            try:
                proc = subprocess.Popen(
                    args,
                    cwd=workdir,
                    env=self._env(way),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=stderr,
                    text=True,
                    encoding="utf-8",
                )
            except OSError as exc:
                raise ClaudeCodeError(f"Claude Code cannot be started: {exc}") from exc
            timed_out = threading.Event()

            def kill_on_timeout() -> None:
                timed_out.set()
                proc.kill()

            timer = threading.Timer(self.timeout, kill_on_timeout)
            timer.start()
            writer = threading.Thread(target=_feed, args=(proc, prompt), daemon=True)
            writer.start()
            try:
                result = self._read(proc, model, way)
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
                writer.join(timeout=5)
        if timed_out.is_set():
            raise ClaudeCodeError(f"Claude Code did not finish within {self.timeout} s")
        if result is None:
            detail = stderr_path.read_text(encoding="utf-8").strip()[-500:]
            raise ClaudeCodeError(
                f"Claude Code ended without a result (exit {proc.returncode}): {detail}"
            )
        result.route = route.reason if route else ""
        return result

    def _read(
        self, proc: subprocess.Popen[str], model: str = "", way: str = billing.SUBSCRIPTION
    ) -> CallResult | None:
        assert proc.stdout is not None
        out = CallResult(billing=way)
        seen_init = False
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "system" and event.get("subtype") == "init":
                seen_init = True
                source = event.get("apiKeySource")
                if way == billing.SUBSCRIPTION and source != SUBSCRIPTION_SOURCE:
                    proc.kill()
                    raise NotSubscription(
                        f"Claude Code would not use the subscription (credential: {source}); "
                        "no API key may be visible to it."
                    )
                if way == billing.API and source in (None, SUBSCRIPTION_SOURCE):
                    proc.kill()
                    raise ClaudeCodeError("Claude Code would not use the API key it was given")
            elif not seen_init:
                proc.kill()
                raise ClaudeCodeError("Claude Code did not report its credential first")
            elif kind == "rate_limit_event":
                out.rate_limit = _rate_limit(event.get("rate_limit_info") or {})
            elif kind == "assistant":
                for block in (event.get("message") or {}).get("content") or []:
                    if block.get("type") != "tool_use":
                        continue
                    out.tool_uses.append({"name": block.get("name"), "input": block.get("input")})
                    if block.get("name") == "WebSearch":
                        out.searches += 1
            elif kind == "result":
                return _finish(out, event, model)
        return None


def _feed(proc: subprocess.Popen[str], prompt: str) -> None:
    try:
        assert proc.stdin is not None
        proc.stdin.write(prompt)
        proc.stdin.close()
    except (OSError, ValueError):
        pass  # the process ended early; reading reports why


def _rate_limit(info: dict[str, Any]) -> RateLimit:
    windows = info.get("unifiedWindows") or {}
    return RateLimit(
        status=str(info.get("status") or ""),
        utilization={
            name: float(w.get("utilization") or 0.0)
            for name, w in windows.items()
            if isinstance(w, dict)
        },
        resets_at=info.get("resetsAt"),
    )


def _again(args: list[str], session: str | None, resume: bool) -> list[str]:
    """The arguments for making a refused call again: a new conversation whose first call was
    refused may already exist, and then it is resumed instead of created."""
    if not session or resume or not _session_exists(session):
        return args
    i = args.index("--session-id")
    return [*args[:i], "--resume", *args[i + 1 :]]


def _session_exists(session: str) -> bool:
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    return root.is_dir() and any(root.glob(f"*/{session}.jsonl"))


def _finish(out: CallResult, event: dict[str, Any], model: str = "") -> CallResult:
    for usage in (event.get("modelUsage") or {}).values():
        out.tokens += sum(
            int(usage.get(k) or 0)
            for k in ("inputTokens", "outputTokens", "cacheReadInputTokens",
                      "cacheCreationInputTokens")
        )  # fmt: skip
        out.list_usd += float(usage.get("costUSD") or 0.0)
    out.credential_expires_at = event.get("credential_expires_at")
    out.text = str(event.get("result") or "")
    out.structured = event.get("structured_output")
    failed = bool(event.get("is_error")) or event.get("subtype") != "success"
    if out.billing == billing.API:
        out.usd, out.list_usd = out.list_usd, 0.0
        tokens.record(out.tokens, model, billing.API, out.usd)  # also when it failed below
        if failed:
            text = out.text.lower()
            gone = "credit" in text or "usage limit" in text or "billing" in text
            if gone or event.get("api_error_status") in (402, 429):
                raise ApiRefused(f"the API refused the call: {out.text[:200]}", gone,
                                 len(out.tool_uses))  # fmt: skip
    else:
        tokens.record(out.tokens, model, billing.SUBSCRIPTION)  # also when it failed below
    limited = out.rate_limit is not None and out.rate_limit.status not in ("", "allowed")
    hit = failed and (limited or event.get("api_error_status") == 429)
    if out.billing == billing.SUBSCRIPTION and (out.rate_limit is not None or hit):
        rate = out.rate_limit or RateLimit()
        billing.note_subscription(rate.utilization, hit, rate.resets_at)
    if failed:
        if out.billing == billing.SUBSCRIPTION and hit:
            raise SubscriptionLimit(_limit_message(out.rate_limit), len(out.tool_uses))
        detail = out.text or event.get("terminal_reason") or event.get("subtype")
        raise ClaudeCodeError(f"Claude Code reported an error: {detail}")
    if event.get("stop_reason") == "refusal":
        raise Refused("the model declined the request")
    return out


def _limit_message(rate: RateLimit | None) -> str:
    message = "The usage limit of the Claude subscription is reached"
    if rate and rate.resets_at:
        from datetime import UTC, datetime

        when = datetime.fromtimestamp(rate.resets_at, UTC).strftime("%Y-%m-%d %H:%M UTC")
        message += f" (resets {when})"
    return message + "."
