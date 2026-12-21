"""Model access for agents: the Messages API or Claude Code on the owner's subscription.

``billing:`` in the agent definition chooses (see :func:`default_llm`). Both offer the same
calls: ``research`` (text, with web search), ``lookup`` (structured, with web search) and
``parse`` (structured output).
"""

from __future__ import annotations

import base64
import logging
import shlex
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, cast

from pydantic import BaseModel, ValidationError

from lifeos.agents.claude_code import (
    DEFAULT_TIMEOUT,
    WEB_TOOLS,
    ApiRefused,
    CallResult,
    ClaudeCode,
    Refused,
    SubscriptionLimit,
)
from lifeos.agents.config import AgentDef
from lifeos.agents.team import AgentBlocked
from lifeos.core import tokens

log = logging.getLogger("lifeos.agents.llm")

MAX_CONTINUATIONS = 3

# USD per million tokens (input, output); cache writes cost 1.25× input, reads 0.05×.
PRICES = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-fable-5-1": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
WEB_SEARCH_USD = 0.01  # per search


# -- the model -----------------------------------------------------------------------------


@dataclass
class Usage:
    usd: float = 0.0  # billed API cost; 0 on the subscription
    searches: int = 0
    tokens: int = 0  # tokens processed (input, cache reads and writes, output)
    list_usd: float = 0.0  # subscription only: the API list price of the same calls
    limits: dict[str, float] = field(default_factory=dict)  # subscription utilisation, latest
    credential_expires_at: str | None = None  # subscription token, latest

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.usd + other.usd,
            self.searches + other.searches,
            self.tokens + other.tokens,
            self.list_usd + other.list_usd,
            other.limits or self.limits,
            other.credential_expires_at or self.credential_expires_at,
        )


@dataclass
class Conversation:
    """A conversation that goes on: the next ``parse`` with it continues where the last one
    ended, and the model keeps what it said and thought before. Lives as long as the run."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    messages: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])  # Messages API
    turns: int = 0  # calls made in it


class Llm(Protocol):
    def research(
        self, system: str, prompt: str, max_searches: int, effort: str
    ) -> tuple[str, Usage]: ...  # noqa: E501
    def lookup(
        self, system: str, prompt: str, schema: type[BaseModel], max_searches: int, effort: str
    ) -> tuple[Any, Usage]: ...  # a structured answer, looked up on the web
    def parse(
        self,
        system: str,
        prompt: str,
        schema: type[BaseModel],
        effort: str,
        images: list[bytes] | None = None,  # pictures the model looks at (PNG, JPEG, WebP, GIF)
        documents: list[bytes] | None = None,  # PDFs the model reads, e.g. a scanned handout
        *,
        conversation: Conversation | None = None,  # go on in this conversation
    ) -> tuple[Any, Usage]: ...


def image_type(data: bytes) -> str:
    """The media type of a picture the models accept, read from its first bytes."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    raise ValueError("not a PNG, JPEG, WebP or GIF picture")


def usage_usd(model: str, usage: Any) -> Usage:
    price_in, price_out = PRICES.get(model, PRICES["claude-opus-5-5"])
    tokens_in = getattr(usage, "input_tokens", 0) or 0
    written = getattr(usage, "cache_creation_input_tokens", 0) or 0
    read = getattr(usage, "cache_read_input_tokens", 0) or 0
    tokens_out = getattr(usage, "output_tokens", 0) or 0
    server = getattr(usage, "server_tool_use", None)
    searches = (getattr(server, "web_search_requests", 0) or 0) if server else 0
    usd = (
        tokens_in * price_in + written * price_in * 1.25 + read * price_in * 0.05
        + tokens_out * price_out
    ) / 1_000_000 + searches * WEB_SEARCH_USD  # fmt: skip
    return Usage(usd, searches, tokens_in + written + read + tokens_out)


def _booked(model: str, usage: Any) -> Usage:
    """Cost of one API response, also written to the token ledger."""
    used = usage_usd(model, usage)
    tokens.record(used.tokens, model, "api", used.usd)
    return used


class ModelRefused(RuntimeError):
    pass


