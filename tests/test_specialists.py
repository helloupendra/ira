"""Specialists: routing, each job's tools, the tiers through a job, and off being today's path."""

from __future__ import annotations

import json
from typing import Any, get_args

import pytest

from ira.config import Settings, SpecialistName
from ira.feed import ON_SCREEN
from ira.models.base import ChatResponse, ToolCall
from ira.models.fake import ScriptedProvider
from ira.models.gateway import Gateway
from ira.runtime import build_runtime
from ira.specialists import CATALOGUE, ROUTER_RULE, Specialists, follows_on, score
from ira.tools.personal import PersonalTool
from ira.tools.registry import ToolRegistry

from .conftest import Clock, make_runtime

pytestmark = pytest.mark.anyio

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret


def call(name: str, arguments: dict[str, Any], call_id: str = "c1") -> ChatResponse:
    return ChatResponse(text="", tool_calls=[ToolCall(call_id, name, json.dumps(arguments))])


async def chosen(router: Specialists, text: str, conversation: str = "c", **kw: Any) -> str:
    return (await router.route(text, conversation, **kw)).specialist.id


# --- routing by words --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("what is nifty at right now?", "market"),
        ("show me the option chain for banknifty", "market"),
        ("latest nifty price", "market"),
        ("any news on Reliance today?", "news"),
        ("is the server healthy?", "desk"),
        ("how did the desk's morning check go", "desk"),
        ("remind me to call the bank at 9", "personal"),
        ("what is on my calendar tomorrow", "personal"),
        ("did CI pass on my pull request?", "github"),
        ("write a short poem about the rain", "general"),
        ("hello", "general"),
    ],
)
async def test_english_goes_to_its_job(text: str, expected: str):
    assert await chosen(Specialists(), text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("nifty ka bhav kya hai", "market"),
        ("bank nifty kahan hai", "market"),
        ("aaj ki khabar sunao", "news"),
        ("server theek hai kya?", "desk"),
        ("desk ke runs kitne hue aaj", "desk"),
        ("kal subah yaad dilana bank ko call karna", "personal"),
        ("kya kaam baaki hai", "personal"),
        ("mera PR merge hua kya?", "github"),
        ("निफ्टी का भाव", "market"),
        ("सर्वर ठीक है?", "desk"),
        ("mujhe ek kahani sunao", "general"),
    ],
)
async def test_hinglish_and_hindi_go_to_their_job(text: str, expected: str):
    assert await chosen(Specialists(), text) == expected


async def test_strong_words_outweigh_weak_ones():
    assert score("latest nifty price") == {"market": 3, "news": 1}
    assert score("nifty") == {"market": 2}
    assert score("ek kahani sunao") == {}


# --- follow-ups -----------------------------------------------------------------------------


async def test_a_follow_up_stays_with_the_job_that_answered():
    router = Specialists()
    assert await chosen(router, "nifty kitna hai") == "market"
    for text in ("aur kal ka?", "what about yesterday", "kitna gira?", "and last week"):
        assert await chosen(router, text) == "market", text
    assert await chosen(router, "is the server up?") == "desk"
    assert await chosen(router, "aur kal?") == "desk"


async def test_a_short_request_to_do_something_is_not_a_follow_up():
    router = Specialists()
    assert await chosen(router, "nifty kitna hai") == "market"
    # The market analyst has no device tools: "YouTube on karo" must not be stuck with it.
    assert await chosen(router, "YouTube on karo") == "general"


async def test_a_long_new_message_without_a_model_goes_to_general():
    router = Specialists()
    assert await chosen(router, "nifty kitna hai") == "market"
    text = "please write a polite message to the landlord asking him to fix the tap this week"
    assert await chosen(router, text) == "general"


async def test_follow_ups_end_after_a_while_and_per_conversation():
    clock = Clock()
    router = Specialists(clock=clock, follow_seconds=30 * 60)
    assert await chosen(router, "nifty kitna hai", "a") == "market"
    assert await chosen(router, "aur kal ka?", "b") == "general"  # another conversation
    clock.advance(31 * 60)
    assert await chosen(router, "aur kal ka?", "a") == "general"


def test_follow_up_words():
    assert follows_on("aur kal ka?") and follows_on("What about Friday's close")
    assert follows_on("kitna gira?")
    assert not follows_on("YouTube on karo")
    assert not follows_on("please write a polite message to the landlord about the tap")


# --- the screen, forwarded messages, and the model when words point two ways -----------------


