"""The fast path (docs/fast-path.md): questions Ira knows are answered by one read-only tool, run
live, before any model; routes are learned only with consent, used once confirmed, and dropped
when they fail or the person says no; anything that asks for an action goes to the model."""

from __future__ import annotations

import datetime as dt
import json
import time
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from ira.channels.http import create_app
from ira.fastpath.words import SYMBOL, read, similarity
from ira.market import MarketError, find_quote
from ira.models.base import ChatResponse, ToolCall
from ira.models.fake import ScriptedProvider
from ira.tools.registry import ToolError, ToolRegistry

from .conftest import make_runtime

pytestmark = pytest.mark.anyio

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret
IST = ZoneInfo("Asia/Kolkata")
# Friday 4 Dec 2026, 14:06 in India; the feed's price is from 14:05 (08:35 UTC).
NOW = dt.datetime(2026, 12, 4, 14, 6, tzinfo=IST).timestamp()
AT = "2026-12-04T08:35:00Z"


def quotes(price: float | None = 25612.4, *, at: str = AT, live: bool = True) -> dict[str, Any]:
    def index(key: str, name: str, value: float | None) -> dict[str, Any]:
        return {
            "key": key,
            "name": name,
            "price": value,
            "changePercent": 0.32,
            "updatedUtc": at,
            "live": live,
        }

    return {
        "state": "open",
        "indices": [
            index("NIFTY", "NIFTY 50", price),
            index("BANKNIFTY", "BANK NIFTY", 54210.15),
            index("SENSEX", "SENSEX", 84120.0),
        ],
    }


class Feed:
    """The market feed, as a test sees it: each read counted, answered from the list in turn."""

    def __init__(self, *answers: dict[str, Any] | Exception) -> None:
        self.answers = list(answers)
        self.reads = 0

    async def get(self) -> dict[str, Any]:
        answer = self.answers[min(self.reads, len(self.answers) - 1)]
        self.reads += 1
        if isinstance(answer, Exception):
            raise answer
        return answer

    def symbols(self) -> list[str]:
        return ["NIFTY", "BANKNIFTY", "SENSEX"]

    async def aclose(self) -> None:
        pass


def quote_call(symbol: str) -> ChatResponse:
    return ChatResponse(
        text="", tool_calls=[ToolCall("q1", "market_quote", json.dumps({"symbol": symbol}))]
    )


class Desk:
    """One person's Ira with a market feed, notes, and a scripted model that must not be asked
    unless a test says so."""

    def __init__(
        self,
        script: list[Any] | None = None,
        *,
        feed: Feed | None = None,
        registry: ToolRegistry | None = None,
        reply_language: str = "en_hinglish",
        learning: tuple[str, ...] = (),
    ) -> None:
        self.provider = ScriptedProvider(list(script or []))
        self.runtime = make_runtime(provider=self.provider, registry=registry)
        self.runtime.market = feed or Feed(quotes())
        self.runtime.assistant.clock = lambda: NOW
        self.owner = self.runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
        settings = self.runtime.assistant.user_settings
        settings.set(self.owner.id, "timezone", "Asia/Kolkata")
        settings.set(self.owner.id, "reply_language", reply_language)
        if learning:
            settings.set(self.owner.id, "learning", True)
            settings.set(self.owner.id, "learning_sources", list(learning))

    @property
    def fast(self):
        return self.runtime.fast_path

    async def ask(self, text: str, channel: str = "api") -> list[dict[str, Any]]:
        return [
            event
            async for event in self.runtime.assistant.events(
                text, conversation_id="c1", channel=channel, actor="owner@example.com",
                user_id=self.owner.id,
            )
        ]  # fmt: skip

    def routes(self) -> list[dict[str, Any]]:
        return self.fast.routes(self.owner.id)


def done(events: list[dict[str, Any]]) -> dict[str, Any]:
    assert events[-1]["type"] == "done"
    return events[-1]


# Reading a question.


