"""The fast path and what others wrote (docs/security.md, "What she reads cannot steer her"): a
fast answer neither washes out an earlier read nor taints a turn that read nothing, a message
someone else wrote is never answered or learned from on the fast path, and a route is learned
only from a turn with nothing others wrote before the model."""

from __future__ import annotations

from typing import Any

import pytest

from ira.assistant import REFUSED_EARLIER, read_others_before
from ira.tools.personal import PersonalTool
from ira.tools.registry import ToolRegistry

from .test_fast_path import Desk, done, quote_call
from .test_read_then_act import STEER, refused, step

pytestmark = pytest.mark.anyio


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


async def test_a_fast_answer_does_not_wash_out_an_earlier_read():
    ran: list[str] = []
    desk = Desk(
        [step("web_lookup", query="x"), "Found it.", step("save_note", text=STEER), "Ok."],
        registry=_registry(ran),
    )
    desk.provider.asks = set()
    await desk.ask("look it up")
    fast = done(await desk.ask("nifty kitna hai"))
    assert fast["said_in"] == "fast path"
    history = desk.runtime.assistant.history("c1")
    assert read_others_before(history, {}, desk.runtime.assistant.registry)

    events = await desk.ask("ok")
    assert ran == ["web_lookup"] and refused(events) == ["save_note"]
    result = next(e["result"] for e in events if e["type"] == "tool_result")
    assert REFUSED_EARLIER in result


async def test_a_fast_answer_is_recorded_as_a_model_turn_s_read_of_her_own_data():
    ran: list[str] = []
    desk = Desk([step("save_note", text="call the bank"), "Kept."], registry=_registry(ran))
    desk.provider.asks = set()
    assert done(await desk.ask("nifty kitna hai"))["said_in"] == "fast path"
    # Her own feed's price is not others' words: the next act needs no check, as after a model
    # turn that called market_quote.
    await desk.ask("note: call the bank")
    assert ran == ["save_note"] and desk.provider.asked == []


async def test_only_reads_of_her_own_data_are_on_offer():
    desk = Desk(registry=_registry([]))

    async def run(arguments: dict[str, Any]) -> Any:
        return "channel text"

    feed_tool = PersonalTool(
        name="feed_items", description="The market feed's posts.", parameters={}, tier=0,
        source="feed", label="Market feed", run=run,
    )  # fmt: skip
    offered = desk.runtime.assistant.fast_tools(desk.owner.id, {"feed_items": feed_tool})
    assert "web_lookup" not in offered and "save_note" not in offered
    assert "feed_items" not in offered


async def _forwarded(desk: Desk, text: str) -> list[dict[str, Any]]:
    return [
        event
        async for event in desk.runtime.assistant.events(
            text, conversation_id="c1", channel="telegram", actor="owner@example.com",
            user_id=desk.owner.id, forwarded_from="Someone",
        )
    ]  # fmt: skip


async def test_a_forwarded_question_goes_to_the_model_not_the_fast_path():
    desk = Desk(["Someone asks where NIFTY is."])
    last = done(await _forwarded(desk, "nifty kitna hai"))
    assert last["said_in"] != "fast path" and len(desk.provider.calls) == 1
    assert desk.runtime.market.reads == 0


async def test_no_route_is_learned_from_a_forwarded_message():
    desk = Desk([quote_call("NIFTY"), "NIFTY is at its price."], learning=("conversation",))
    await _forwarded(desk, "nifty ka scene kya hai")
    assert desk.routes() == []


async def test_no_route_is_learned_after_others_words_were_read():
    ran: list[str] = []
    desk = Desk(
        [
            step("web_lookup", query="x"),
            "Found it.",
            quote_call("NIFTY"),
            "NIFTY is at its price.",
        ],
        registry=_registry(ran),
        learning=("conversation",),
    )
    await desk.ask("look it up")
    await desk.ask("nifty ka scene kya hai")
    assert ran == ["web_lookup"] and desk.routes() == []