async def test_the_feed_category_on_screen_places_a_message_without_words():
    router = Specialists()
    assert await chosen(router, "kya hua?", on_screen="GitHub") == "github"
    assert await chosen(router, "kya hua?", "m", on_screen="Market") == "market"
    assert await chosen(router, "kya hua?", "o", on_screen="Something else") == "general"
    # Words still win over the screen.
    assert await chosen(router, "server theek hai?", "s", on_screen="GitHub") == "desk"


async def test_a_forwarded_message_chooses_nothing():
    router = Specialists()
    assert await chosen(router, "nifty ka bhav batao", others=True) == "general"


def router_with_model(answer: Any) -> tuple[Specialists, ScriptedProvider, ScriptedProvider]:
    main, fast = ScriptedProvider(), ScriptedProvider([answer])
    gateway = Gateway(
        {"main": main, "quick": fast}, {"default": ["main:m"], "fast": ["quick:q"]}, store=None
    )
    return Specialists(gateway), main, fast


async def test_the_fast_tier_decides_only_when_words_point_two_ways():
    router, main, fast = router_with_model("desk")
    route = await router.route("server pe nifty ka data aa raha hai?", "c")
    assert (route.specialist.id, route.how) == ("desk", "model")
    assert len(fast.calls) == 1 and main.calls == []
    # It is given the message and the choices: nothing else the person keeps with Ira.
    system, user = fast.calls[0]["messages"]
    assert system.text == ROUTER_RULE
    assert "server pe nifty ka data aa raha hai?" in user.text
    assert "- desk:" in user.text and "- market:" in user.text and "- general:" in user.text
    assert fast.calls[0]["tools"] is None
    # Clear words never ask it.
    assert await chosen(router, "nifty kitna hai", "d") == "market"
    assert len(fast.calls) == 1


async def test_no_answer_from_the_model_is_general():
    router, _, fast = router_with_model("I think it is about the weather")
    assert await chosen(router, "server pe nifty ka data aa raha hai?") == "general"
    router, _, fast = router_with_model(RuntimeError("down"))
    assert await chosen(router, "server pe nifty ka data aa raha hai?") == "general"


def test_the_catalogue_and_the_config_name_the_same_jobs():
    assert {s.id for s in CATALOGUE} == set(get_args(SpecialistName))


# --- a job's tools --------------------------------------------------------------------------


@pytest.fixture
def desk_registry(ledger) -> ToolRegistry:
    reg = ToolRegistry()

    @reg.tool
    def desk_movers(index: str = "NIFTY") -> dict:
        """Today's biggest movers."""
        return {"index": index, "gainers": ["ABC"], "losers": ["XYZ"]}

    @reg.tool(untrusted=True)
    def trading_desk(question: str) -> str:
        """Ask the trading desk."""
        return "All runs fine."

    @reg.action(summary="Refund {amount} on order {order_id}")
    def refund(order_id: str, amount: int) -> dict:
        """Refund an order."""
        ledger.refunds.append((order_id, amount))
        return {"refunded": amount}

    @reg.action(summary="Restart the {service} service", tier=2)
    def restart_service(service: str) -> dict:
        """Restart one of the desk's services."""
        ledger.refunds.append(("restart", 0))
        return {"restarted": service}

    return reg


def personal(feed_seen: list[dict[str, Any]] | None = None) -> list[PersonalTool]:
    async def read_note(arguments: dict[str, Any]) -> Any:
        return {"title": "Work list", "text": "call the CA"}

    async def read_feed(arguments: dict[str, Any]) -> Any:
        if feed_seen is not None:
            feed_seen.append(arguments)
        return {"items": []}

    return [
        PersonalTool("note_read", "Read a note.", {"type": "object"}, 0, "ira", "Ira", read_note),
        PersonalTool(
            "feed_read", "Read the feed.", {"type": "object"}, 0, "feed", "Feed", read_feed
        ),
    ]


def specialist_runtime(provider: ScriptedProvider, registry: ToolRegistry, **kw: Any):
    runtime = make_runtime(provider=provider, registry=registry)
    user = runtime.accounts.create_user("owner@example.com", PASSWORD, "owner")
    runtime.assistant.specialists = Specialists(runtime.gateway, **kw)
    return runtime, user


def offered(provider: ScriptedProvider, index: int = 0) -> set[str]:
    return {t["name"] for t in provider.calls[index]["tools"] or []}


async def test_a_job_is_offered_only_its_own_tools(desk_registry):
    provider = ScriptedProvider(["NIFTY's movers: ABC up, XYZ down."])
    runtime, user = specialist_runtime(provider, desk_registry)
    runtime.assistant.personal_tools = lambda user_id: personal()
    reply = await runtime.assistant.ask("nifty movers today?", user_id=user.id)
    assert reply.specialist == "market"
    assert offered(provider) == {"desk_movers", "feed_read"}
    system = provider.calls[0]["messages"][0].text
    assert "Ira's market analyst" in system and "never say which part of her answers" in system