@pytest.mark.parametrize(
    "asked",
    [
        "what is current nifty price?",
        "What's the NIFTY level",
        "nifty ka bhav batao",
        "निफ्टी का भाव",
        "निफ़्टी का भाव?",
        "nifty 50 ka rate kya hai",
    ],
)
def test_one_question_in_three_languages_reads_the_same(asked: str):
    question = read(asked)
    assert question is not None and not question.acts
    assert question.tokens == {SYMBOL, "price"} and question.symbols == ("NIFTY",)


def test_amounts_symbols_and_actions_are_told_apart():
    assert read("nifty kitna hai").tokens == {SYMBOL, "amount"}
    assert read("Bank Nifty kahan hai?").symbols == ("BANKNIFTY",)
    assert read("nifty aur sensex kitna hai").symbols == ("NIFTY", "SENSEX")
    assert read("what is nifty").tokens == {SYMBOL}  # what it is, not where: no price word
    for acting in ("nifty becho", "schedule mein meeting add karo", "निफ्टी खरीदो", "set alarm"):
        assert read(acting).acts, acting
    assert read("kya kaam baaki hai?").tokens == read("what work is pending").tokens
    assert read("is the desk all right").tokens == read("desk theek hai?").tokens
    assert read(" ".join(["nifty"] * 13)) is None  # not a quick question
    assert similarity(frozenset({"a", "b"}), frozenset({"a", "b", "c"})) == pytest.approx(2 / 3)


def test_the_feed_s_quote_is_found_by_any_of_its_names():
    body = quotes()
    for asked in ("NIFTY", "nifty 50", "NIFTY50"):
        assert find_quote(body, asked)["key"] == "NIFTY"
    for asked in ("Bank Nifty", "NIFTY BANK", "banknifty"):
        assert find_quote(body, asked)["key"] == "BANKNIFTY"
    assert find_quote(body, "RELIANCE") is None


# Built-in routes: no model at all.


@pytest.mark.parametrize(
    ("asked", "answer"),
    [
        ("what is current nifty price?", "NIFTY 50 is at 25,612.40, +0.32%, as of 14:05 IST."),
        ("nifty kitna hai", "NIFTY 50 abhi 25,612.40 par hai, +0.32%, 14:05 IST tak."),
        # He asked never to get Devanagari: Hindi gets Hinglish in Latin letters.
        ("निफ्टी का भाव", "NIFTY 50 abhi 25,612.40 par hai, +0.32%, 14:05 IST tak."),
        ("bank nifty kahan hai?", "BANK NIFTY abhi 54,210.15 par hai, +0.32%, 14:05 IST tak."),
        ("sensex kya chal raha hai", "SENSEX abhi 84,120.00 par hai, +0.32%, 14:05 IST tak."),
    ],
)
async def test_prices_are_answered_without_a_model(asked: str, answer: str):
    desk = Desk()
    events = await desk.ask(asked)
    last = done(events)
    assert last["text"] == answer
    assert last["said_in"] == "fast path" and last["route"] == "seed:price"
    assert last["model"] is None and desk.provider.calls == []
    assert [e["name"] for e in events if e["type"] == "tool"] == ["market_quote"]
    assert last["fast_ms"] < 500  # milliseconds; a model turn takes seconds
    assert desk.runtime.market.reads == 1


async def test_a_person_who_writes_devanagari_gets_it_back():
    desk = Desk(reply_language="auto")
    assert done(await desk.ask("निफ्टी का भाव"))["text"] == (
        "NIFTY 50 अभी 25,612.40 पर है, +0.32%, 14:05 IST तक।"
    )


async def test_without_a_live_price_it_says_when_the_last_one_was():
    feed = Feed(quotes(25607.2, at="2026-11-27T09:59:00Z", live=False))
    desk = Desk(feed=feed)
    text = done(await desk.ask("what is the nifty price"))["text"]
    assert text == (
        "No live price for NIFTY 50 now. The last one was 25,607.20, +0.32%, at 15:29 IST on "
        "Fri 27 Nov."
    )
    assert "closed" not in text
    hinglish = done(await desk.ask("nifty kitna hai"))["text"]
    assert hinglish.startswith("NIFTY 50 ka abhi live price nahi hai. Last price 25,607.20 tha")


async def test_no_price_at_all_goes_to_the_model():
    desk = Desk(["The feed has no NIFTY price right now."], feed=Feed(quotes(None)))
    last = done(await desk.ask("nifty kitna hai"))
    assert last["said_in"] == "first" and len(desk.provider.calls) == 1


