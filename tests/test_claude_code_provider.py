"""The claude_code provider: Claude Code's CLI as Ira's mind, with Ira keeping its tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from ira.models.base import Message, ProviderError, StreamDone, TextDelta, ToolCall
from ira.models.claude_code import ANSWER_RULES, ClaudeCodeProvider, build_prompt

pytestmark = pytest.mark.anyio

# A stand-in for the `claude` CLI: it records how it was called and answers by the prompt.
FAKE = r"""
import json, os, sys
prompt = sys.stdin.read()
args = sys.argv[1:]
record = {"args": args, "prompt": prompt, "home": os.environ.get("HOME"),
          "token": os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), "cwd": os.getcwd(),
          "cwd_files": os.listdir(os.getcwd())}
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "record.json"), "w") as f:
    json.dump(record, f)
usage = {"input_tokens": 12, "output_tokens": 3, "cache_read_input_tokens": 100}
if "LIMIT" in prompt:
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                      "result": "Claude AI usage limit reached|1764400000"}))
elif "CRASH" in prompt:
    sys.stderr.write("Invalid API key - Please run /login\n"); sys.exit(1)
elif "SLEEP" in prompt:
    import time; time.sleep(5)
elif "CALL" in prompt:
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "usage": usage,
                      "structured_output": {"text": "", "tool_calls": [
                          {"name": "mode_switch", "arguments": {"mode": "market"}}]}}))
else:
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "usage": usage,
                      "structured_output": {"text": "Namaste!", "tool_calls": []}}))
"""

TOOLS = [
    {
        "name": "mode_switch",
        "description": "Switch Ira's mode.",
        "parameters": {"type": "object", "properties": {"mode": {"type": "string"}}},
    }
]


@pytest.fixture
def mind(tmp_path, monkeypatch):
    script = tmp_path / "claude.py"
    script.write_text(FAKE, encoding="utf-8")
    record = tmp_path / "record.json"  # the fake writes it beside itself: it gets no other env
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-test")  # pragma: allowlist secret
    provider = ClaudeCodeProvider(
        [sys.executable, str(script)],
        home=str(tmp_path / "home"),
        models={"deep": "claude-opus-5-5"},
        effort="medium",
    )
    return provider, record


def said(text: str) -> list[Message]:
    return [Message(role="system", content="You are Ira."), Message(role="user", content=text)]


async def test_an_answer_comes_back_as_text(mind):
    provider, record = mind
    response = await provider.chat("deep", said("namaste"), TOOLS, max_tokens=100, timeout=30)
    assert response.text == "Namaste!" and response.tool_calls == []
    assert response.usage.input_tokens == 12 and response.usage.cached_input_tokens == 100
    seen = json.loads(Path(record).read_text())
    args = seen["args"]
    # The short name maps to the CLI's model; no built-in tools, settings, MCP or saved session.
    assert args[args.index("--model") + 1] == "claude-opus-5-5"
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args
    assert args[args.index("--effort") + 1] == "medium"
    system = args[args.index("--system-prompt") + 1]
    assert system.startswith("You are Ira.") and ANSWER_RULES.strip() in system
    # Signed in from the environment, in its own home, in an empty folder.
    assert seen["token"] == "sk-ant-oat01-test"  # pragma: allowlist secret
    assert seen["home"].endswith("home") and seen["cwd_files"] == []
    assert '"mode_switch"' in seen["prompt"] and "namaste" in seen["prompt"]


async def test_tool_calls_come_back_for_ira_to_run(mind):
    provider, _ = mind
    response = await provider.chat("deep", said("CALL"), TOOLS, max_tokens=100, timeout=30)
    assert response.text == "" and len(response.tool_calls) == 1
    call = response.tool_calls[0]
    assert call.name == "mode_switch" and call.parsed_arguments() == {"mode": "market"}
    assert call.id.startswith("cc_") and response.stop_reason == "tool_use"


async def test_the_transcript_carries_calls_and_results(mind):
    provider, record = mind
    history = [
        *said("market mode please"),
        Message(
            role="assistant",
            content="",
            tool_calls=[ToolCall("cc_1", "mode_switch", '{"mode": "market"}')],
        ),
        Message(role="tool", content='{"switched": true}', tool_call_id="cc_1", name="mode_switch"),
    ]
    await provider.chat("deep", history, TOOLS, max_tokens=100, timeout=30)
    prompt = json.loads(Path(record).read_text())["prompt"]
    assert "## Person\nmarket mode please" in prompt
    assert '(called mode_switch [cc_1] with {"mode": "market"})' in prompt
    assert '## Result of mode_switch [cc_1]\n{"switched": true}' in prompt


async def test_a_usage_limit_is_a_capacity_error(mind):
    provider, _ = mind
    with pytest.raises(ProviderError) as raised:
        await provider.chat("deep", said("LIMIT"), TOOLS, max_tokens=100, timeout=30)
    assert raised.value.kind == "capacity"


async def test_a_signed_out_cli_is_an_auth_error(mind):
    provider, _ = mind
    with pytest.raises(ProviderError) as raised:
        await provider.chat("deep", said("CRASH"), TOOLS, max_tokens=100, timeout=30)
    assert raised.value.kind == "auth"


async def test_a_slow_answer_times_out(mind):
    provider, _ = mind
    with pytest.raises(ProviderError) as raised:
        await provider.chat("deep", said("SLEEP"), TOOLS, max_tokens=100, timeout=1)
    assert raised.value.kind == "timeout"


async def test_streaming_gives_the_whole_answer_then_done(mind):
    provider, _ = mind
    events = [e async for e in provider.stream("deep", said("hi"), TOOLS, max_tokens=9, timeout=30)]
    assert isinstance(events[0], TextDelta) and events[0].text == "Namaste!"
    assert isinstance(events[-1], StreamDone) and events[-1].response.text == "Namaste!"


def test_a_required_tool_is_asked_for_in_words():
    _, prompt = build_prompt(said("x"), TOOLS, "required")
    assert prompt.endswith("Call at least one tool now.")
    _, prompt = build_prompt(said("x"), None, "required")
    assert "There are no tools this time" in prompt and "Call at least one" not in prompt


def test_the_runtime_builds_it_from_config():
    from ira.config import ProviderConfig
    from ira.runtime import build_provider

    cfg = ProviderConfig(
        type="claude_code",
        command=["/opt/claude"],
        home="/var/lib/x",
        models={"quick": "claude-haiku-5-5"},
    )
    provider = build_provider("ira", cfg, None)
    assert isinstance(provider, ClaudeCodeProvider)
    assert provider.command == ["/opt/claude"] and provider.models["quick"] == "claude-haiku-5-5"
