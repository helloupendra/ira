"""Modes over HTTP and in a turn: switched by voice or by hand, kept per person, and part
of the system prompt."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from ira.channels.http import create_app
from ira.market import MarketError, MarketFeed
from ira.modes import Mode

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret


def device_headers(runtime, user_id: int) -> dict[str, str]:
    code, _ = runtime.hub.devices.start_pairing(user_id, "android", "Pixel", [])
    token, _ = runtime.hub.devices.redeem(code)
    return {"Authorization": f"Bearer {token}"}


def test_a_mode_is_switched_by_hand_and_by_voice(registry):
    runtime = make_runtime(registry=registry)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    headers = device_headers(runtime, owner.id)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        assert client.get("/v1/me/mode", headers=headers).json()["mode"] == "sukoon"

        switched = client.put("/v1/me/mode", json={"mode": "market"}, headers=headers).json()
        assert switched["mode"] == "market" and switched["source"] == "hand"

        asked = client.post(
            "/v1/ask", json={"text": "Ira, kaam shuru", "conversation_id": "m1"}, headers=headers
        ).json()
        assert asked["text"] == "Kaam mode on."
        now = client.get("/v1/me/mode", headers=headers).json()
        assert now["mode"] == "kaam" and now["source"] == "voice"

        assert client.put("/v1/me/mode", json={"mode": "turbo"}, headers=headers).status_code == 422


def test_the_mode_joins_the_system_prompt(registry):
    runtime = make_runtime(registry=registry)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    assistant = runtime.assistant
    assert "Market mode" not in assistant.system_prompt(owner.id)
    assistant.modes.set(owner.id, Mode.MARKET, "hand")
    assert "numbers first" in assistant.system_prompt(owner.id)


def paired(runtime, user_id: int, kind: str, label: str) -> tuple[dict[str, str], int]:
    code, _ = runtime.hub.devices.start_pairing(user_id, kind, label, [])
    token, device = runtime.hub.devices.redeem(code)
    return {"Authorization": f"Bearer {token}"}, device.id


def test_a_switch_reaches_the_other_devices_and_the_web_app(registry):
    runtime = make_runtime(registry=registry)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    pixel, pixel_id = paired(runtime, owner.id, "android", "Pixel")
    mac, mac_id = paired(runtime, owner.id, "mac", "Mac")
    sent: list[tuple[dict, int | None]] = []

    async def send_to_person(user_id, frame, *, except_device=None):
        assert user_id == owner.id
        sent.append((frame, except_device))
        return 1

    runtime.hub.send_to_person = send_to_person
    web = runtime.hub.subscribe(owner.id)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        client.put("/v1/me/mode", json={"mode": "market"}, headers=pixel)
        frame, skipped = sent[-1]
        assert frame["type"] == "mode" and frame["mode"] == "market"
        assert frame["source"] == "hand" and skipped == pixel_id  # the Pixel switched itself
        assert web.get_nowait() == {"mode": frame}

        asked = client.post(
            "/v1/ask", json={"text": "Ira, let's start work", "conversation_id": "w"}, headers=mac
        ).json()
        assert asked["text"] == "Kaam mode on." and asked["mode"] == "kaam"
        frame, skipped = sent[-1]
        assert (frame["mode"], frame["source"], skipped) == ("kaam", "voice", mac_id)

        with client.stream(
            "POST",
            "/v1/ask/stream",
            json={"text": "Ira, sukoon", "conversation_id": "s"},
            headers=pixel,
        ) as response:
            events = [
                json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")
            ]
        assert events[-1]["type"] == "done" and events[-1]["mode"] == "sukoon"
        assert sent[-1][0]["mode"] == "sukoon"

        plain = client.post(
            "/v1/ask", json={"text": "Ira, market kaisa hai?", "conversation_id": "q"}, headers=mac
        ).json()
        assert plain["mode"] is None  # a question about the market switches nothing
        assert client.get("/v1/me/mode", headers=mac).json()["mode"] == "sukoon"


@pytest.mark.anyio
async def test_the_web_app_hears_a_switch_as_a_mode_event(tmp_path):
    from ira.channels.devices import my_event_stream
    from ira.modes import ModeState

    runtime = make_runtime(data_dir=tmp_path)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    session, _ = runtime.accounts.start_session(owner)

    class Request:
        headers = {"authorization": f"Bearer {session}"}
        cookies: dict[str, str] = {}

        async def is_disconnected(self) -> bool:
            return False

    who = runtime.accounts.principal(session)
    response = await my_event_stream(Request(), who, runtime)
    stream = response.body_iterator
    assert await anext(stream) == ": connected\n\n"
    await runtime.mode_changed(owner.id, ModeState(Mode.KAAM, "voice", 5.0))
    heard = await anext(stream)
    assert heard.startswith("event: mode\ndata: ")
    assert json.loads(heard.split("data: ", 1)[1]) == {
        "type": "mode",
        "mode": "kaam",
        "source": "voice",
        "since": 5.0,
        "until": None,
    }
    await stream.aclose()


QUOTES = {
    "state": "weekend",
    "chip": "Fri close",
    "indices": [{"key": "NIFTY", "name": "NIFTY 50", "price": 25607.2, "changePercent": -1.07}],
    "gift": None,
}


def feed(handler, **kwargs) -> MarketFeed:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return MarketFeed("https://prices.example/quotes", "k" * 32, client=client, **kwargs)


def test_market_mode_reads_the_configured_feed(registry):
    runtime = make_runtime(registry=registry)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    pixel = device_headers(runtime, owner.id)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=QUOTES)

    with TestClient(create_app(runtime, start_channels=False)) as client:
        missing = client.get("/v1/me/market", headers=pixel)
        assert missing.status_code == 404 and missing.json()["detail"] == "market feed not set up"

        runtime.market = feed(handler, clock=lambda: 100.0)
        assert client.get("/v1/me/market").status_code == 401
        first = client.get("/v1/me/market", headers=pixel)
        assert first.status_code == 200 and first.json() == QUOTES
        assert first.headers["cache-control"] == "no-store"
        assert client.get("/v1/me/market", headers=pixel).json() == QUOTES
        assert len(seen) == 1  # the second ask came from the cache
        assert seen[0].headers["X-Widget-Key"] == "k" * 32


@pytest.mark.anyio
async def test_a_feed_that_does_not_send_prices_is_an_error():
    answers = iter(
        [
            httpx.Response(401, json={"error": "key"}),
            httpx.Response(200, text="<html>"),
            httpx.Response(200, json={"state": "open"}),
            httpx.Response(200, json=QUOTES),
        ]
    )
    now = [0.0]
    market = feed(lambda request: next(answers), seconds=3.0, clock=lambda: now[0])
    for message in ("answered 401", "did not send JSON", "sent no indices"):
        with pytest.raises(MarketError, match=message):
            await market.get()
    assert await market.get() == QUOTES
    now[0] = 2.0
    assert await market.get() == QUOTES  # cached: the answers are used up
    await market.aclose()


@pytest.mark.anyio
async def test_a_feed_that_does_not_answer_names_no_key():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(MarketError) as raised:
        await feed(handler).get()
    assert "k" * 32 not in str(raised.value) and "ConnectError" in str(raised.value)


def test_a_switch_inside_a_sentence_goes_through_mode_switch(registry):
    from ira.models.base import ChatResponse, ToolCall
    from ira.models.fake import ScriptedProvider

    provider = ScriptedProvider(
        [
            ChatResponse(text="", tool_calls=[ToolCall("c1", "mode_switch", '{"mode": "market"}')]),
            "Market mode on. NIFTY 25,607.",
        ]
    )
    runtime = make_runtime(registry=registry, provider=provider)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    pixel, pixel_id = paired(runtime, owner.id, "android", "Pixel")
    sent: list[tuple[dict, int | None]] = []

    async def send_to_person(user_id, frame, *, except_device=None):
        sent.append((frame, except_device))
        return 1

    runtime.hub.send_to_person = send_to_person
    text = "Theek hai, main dekhta hoon. Ek kaam karo, mere liye market mode mein aa jao."
    with TestClient(create_app(runtime, start_channels=False)) as client:
        asked = client.post(
            "/v1/ask", json={"text": text, "conversation_id": "t"}, headers=pixel
        ).json()
        assert asked["mode"] == "market" and asked["tools_used"] == ["mode_switch"]
        assert client.get("/v1/me/mode", headers=pixel).json()["mode"] == "market"
        # Every device hears it, the one that asked too: the model may answer in words only.
        assert sent[-1][0]["mode"] == "market" and sent[-1][1] is None
        prompt = provider.calls[0]["messages"][0].text
        assert "Sukoon is on now" in prompt and "mode_switch" in prompt

        plain = client.post(
            "/v1/ask", json={"text": "aaj kya din hai", "conversation_id": "t2"}, headers=pixel
        ).json()
        assert plain["mode"] is None