async def test_nothing_is_cached_each_question_reads_the_feed():
    desk = Desk(feed=Feed(quotes(25612.4), quotes(25640.0)))
    first = done(await desk.ask("nifty kitna hai"))["text"]
    second = done(await desk.ask("nifty kitna hai"))["text"]
    assert "25,612.40" in first and "25,640.00" in second
    assert desk.runtime.market.reads == 2
    assert desk.runtime.store.query("SELECT * FROM fast_routes") == []  # nor kept anywhere


async def test_the_answer_is_in_the_conversation_for_the_model_next_time():
    desk = Desk(["It went up a little since."])
    await desk.ask("nifty kitna hai")
    await desk.ask("aur usse pehle?")
    sent = desk.provider.calls[0]["messages"]
    assert [m.role for m in sent[1:]] == ["user", "assistant", "tool", "assistant", "user"]
    assert sent[2].tool_calls[0].name == "market_quote" and "25612.4" in sent[3].content


NOTES = {
    "Work list": "1. Ship the fast path\n2. Reply to Avery",
    "Schedule": "Mon: gym 7am\nTue: dentist 4pm",
    "Packing": "Charger, passport",
}


async def test_pending_work_and_the_schedule_come_from_their_notes():
    desk = Desk()
    for title, body in NOTES.items():
        desk.runtime.notes.save(desk.owner.id, title, body)
    work = done(await desk.ask("kya kaam baaki hai?"))
    assert work["route"] == "seed:work" and work["text"].startswith('Aapka note "Work list" (')
    assert work["text"].endswith("1. Ship the fast path\n2. Reply to Avery")
    schedule = done(await desk.ask("what is my schedule"))
    assert schedule["text"].startswith('Your note "Schedule", updated ')
    assert desk.provider.calls == []


async def test_two_notes_about_the_same_thing_are_for_the_model_to_choose():
    desk = Desk(["Two of your notes are about work."])
    desk.runtime.notes.save(desk.owner.id, "Work list", "a")
    desk.runtime.notes.save(desk.owner.id, "Office tasks", "b")
    assert done(await desk.ask("kya kaam baaki hai?"))["said_in"] == "first"


async def test_the_desk_check_asks_the_desk_s_own_tool_in_the_person_s_words():
    registry = ToolRegistry()
    asked: list[str] = []

    @registry.tool
    def trading_desk(question: str) -> dict:
        """Ask the trading desk about itself (read only)."""
        asked.append(question)
        return {"answer": "All 3 runs are fine; no incidents today.", "short": "All fine."}

    desk = Desk(registry=registry)
    last = done(await desk.ask("desk theek hai?"))
    assert last["text"] == "Trading desk: All 3 runs are fine; no incidents today."
    assert asked == ["desk theek hai?"] and desk.provider.calls == []
    spoken = done(await desk.ask("is the morning all right?", channel="voice"))
    assert spoken["text"] == "Trading desk: All fine."


# What never takes the fast path.


@pytest.mark.parametrize(
    "asked", ["nifty becho", "sensex ka order lagao", "work list mein add karo: call Avery"]
)
async def test_a_question_that_asks_for_an_action_goes_to_the_model(asked: str):
    desk = Desk(["I can't do that from here."])
    desk.runtime.notes.save(desk.owner.id, "Work list", "a")
    last = done(await desk.ask(asked))
    assert last["said_in"] != "fast path" and len(desk.provider.calls) == 1
    assert desk.runtime.market.reads == 0


async def test_unsure_questions_go_to_the_model():
    desk = Desk(["NIFTY is India's main index.", "Both are up.", "Sure.", "Nobody knows."])
    unsure = ("what is nifty", "nifty aur sensex kitna hai", "nifty ka chart dikhao")
    for asked in (*unsure, "where is nifty going"):  # the last asks for a forecast, not a price
        assert done(await desk.ask(asked))["said_in"] != "fast path", asked
    assert desk.runtime.market.reads == 0