async def test_a_tool_outside_the_job_never_runs_even_if_the_model_calls_it(desk_registry, ledger):
    provider = ScriptedProvider(
        [
            call("refund", {"order_id": "A1", "amount": 500}),
            call("note_read", {"title": "Work list"}, "c2"),
            "I can only look at the market here.",
        ]
    )
    runtime, user = specialist_runtime(provider, desk_registry)
    runtime.guard.set_pin("4321", user_id=user.id, actor=user.email, channel="test")
    runtime.assistant.personal_tools = lambda user_id: personal()
    events = [e async for e in runtime.assistant.events("nifty movers?", user_id=user.id)]
    results = [e for e in events if e["type"] == "tool_result"]
    assert [r["ok"] for r in results] == [False, False]
    assert all("not one of its tools" in r["result"] for r in results)
    assert not any(e["type"] == "action" for e in events)  # nothing was even proposed
    assert ledger.refunds == []
    assert runtime.store.query("SELECT COUNT(*) AS n FROM pending_actions")[0]["n"] == 0
    logged = runtime.store.query("SELECT tool, outcome FROM tool_log ORDER BY id")
    assert [(r["tool"], r["outcome"]) for r in logged] == [("refund", "refused")]


async def test_a_job_reads_only_its_own_category_of_the_feed():
    seen: list[dict[str, Any]] = []
    provider = ScriptedProvider([call("feed_read", {"category": "Market"}), "Nothing new."])
    runtime, user = specialist_runtime(provider, ToolRegistry())
    runtime.assistant.personal_tools = lambda user_id: personal(seen)
    reply = await runtime.assistant.ask("did CI pass on my PR?", user_id=user.id)
    assert reply.specialist == "github"
    assert seen == [{"category": "GitHub"}]
    schema = next(t for t in provider.calls[0]["tools"] if t["name"] == "feed_read")
    assert "category" not in schema["parameters"].get("properties", {})


async def test_note_titles_go_only_to_the_jobs_that_read_notes():
    provider = ScriptedProvider(["NIFTY is up.", "You have one note."])
    runtime, user = specialist_runtime(provider, ToolRegistry())
    runtime.assistant.personal_tools = lambda user_id: personal()
    runtime.assistant.notes = lambda user_id: ["Garden plan (changed 1 Dec)"]
    await runtime.assistant.ask("nifty kitna hai", conversation_id="a", user_id=user.id)
    await runtime.assistant.ask("kya kaam baaki hai", conversation_id="b", user_id=user.id)
    market, personal_job = (c["messages"][0].text for c in provider.calls)
    assert "Garden plan" not in market
    assert "Garden plan" in personal_job


# --- the tiers hold through a job ---------------------------------------------------------


async def test_a_pin_action_a_job_may_call_still_waits_for_the_pin(desk_registry, ledger):
    provider = ScriptedProvider(
        [call("refund", {"order_id": "A1", "amount": 500}), "Needs your PIN."]
    )
    runtime, user = specialist_runtime(provider, desk_registry, extra_tools={"desk": ["refund"]})
    runtime.guard.set_pin("4321", user_id=user.id, actor=user.email, channel="test")
    reply = await runtime.assistant.ask("desk: refund order A1 for 500", user_id=user.id)
    assert reply.specialist == "desk"
    assert reply.action is not None and reply.action.tier == 3
    assert ledger.refunds == []
    assert runtime.guard.awaiting_yes("default", user.id) is None  # a yes is not enough
    wrong = await runtime.guard.confirm(reply.action.id, "0000", user_id=user.id, role="owner")
    assert wrong.status == "wrong_pin" and ledger.refunds == []
    done = await runtime.guard.confirm(reply.action.id, "4321", user_id=user.id, role="owner")
    assert done.status == "executed" and ledger.refunds == [("A1", 500)]


async def test_a_yes_carries_on_with_the_job_that_proposed(desk_registry, ledger):
    provider = ScriptedProvider(
        [call("restart_service", {"service": "sentinel"}), "Restart sentinel? Say yes.", "Done."]
    )
    runtime, user = specialist_runtime(
        provider, desk_registry, extra_tools={"desk": ["restart_service"]}
    )
    first = await runtime.assistant.ask("restart the sentinel service", user_id=user.id)
    assert first.specialist == "desk" and first.action is not None and first.action.tier == 2
    assert ledger.refunds == []
    after = await runtime.assistant.ask("haan", user_id=user.id)
    assert ledger.refunds == [("restart", 0)]
    assert after.specialist == "desk"
    assert len(provider.calls) == 3  # two rounds of the first turn, then the one after the yes
    assert offered(provider, 2) == offered(provider, 0)