class AnthropicLlm:
    """Messages API with server-side refusal fallbacks and prompt caching."""

    BETAS = ["server-side-fallback-2026-07-01"]

    def __init__(self, model: str, client: Any | None = None) -> None:
        import anthropic

        self.model = model
        self.client = client or anthropic.Anthropic()

    def _system(self, system: str) -> list[dict[str, Any]]:
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def research(
        self, system: str, prompt: str, max_searches: int, effort: str
    ) -> tuple[str, Usage]:  # noqa: E501
        tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}]
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        total = Usage()
        for _ in range(MAX_CONTINUATIONS + 1):
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=self._system(system),
                messages=messages,
                tools=tools,
                output_config={"effort": effort},
                betas=self.BETAS,
                fallbacks="default",
            )
            total += _booked(self.model, response.usage)
            if response.stop_reason == "refusal":
                raise ModelRefused("the model declined the research request")
            if response.stop_reason != "pause_turn":
                break
            messages = [messages[0], {"role": "assistant", "content": response.content}]
        # cited passages arrive as separate text blocks of one paragraph: join without gaps
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        return text.strip(), total

    def lookup(
        self, system: str, prompt: str, schema: type[BaseModel], max_searches: int, effort: str
    ) -> tuple[Any, Usage]:
        found, used = self.research(system, prompt, max_searches, effort)
        out, more = self.parse(
            "Put these findings into the required format. Add nothing that is not in them.",
            found, schema, "low",
        )  # fmt: skip
        return out, used + more

    def parse(
        self,
        system: str,
        prompt: str,
        schema: type[BaseModel],
        effort: str,
        images: list[bytes] | None = None,
        documents: list[bytes] | None = None,
        *,
        conversation: Conversation | None = None,
    ) -> tuple[Any, Usage]:
        content: Any = prompt
        if images or documents:
            content = [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.b64encode(pdf).decode("ascii")}}
                for pdf in documents or []
            ] + [
                {"type": "image", "source": {"type": "base64", "media_type": image_type(image),
                                             "data": base64.b64encode(image).decode("ascii")}}
                for image in images or []
            ] + [{"type": "text", "text": prompt}]  # fmt: skip
        earlier = conversation.messages if conversation is not None else []
        messages: list[dict[str, Any]] = [*earlier, {"role": "user", "content": content}]
        # streamed: long structured answers exceed the SDK's non-streaming time limit
        with self.client.beta.messages.stream(
            model=self.model,
            max_tokens=64000,
            system=self._system(system),
            messages=cast(Any, messages),
            output_format=schema,
            output_config={"effort": effort},
            betas=self.BETAS,
            fallbacks="default",
        ) as stream:
            response = stream.get_final_message()
        if response.stop_reason == "refusal":
            raise ModelRefused("the model declined the request")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("the answer was cut off (max_tokens)")
        if response.parsed_output is None:
            raise RuntimeError("the answer did not match the expected format")
        if conversation is not None:  # the answer as given, thinking included, goes on with it
            conversation.messages = [*messages, {"role": "assistant", "content": response.content}]
            conversation.turns += 1
        return response.parsed_output, _booked(self.model, response.usage)