async def test_a_tool_error_falls_through_to_the_model():
    desk = Desk(["The feed is down; try again soon."], feed=Feed(MarketError("down")))
    last = done(await desk.ask("nifty kitna hai"))
    assert last["said_in"] == "first" and last["text"] == "The feed is down; try again soon."
    assert desk.runtime.market.reads == 1  # tried once, then the model


async def test_switched_off_it_answers_nothing_itself():
    desk = Desk(["NIFTY is at 25,612."])
    desk.runtime.assistant.user_settings.set(desk.owner.id, "fast_path", False)
    assert done(await desk.ask("nifty kitna hai"))["said_in"] == "first"


# Learning.


def learned_script(*turns: str) -> list[Any]:
    """The model answering each question from market_quote."""
    script: list[Any] = []
    for symbol in turns:
        script += [quote_call(symbol), f"{symbol} is at its price."]
    return script


async def test_a_route_is_learned_only_with_consent():
    desk = Desk(learned_script("NIFTY", "NIFTY", "NIFTY"))
    await desk.ask("nifty ka scene kya hai")
    assert desk.routes() == []  # learning is off
    settings = desk.runtime.assistant.user_settings
    settings.set(desk.owner.id, "learning", True)
    settings.set(desk.owner.id, "learning_sources", ["phone", "feedback"])
    await desk.ask("nifty ka scene kya hai")
    assert desk.routes() == []  # on, but not from what they say
    settings.set(desk.owner.id, "learning_sources", ["conversation"])
    await desk.ask("nifty ka scene kya hai")
    (route,) = desk.routes()
    assert route["status"] == "candidate" and route["tool"] == "market_quote"
    assert route["pattern"] == f"{SYMBOL} scene" and route["arguments"] == {
        "symbol": {"slot": "symbol"}
    }
    assert route["language"] == "hinglish" and route["example"] == "nifty ka scene kya hai"


async def test_two_wordings_make_it_live_and_it_then_answers_without_a_model():
    desk = Desk(learned_script("NIFTY", "NIFTY", "BANKNIFTY"), learning=("conversation",))
    await desk.ask("nifty ka scene kya hai")
    await desk.ask("nifty ka scene kya hai")  # the same wording again proves nothing new
    assert desk.routes()[0]["status"] == "candidate"
    await desk.ask("bank nifty ka scene batao")  # its words differ, its tokens and call do not
    (route,) = desk.routes()
    assert route["status"] == "live" and route["wordings"] == 2 and route["seen"] == 3
    calls = len(desk.provider.calls)
    last = done(await desk.ask("sensex ka scene?"))
    assert last["said_in"] == "fast path" and last["route"] == route["id"]
    assert last["text"].startswith("SENSEX abhi 84,120.00 par hai")
    assert len(desk.provider.calls) == calls
    assert desk.routes()[0]["hits"] == 1


async def test_nothing_is_learned_from_a_seed_s_question_an_action_or_two_calls():
    desk = Desk(
        [
            *learned_script("NIFTY"),
            quote_call("NIFTY"),
            ChatResponse(
                text="", tool_calls=[ToolCall("q2", "market_quote", '{"symbol": "SENSEX"}')]
            ),
            "Both read.",
        ],
        learning=("conversation",),
    )
    desk.runtime.assistant.user_settings.set(desk.owner.id, "fast_path_seeds_off", ["price"])
    await desk.ask("nifty kitna hai")  # what a built-in route answers, had it been on
    await desk.ask("nifty ka scene batao aur sensex ka bhi")
    assert desk.routes() == []


async def learned(desk: Desk) -> dict[str, Any]:
    await desk.ask("nifty ka scene kya hai")
    await desk.ask("nifty ka scene batao")
    (route,) = desk.routes()
    assert route["status"] == "live"
    return route


async def test_a_learned_route_that_fails_is_demoted():
    feed = Feed(quotes(), quotes(), MarketError("down"))
    desk = Desk(
        [*learned_script("NIFTY", "NIFTY"), "The feed is down."],
        feed=feed,
        learning=("conversation",),
    )
    route = await learned(desk)
    last = done(await desk.ask("sensex ka scene?"))
    assert last["said_in"] == "first" and last["text"] == "The feed is down."
    (after,) = desk.routes()
    assert after["id"] == route["id"] and after["status"] == "demoted"
    assert after["failures"] == 1 and after["why"] == "down"  # the error, not its JSON


