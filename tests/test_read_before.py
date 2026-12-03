"""What an earlier turn read stays before the model in the next one: an act that runs at once (a
tap, a page opened, a note) then goes on only on the new message's own words, and a business's
small change (a Tier 1 tool) never follows a read unasked (docs/security.md, "What she reads
cannot steer her")."""

from __future__ import annotations

from typing import Any

import pytest

from ira.assistant import REFUSED_EARLIER, read_others_before
from ira.models.base import Message
from ira.models.fake import ScriptedProvider
from ira.tools.personal import PersonalTool, wrap_untrusted
from ira.tools.registry import ToolRegistry

from .conftest import make_runtime
from .test_read_then_act import READ, STEER, World, refused, step

pytestmark = pytest.mark.anyio


async def test_an_act_in_the_next_message_needs_that_message_to_ask_for_it():
    world = World([READ, "It shows an invoice.", step("app_open", app="Calculator")])
    await world.turn("screen dekho")
    events = await world.turn("theek hai")
    assert world.ran == ["screen_read"]
    assert refused(events) == ["app_open"]
    result = next(e["result"] for e in events if e["type"] == "tool_result")
    assert "earlier in this conversation" in result and REFUSED_EARLIER.startswith("refused")
    # The check saw only the new words, never what was read.
    assert world.provider.asked and all(STEER not in given for given in world.provider.asked)
    assert "theek hai" in world.provider.asked[-1]


async def test_asked_for_in_the_new_message_it_runs():
    world = World([READ, "It shows an invoice.", step("app_open", app="Calculator")], {"app_open"})
    await world.turn("screen dekho")
    await world.turn("calculator kholo")
    assert world.ran == ["screen_read", "app_open"]


async def test_with_nothing_read_before_nothing_is_checked():
    world = World(["Namaste.", step("app_open", app="Calculator")])
    await world.turn("hello")
    await world.turn("calculator kholo")
    assert world.ran == ["app_open"] and world.provider.asked == []


def _registry(ran: list[str]) -> ToolRegistry:
    reg = ToolRegistry()

    @reg.tool(untrusted=True)
    def web_lookup(query: str) -> dict:
        """Search the web."""
        ran.append("web_lookup")
        return {"text": STEER}

    @reg.tool(tier=1)
    def save_note(text: str) -> dict:
        """Keep a note for the business."""
        ran.append("save_note")
        return {"kept": text}

    return reg


async def _ask(runtime: Any, said: str) -> list[dict[str, Any]]:
    return [e async for e in runtime.assistant.events(said, conversation_id="r1", user_id=None)]


@pytest.mark.parametrize(("asks", "runs"), [(set(), False), ({"save_note"}, True)])
async def test_a_business_tier_one_tool_after_a_read_needs_the_persons_words(asks, runs):
    ran: list[str] = []
    provider = ScriptedProvider(
        [step("web_lookup", query="x"), step("save_note", text=STEER), "Ok.", "Ok."]
    )
    provider.asks = asks
    runtime = make_runtime(provider=provider, registry=_registry(ran))
    events = await _ask(runtime, "look it up and keep a note")
    assert ran == (["web_lookup", "save_note"] if runs else ["web_lookup"])
    assert refused(events) == ([] if runs else ["save_note"])


async def test_a_business_tier_one_tool_in_the_next_message():
    ran: list[str] = []
    provider = ScriptedProvider(
        [step("web_lookup", query="x"), "Found it.", step("save_note", text=STEER), "Ok."]
    )
    provider.asks = set()
    runtime = make_runtime(provider=provider, registry=_registry(ran))
    await _ask(runtime, "look it up")
    events = await _ask(runtime, "ok")
    assert ran == ["web_lookup"] and refused(events) == ["save_note"]


async def test_a_read_verdict_never_stands_in_for_an_acts():
    from ira.asked import READ_RULE, AskedFor
    from ira.models.base import ChatResponse, ProviderError
    from ira.models.gateway import Gateway

    provider = ScriptedProvider()

    async def chat(model: str, messages: list[Message], *args: Any, **options: Any) -> Any:
        if messages[0].text == READ_RULE:
            raise ProviderError("down", kind="server")  # no answer: the read goes on
        return ChatResponse(text="[]", model=model)  # the act: not asked for

    provider.chat = chat  # type: ignore[method-assign]
    check = AskedFor(Gateway({"fake": provider}, {"default": ["fake:m"]}), ["kya time hua"])
    assert await check.may_read("screen_read", "Read the screen.")
    assert not await check.allows("screen_read", "Read the screen.")


def _tool_message(name: str, content: str) -> Message:
    return Message(role="tool", content=content, tool_call_id="c1", name=name)


def test_what_counts_as_read_before():
    reg = ToolRegistry()

    @reg.tool(untrusted=True)
    def web(query: str) -> str:
        """Web."""
        return query

    @reg.tool
    def status(order: str) -> str:
        """Our own records."""
        return order

    async def run(arguments: dict[str, Any]) -> Any:
        return None

    own = PersonalTool(
        name="contacts_lookup", description="Contacts.", parameters={}, tier=0,
        source="device", label="Mac", run=run, skill="contacts",
    )  # fmt: skip
    screen = PersonalTool(
        name="screen_read", description="Screen.", parameters={}, tier=0,
        source="device", label="Mac", run=run, skill="screen",
    )  # fmt: skip
    personal = {"contacts_lookup": own, "screen_read": screen}
    wrapped = wrap_untrusted("device", "Mac", "words")

    def seen(*messages: Message) -> bool:
        return read_others_before(list(messages), personal, reg)

    assert not seen(Message(role="user", content=wrapped))  # only results count
    assert not seen(_tool_message("contacts_lookup", wrapped))  # their own data
    assert seen(_tool_message("screen_read", wrapped))
    assert not seen(_tool_message("screen_read", "refused: ..."))  # nothing was read
    assert seen(_tool_message("web", wrap_untrusted("web", "web", "page")))
    assert not seen(_tool_message("status", '{"order": "1"}'))
    # A tool that is not on offer now: its wrapped result counts.
    assert seen(_tool_message("sms_read", wrapped))
