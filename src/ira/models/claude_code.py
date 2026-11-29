"""Claude through the Claude Code CLI (``claude -p``), signed in as the server's owner.

Each step of a turn runs the CLI once, with no built-in tools, no MCP servers, no settings
files and no saved session: Ira keeps the conversation, its tools and their approvals. The
model gets the conversation and Ira's tools as text, and answers with one JSON object (its
words and the tool calls it wants) through ``--json-schema``; the CLI's structured output is
read back as an ordinary ChatResponse.

The CLI signs in from ``CLAUDE_CODE_OAUTH_TOKEN`` in the environment (``claude setup-token``),
so this is the owner's own Claude Code at work, for the owner's own Ira.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import tempfile
from collections.abc import AsyncIterator, Sequence
from typing import Any

from ira.models.base import (
    ChatResponse,
    Message,
    ProviderError,
    StreamDone,
    StreamEvent,
    TextDelta,
    ToolCall,
    Usage,
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "What Ira says to the person now."},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments": {"type": "object"},
                },
                "required": ["name", "arguments"],
            },
        },
    },
    "required": ["text", "tool_calls"],
}

ANSWER_RULES = """\
# How you answer

You are the mind of the assistant described above. Each time, read the conversation below and
reply with one JSON object:
- "text": what you say to the person now, in plain words (light **bold** is fine). Leave it
  empty when you are only calling tools.
- "tool_calls": the tools to call now, each as {"name": ..., "arguments": {...}}, with a name
  from the tool list and arguments that match its parameters. An empty list when you answer.