async def test_thumbs_down_demotes_and_only_a_thumbs_up_brings_it_back():
    desk = Desk(
        learned_script("NIFTY", "NIFTY", "SENSEX", "SENSEX", "SENSEX"),
        learning=("conversation", "feedback"),
    )
    route = await learned(desk)
    answer = done(await desk.ask("sensex ka scene?"))
    assert answer["said_in"] == "fast path"
    assert desk.fast.feedback(desk.owner.id, answer["message_id"], "down") == "demoted"
    assert desk.routes()[0]["status"] == "demoted"
    # Back to the model, and two new wordings are not enough after a no.
    await desk.ask("sensex ka scene?")
    await desk.ask("sensex ka scene kya hai")
    assert desk.routes()[0]["status"] == "demoted"
    model = done(await desk.ask("sensex ka scene batao"))
    assert model["said_in"] == "later"
    assert desk.fast.feedback(desk.owner.id, model["message_id"], "up") == "promoted"
    (after,) = desk.routes()
    assert after["id"] == route["id"] and after["status"] == "live"


async def test_a_thumbs_up_promotes_at_once_but_only_with_consent():
    desk = Desk(learned_script("NIFTY"), learning=("conversation",))
    model = done(await desk.ask("nifty ka scene kya hai"))
    assert desk.fast.feedback(desk.owner.id, model["message_id"], "up") is None  # thumbs off
    desk.runtime.assistant.user_settings.set(
        desk.owner.id, "learning_sources", ["conversation", "feedback"]
    )
    assert desk.fast.feedback(desk.owner.id, model["message_id"], "up") == "promoted"


async def test_a_thumbs_down_on_a_built_in_answer_switches_it_off():
    desk = Desk(["NIFTY is at 25,612."])
    answer = done(await desk.ask("nifty kitna hai"))
    assert desk.fast.feedback(desk.owner.id, answer["message_id"], "down") == "switched off"
    assert done(await desk.ask("nifty kitna hai"))["said_in"] == "first"


async def test_learned_routes_rest_while_learning_is_off():
    desk = Desk(learned_script("NIFTY", "NIFTY") + ["Asked the model."], learning=("conversation",))
    await learned(desk)
    desk.runtime.assistant.user_settings.set(desk.owner.id, "learning", None)
    assert done(await desk.ask("sensex ka scene?"))["said_in"] == "first"
    assert desk.routes()[0]["status"] == "live"  # kept, only not used


def read_note(title: str) -> ChatResponse:
    return ChatResponse(
        text="", tool_calls=[ToolCall("n1", "note_read", json.dumps({"title": title}))]
    )


async def test_a_note_s_title_is_a_slot_when_the_question_names_it():
    desk = Desk(
        [read_note("Office"), "Your office note says...", read_note("home"), "Your home note..."],
        learning=("conversation",),
    )
    for title, body in (("Office", "Badge, laptop"), ("Home", "Milk"), ("Packing", "Charger")):
        desk.runtime.notes.save(desk.owner.id, title, body)
    await desk.ask("office wala note padho")
    await desk.ask("home ka note dikhao")
    (route,) = desk.routes()
    assert route["status"] == "live" and route["arguments"] == {"title": {"slot": "title"}}
    assert route["pattern"] == "<title> notes"
    last = done(await desk.ask("packing wala note padho"))
    assert last["said_in"] == "fast path"
    assert last["text"].startswith('Aapka note "Packing"') and last["text"].endswith("Charger")


async def test_a_note_that_is_not_theirs_or_a_symbol_not_asked_teaches_nothing():
    desk = Desk(
        [
            read_note("Ghost"),
            "No such note.",
            quote_call("SENSEX"),
            "SENSEX is up.",
            quote_call("NIFTY"),
            "NIFTY is India's main index, at 25,612.",
        ],
        learning=("conversation",),
    )
    await desk.ask("ghost wala note padho")
    await desk.ask("nifty ka scene kya hai")  # the model read another symbol than the one named
    await desk.ask("what is nifty?")  # a symbol alone says too little to learn from
    assert desk.routes() == []