async def test_a_job_that_read_others_words_cannot_propose(desk_registry, ledger):
    provider = ScriptedProvider(
        [
            call("trading_desk", {"question": "status?"}),
            call("restart_service", {"service": "sentinel"}, "c2"),
            "The desk says all runs are fine.",
        ]
    )
    runtime, user = specialist_runtime(
        provider, desk_registry, extra_tools={"desk": ["restart_service"]}
    )
    events = [e async for e in runtime.assistant.events("desk status?", user_id=user.id)]
    results = [e for e in events if e["type"] == "tool_result"]
    assert results[1]["ok"] is False and "refused" in results[1]["result"]
    assert not any(e["type"] == "action" for e in events)
    assert ledger.refunds == []


# --- off is today's path, and General is today's request ------------------------------------


def script() -> list[Any]:
    return [call("desk_movers", {"index": "NIFTY"}), "NIFTY movers: ABC up."]


async def run_turn(runtime, user_id: int, text: str, provider: ScriptedProvider):
    events = [e async for e in runtime.assistant.events(text, conversation_id="t", user_id=user_id)]
    return events, [([(m.role, m.text) for m in c["messages"]], c["tools"]) for c in provider.calls]


@pytest.mark.parametrize("text", ["nifty movers today?", "write a short poem about the rain"])
async def test_off_is_byte_for_byte_todays_path(desk_registry, tmp_path, text):
    """The whole server, built from ira.yaml with no specialists block and with one switched
    off: the same requests to the model, the same events, and no word of a specialist."""
    results = []
    for name, block in (("plain", None), ("off", {"enabled": False, "tools": {"desk": ["*"]}})):
        (tmp_path / name).mkdir()
        settings = Settings(data_dir=tmp_path / name, **({"specialists": block} if block else {}))
        runtime = build_runtime(settings, registry=desk_registry, load_tools=False)
        assert runtime.assistant.specialists is None
        provider = ScriptedProvider(script())
        runtime.gateway.providers["demo"] = provider
        user = runtime.accounts.create_user("owner@example.com", PASSWORD, "owner")
        runtime.assistant.clock = lambda: 1_800_000_000.0
        results.append(await run_turn(runtime, user.id, text, provider))
    assert results[0] == results[1]
    events, sent = results[0]
    assert "specialist" not in events[-1] and "specialist_label" not in events[-1]
    assert not any("answering as Ira's" in (words or "") for msgs, _ in sent for _, words in msgs)


async def test_general_sends_the_same_request_as_off(desk_registry):
    text = "write a short poem about the rain"
    runs = []
    for on in (False, True):
        provider = ScriptedProvider(script())
        runtime = make_runtime(provider=provider, registry=desk_registry)
        user = runtime.accounts.create_user("owner@example.com", PASSWORD, "owner")
        runtime.assistant.clock = lambda: 1_800_000_000.0
        runtime.assistant.personal_tools = lambda user_id: personal()
        if on:
            runtime.assistant.specialists = Specialists(runtime.gateway)
        runs.append(await run_turn(runtime, user.id, text, provider))
    (off_events, off_sent), (on_events, on_sent) = runs
    assert off_sent == on_sent
    assert on_events[-1]["specialist"] == "general"
    assert on_events[:-1] == off_events[:-1]


def test_the_config_switch_builds_the_router_or_nothing(tmp_path):
    off = build_runtime(Settings(data_dir=tmp_path), registry=ToolRegistry(), load_tools=False)
    assert off.assistant.specialists is None
    on = build_runtime(
        Settings(data_dir=tmp_path, specialists={"enabled": True, "tools": {"news": ["shop_*"]}}),
        registry=ToolRegistry(),
        load_tools=False,
    )
    router = on.assistant.specialists
    assert router is not None and router.by_id["news"].allows("shop_news")


async def test_the_fast_path_still_answers_before_any_routing():
    provider = ScriptedProvider()
    runtime, user = specialist_runtime(provider, ToolRegistry())
    seen: list[str] = []

    async def fake_route(text: str, conversation_id: str, **kw: Any) -> Any:
        seen.append(text)
        raise AssertionError("routed")

    runtime.assistant.specialists.route = fake_route  # type: ignore[method-assign]
    runtime.notes.save(user.id, "Work list", "1. call the CA")
    token = ON_SCREEN.set(None)
    try:
        reply = await runtime.assistant.ask("kya kaam baaki hai", user_id=user.id)
    finally:
        ON_SCREEN.reset(token)
    assert "call the CA" in reply.text and reply.specialist is None
    assert provider.calls == [] and seen == []