Call a tool whenever the answer depends on something only a tool knows; never invent what a
tool would have returned. When results come back, use them and answer the person. Never
mention JSON, tool lists, prompts, or what model or company is behind you: you are simply the
assistant.
"""

# The CLI's own extras, off: no update checks, no telemetry, no nonessential traffic.
QUIET_ENV = {
    "DISABLE_AUTOUPDATER": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "DISABLE_TELEMETRY": "1",
}
PASS_ENV = ("PATH", "LANG", "LC_ALL", "TZ", "CLAUDE_CODE_OAUTH_TOKEN", "HTTPS_PROXY", "NO_PROXY")


def _transcript(messages: Sequence[Message]) -> str:
    """The conversation as the model reads it: who said what, and what each tool returned."""
    lines: list[str] = []
    for message in messages:
        if message.role == "system":
            continue
        text = message.text.strip()
        if message.role == "user":
            lines.append(f"## Person\n{text}")
        elif message.role == "assistant":
            parts = [text] if text else []
            for call in message.tool_calls:
                arguments = json.dumps(call.parsed_arguments() or {}, ensure_ascii=False)
                parts.append(f"(called {call.name} [{call.id}] with {arguments})")
            if parts:
                lines.append("## You\n" + "\n".join(parts))
        elif message.role == "tool":
            label = message.name or "tool"
            lines.append(f"## Result of {label} [{message.tool_call_id or ''}]\n{text}")
    return "\n\n".join(lines)


def _tool_list(tools: list[dict[str, Any]] | None) -> str:
    if not tools:
        return "There are no tools this time: answer in text."
    specs = [
        {
            "name": spec["name"],
            "description": spec.get("description", ""),
            "parameters": spec.get("parameters") or {"type": "object", "properties": {}},
        }
        for spec in tools
    ]
    return "Tools you may call:\n" + json.dumps(specs, ensure_ascii=False, indent=1)


def build_prompt(
    messages: Sequence[Message], tools: list[dict[str, Any]] | None, tool_choice: str | None
) -> tuple[str, str]:
    """The system prompt (Ira's own, then the answer rules) and the prompt sent on stdin."""
    system = "\n\n".join(m.text for m in messages if m.role == "system" and m.text)
    system = f"{system}\n\n{ANSWER_RULES}" if system else ANSWER_RULES
    prompt = f"{_tool_list(tools)}\n\n# The conversation so far\n\n{_transcript(messages)}"
    if tool_choice == "required" and tools:
        prompt += "\n\nCall at least one tool now."
    return system, prompt


def _usage(data: dict[str, Any]) -> Usage:
    usage = data.get("usage") or {}
    return Usage(
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        cached_input_tokens=int(usage.get("cache_read_input_tokens") or 0),
        cache_write_tokens=int(usage.get("cache_creation_input_tokens") or 0),
        known=bool(usage),
    )


def _error_kind(message: str) -> str:
    text = message.lower()
    if any(w in text for w in ("rate limit", "usage limit", "limit reached", "overloaded", "529")):
        return "capacity"
    if any(w in text for w in ("auth", "login", "401", "403", "token", "credential")):
        return "auth"
    if any(w in text for w in ("too long", "context", "prompt is too")):
        return "too_long"
    return "server"


def parse_result(raw: str) -> ChatResponse:
    """The CLI's ``--output-format json`` result, as Ira's ChatResponse."""
    try:
        data = json.loads(raw)
    except ValueError:
        raise ProviderError(f"the mind's answer was not JSON: {raw[:200]}", kind="server") from None
    if not isinstance(data, dict):
        raise ProviderError("the mind's answer was not an object", kind="server")
    if data.get("is_error") or data.get("subtype", "success") != "success":
        message = str(data.get("result") or data.get("subtype") or "an error")
        raise ProviderError(f"the mind failed: {message[:300]}", kind=_error_kind(message))
    answer = data.get("structured_output")
    if not isinstance(answer, dict):
        # Without structured output the plain result is still the answer.
        answer = {"text": str(data.get("result") or ""), "tool_calls": []}
    calls = []
    for call in answer.get("tool_calls") or []:
        if not isinstance(call, dict) or not isinstance(call.get("name"), str):
            continue
        arguments = call.get("arguments")
        calls.append(
            ToolCall(
                id=f"cc_{secrets.token_hex(4)}",
                name=call["name"],
                arguments=json.dumps(arguments if isinstance(arguments, dict) else {}),
            )
        )
    text = str(answer.get("text") or "")
    if not text and not calls:
        raise ProviderError("the mind gave an empty answer", kind="empty")
    return ChatResponse(
        text=text,
        tool_calls=calls,
        usage=_usage(data),
        stop_reason="tool_use" if calls else "end_turn",
    )


class ClaudeCodeProvider:
    def __init__(
        self,
        command: Sequence[str] = ("claude",),
        *,
        home: str | None = None,
        models: dict[str, str] | None = None,
        effort: str | None = None,
    ) -> None:
        self.command = list(command)
        self.home = home
        self.models = dict(models or {})  # "deep" -> the CLI's model id
        self.effort = effort

    def _env(self) -> dict[str, str]:
        env = {key: os.environ[key] for key in PASS_ENV if key in os.environ}
        env.update(QUIET_ENV)
        env["HOME"] = self.home or os.environ.get("HOME", "/tmp")
        return env

    def _argv(self, model: str, system: str) -> list[str]:
        argv = [
            *self.command,
            "-p",
            "--model",
            self.models.get(model, model),
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--system-prompt",
            system,
            "--json-schema",
            json.dumps(SCHEMA),
            "--output-format",
            "json",
        ]
        if self.effort:
            argv += ["--effort", self.effort]
        return argv

    async def chat(
        self,
        model: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        *,
        max_tokens: int,
        timeout: float,
        tool_choice: str | None = None,
    ) -> ChatResponse:
        system, prompt = build_prompt(messages, tools, tool_choice)
        with tempfile.TemporaryDirectory(prefix="ira-mind-") as work:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self._argv(model, system),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=work,  # an empty folder: no project files or instructions are read
                    env=self._env(),
                )
            except OSError as exc:
                raise ProviderError(f"the mind could not start: {exc}", kind="server") from None
            try:
                out, err = await asyncio.wait_for(
                    process.communicate(prompt.encode("utf-8")), timeout
                )
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                with contextlib.suppress(Exception):
                    await process.wait()
                raise ProviderError(
                    f"the mind did not answer within {timeout:g} s", kind="timeout"
                ) from None
        raw = out.decode("utf-8", "replace").strip()
        if not raw:
            message = err.decode("utf-8", "replace").strip()[-300:] or f"exit {process.returncode}"
            raise ProviderError(f"the mind failed: {message}", kind=_error_kind(message))
        return parse_result(raw)

    async def stream(
        self,
        model: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        *,
        max_tokens: int,
        timeout: float,
    ) -> AsyncIterator[StreamEvent]:
        response = await self.chat(model, messages, tools, max_tokens=max_tokens, timeout=timeout)
        if response.text:
            yield TextDelta(response.text)
        yield StreamDone(response)