class ClaudeCodeLlm:
    """The same calls through Claude Code, on the owner's subscription or the plan's API
    credits (:mod:`lifeos.agents.billing` picks per call).

    Research may use only web search and fetch; writing and reviewing get no tools and a
    JSON schema. When neither the subscription nor the credits answer, the ticket is blocked
    instead of failed.
    """

    RETRIES = 1  # extra attempts when the structured answer does not validate
    reads_files = True  # parse() takes ``tools`` and ``workdir``

    def __init__(self, model: str, cli: ClaudeCode | None = None) -> None:
        self.model = model
        self.cli = cli or ClaudeCode()

    def _call(self, **kwargs: Any) -> CallResult:
        try:
            return self.cli.call(model=self.model, **kwargs)
        except (SubscriptionLimit, ApiRefused) as exc:
            raise AgentBlocked(str(exc)) from exc
        except Refused as exc:
            raise ModelRefused(str(exc)) from exc

    @staticmethod
    def _usage(result: CallResult) -> Usage:
        return Usage(
            result.usd,  # billed only when the call went to the API credits
            result.searches,
            result.tokens,
            result.list_usd,
            dict(result.rate_limit.utilization) if result.rate_limit else {},
            result.credential_expires_at,
        )

    def research(
        self, system: str, prompt: str, max_searches: int, effort: str
    ) -> tuple[str, Usage]:  # noqa: E501
        result = self._call(
            system=system,
            prompt=prompt,
            effort=effort,
            tools=WEB_TOOLS,
            max_turns=2 * max_searches + 4,  # searches plus a few page fetches
        )
        return result.text.strip(), self._usage(result)

    def lookup(
        self, system: str, prompt: str, schema: type[BaseModel], max_searches: int, effort: str
    ) -> tuple[Any, Usage]:
        extra: dict[str, Any] = {"tools": WEB_TOOLS, "max_turns": 3 * max_searches + 6}
        return self._parse(system, prompt, schema, effort, extra)

    def parse(
        self,
        system: str,
        prompt: str,
        schema: type[BaseModel],
        effort: str,
        images: list[bytes] | None = None,
        documents: list[bytes] | None = None,
        tools: Sequence[str] = (),
        workdir: Path | None = None,
        max_turns: int | None = None,
        conversation: Conversation | None = None,
    ) -> tuple[Any, Usage]:
        """``tools`` with ``workdir``: the call may use these (read-only) file tools there
        before it answers. Not together with images, which need the working directory.
        ``conversation``: Claude Code keeps the session and the next call resumes it."""
        with tempfile.TemporaryDirectory(prefix="lifeos-images-") as tmp:
            extra: dict[str, Any] = {}
            if tools and workdir is not None and not (images or documents):
                extra = {"tools": tuple(tools), "workdir": workdir, "max_turns": max_turns or 40}
            if images or documents:
                # Claude Code sees images through its Read tool: the pages as files in an
                # otherwise empty working directory, and only Read allowed
                names = []
                for i, pdf in enumerate(documents or [], 1):
                    (Path(tmp) / f"document-{i}.pdf").write_bytes(pdf)
                    names.append(f"document-{i}.pdf")
                for i, image in enumerate(images or [], 1):
                    try:
                        suffix = image_type(image).split("/")[1]
                    except ValueError:
                        suffix = "png"
                    name = f"page-{i}.{suffix}"
                    (Path(tmp) / name).write_bytes(image)
                    names.append(name)
                prompt = (
                    "Look at these images with the Read tool first (in this order): "
                    + ", ".join(names)
                    + ".\n\n"
                    + prompt
                )
                extra = {"tools": ("Read",), "workdir": Path(tmp),
                         "max_turns": len(names) + 4}  # fmt: skip
            return self._parse(system, prompt, schema, effort, extra, conversation)

    def _parse(
        self, system: str, prompt: str, schema: type[BaseModel], effort: str,
        extra: dict[str, Any], conversation: Conversation | None = None,
    ) -> tuple[Any, Usage]:  # fmt: skip
        total = Usage()
        ask = prompt
        for attempt in range(self.RETRIES + 1):
            if conversation is not None:
                extra = extra | {"session": conversation.id, "resume": conversation.turns > 0}
            result = self._call(
                system=system,
                prompt=ask,
                effort=effort,
                schema=schema.model_json_schema(),
                **extra,
            )
            if conversation is not None:  # the session exists now, whatever the answer was
                conversation.turns += 1
            total += self._usage(result)
            try:
                if result.structured is None:
                    raise ValueError("no structured answer")
                return schema.model_validate(result.structured), total
            except (ValidationError, ValueError) as exc:
                problem = str(exc)
            log.warning("structured answer invalid (attempt %d): %s", attempt + 1, problem)
            ask = (
                f"{prompt}\n\nYour previous answer did not match the required format:\n"
                f"{problem[:2000]}\nAnswer again in the required format."
            )
        raise RuntimeError("the answer did not match the expected format")


@dataclass
class LlmSettings:
    eur_per_usd: float = 0.9
    claude_command: str = "claude"  # Claude Code, for billing: subscription
    claude_timeout: int = DEFAULT_TIMEOUT
    public_url: str = ""  # LifeOS for links in reports, e.g. to the review page


def default_llm(agent: AgentDef, settings: LlmSettings) -> Llm:
    """The model access the agent file asks for (``billing:``)."""
    if agent.billing == "subscription":
        cli = ClaudeCode(command=shlex.split(settings.claude_command),
                         timeout=settings.claude_timeout)  # fmt: skip
        return ClaudeCodeLlm(agent.model, cli)
    return AnthropicLlm(agent.model)