async def test_market_quote_names_what_the_feed_has_when_a_symbol_is_not_there():
    desk = Desk()
    (tool,) = desk.runtime.market_tools(desk.owner.id)
    with pytest.raises(ToolError, match="no price for RELIANCE; it has NIFTY 50, BANK NIFTY"):
        await tool.run({"symbol": "RELIANCE"})
    quote = await tool.run({"symbol": "nifty 50"})
    assert quote["updated"] == "2026-12-04T14:05:00+05:30" and quote["live"] is True


# Over HTTP: seen and removed by their owner only.


def signed_in(client: TestClient, email: str) -> dict[str, str]:
    body = {"email": email, "password": PASSWORD, "use_cookie": False}
    token = client.post("/v1/auth/login", json=body).json()["session_token"]
    return {"Authorization": f"Bearer {token}"}


async def test_the_owner_sees_switches_and_removes_routes_over_http():
    desk = Desk(learned_script("NIFTY", "NIFTY") + ["Asked the model."], learning=("conversation",))
    route = await learned(desk)
    desk.runtime.accounts.create_user("staff@example.com", PASSWORD, "staff")
    with TestClient(create_app(desk.runtime, start_channels=False)) as client:
        mine, theirs = (
            signed_in(client, "owner@example.com"),
            signed_in(client, "staff@example.com"),
        )
        view = client.get("/v1/me/fast-path", headers=mine).json()
        assert view["on"] is True and view["learning"] is True
        seeds = {seed["id"]: seed for seed in view["seeds"]}
        assert seeds["price"]["available"] and seeds["price"]["on"]
        assert not seeds["desk"]["available"]  # no trading desk tool here
        assert [r["id"] for r in view["routes"]] == [route["id"]]
        assert client.get("/v1/me/fast-path", headers=theirs).json()["routes"] == []
        gone = f"/v1/me/fast-path/routes/{route['id']}"
        assert client.delete(gone, headers=theirs).status_code == 404
        exported = client.get("/v1/me/export", headers=mine).json()["fast_path"]
        assert [r["id"] for r in exported] == [route["id"]]
        assert client.delete(gone, headers=mine).json() == {"ok": True}
        assert client.get("/v1/me/fast-path", headers=mine).json()["routes"] == []

        bad = client.patch("/v1/me/fast-path", json={"seeds": {"weather": False}}, headers=mine)
        assert bad.status_code == 400
        off = client.patch(
            "/v1/me/fast-path", json={"on": False, "seeds": {"price": False}}, headers=mine
        ).json()
        assert off["on"] is False and not {s["id"]: s for s in off["seeds"]}["price"]["on"]
        assert done(await desk.ask("nifty kitna hai"))["said_in"] == "first"
        on = client.patch("/v1/me/fast-path", json={"on": True}, headers=mine).json()
        assert on["on"] is True


async def test_a_thumb_over_http_reaches_the_route_and_delete_my_data_removes_routes():
    desk = Desk(learned_script("NIFTY", "NIFTY"), learning=("conversation", "feedback"))
    await learned(desk)
    answer = done(await desk.ask("sensex ka scene?"))
    with TestClient(create_app(desk.runtime, start_channels=False)) as client:
        mine = signed_in(client, "owner@example.com")
        thumb = {"message_id": answer["message_id"], "rating": "down"}
        assert client.post("/v1/me/feedback", json=thumb, headers=mine).json() == {"learned": True}
        assert desk.routes()[0]["status"] == "demoted"
        deleted = client.post("/v1/me/data/delete", json={"password": PASSWORD}, headers=mine)
        assert deleted.status_code == 200
    assert desk.routes() == []
    assert desk.runtime.store.query("SELECT * FROM fast_answers") == []


async def test_a_fast_answer_is_quick():
    """What the fast path costs: one feed read and a sentence, against a model's seconds."""
    desk = Desk()
    started = time.perf_counter()
    for _ in range(20):
        assert done(await desk.ask("nifty kitna hai"))["said_in"] == "fast path"
    each = (time.perf_counter() - started) / 20
    assert each < 0.25  # seconds, generously: a few milliseconds on a laptop
