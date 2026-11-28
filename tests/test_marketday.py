"""Market mode's offer before the open and step back after the close."""

from __future__ import annotations

import datetime as dt

import pytest

from ira.market import MarketError
from ira.marketday import IST, MarketDay, close_of, next_moment
from ira.modes import Mode

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret


def ist(*parts: int) -> float:
    return dt.datetime(*parts, tzinfo=IST).timestamp()


def test_the_moments_fall_on_weekdays_in_india():
    # Friday 27 Nov 2026, 08:00 IST: the offer at 09:10, then the step back at 15:35.
    assert next_moment(ist(2026, 11, 27, 8, 0)) == (ist(2026, 11, 27, 9, 10), "open")
    assert next_moment(ist(2026, 11, 27, 9, 10)) == (ist(2026, 11, 27, 15, 35), "close")
    # Friday evening and the weekend: Monday's offer.
    assert next_moment(ist(2026, 11, 27, 16, 0)) == (ist(2026, 11, 30, 9, 10), "open")
    assert next_moment(ist(2026, 11, 29, 3, 30)) == (ist(2026, 11, 30, 9, 10), "open")
    assert close_of(ist(2026, 11, 30, 9, 10)) == ist(2026, 11, 30, 15, 30)


class Feed:
    def __init__(self, state: str | None) -> None:
        self.state = state

    async def get(self) -> dict:
        if self.state is None:
            raise MarketError("the market feed answered 502")
        return {"state": self.state, "indices": []}


def day_with(state: str | None, now: float):
    runtime = make_runtime()
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    code, _ = runtime.hub.devices.start_pairing(owner.id, "android", "Pixel", [])
    runtime.hub.devices.redeem(code)
    runtime.accounts.create_user("guest@example.com", PASSWORD, "staff")  # no device: no card
    runtime.market = Feed(state)
    runtime.assistant.clock = lambda: now
    sent: list[dict] = []

    async def send_to_person(user_id, frame, *, except_device=None):
        assert user_id == owner.id
        sent.append(frame)
        return 1

    runtime.hub.send_to_person = send_to_person
    web = runtime.hub.subscribe(owner.id)
    return runtime, owner, MarketDay(runtime, clock=lambda: now), sent, web


@pytest.mark.anyio
async def test_on_a_trading_morning_ira_offers_market_mode():
    runtime, owner, day, sent, web = day_with("preopen", ist(2026, 11, 30, 9, 10))
    assert await day.at_open() == 1
    assert sent == [
        {
            "type": "mode_suggestion",
            "mode": "market",
            "text": "Market khulne wala hai. Market mode on karun?",
            "daily": True,
        }
    ]
    assert web.get_nowait() == {"mode_suggestion": sent[0]}
    assert runtime.assistant.modes.get(owner.id).mode is Mode.SUKOON  # only offered


@pytest.mark.anyio
@pytest.mark.parametrize("state", ["holiday", "weekend", None])
async def test_no_offer_on_a_day_the_feed_does_not_vouch_for(state):
    _, _, day, sent, _ = day_with(state, ist(2026, 11, 30, 9, 10))
    assert await day.at_open() == 0 and sent == []


@pytest.mark.anyio
async def test_roz_khud_karo_switches_by_itself_until_the_close():
    now = ist(2026, 11, 30, 9, 10)
    runtime, owner, day, sent, _ = day_with("preopen", now)
    modes = runtime.assistant.modes
    modes.set_daily(owner.id, True)
    await day.at_open()
    state = modes.get(owner.id)
    assert (state.mode, state.source, state.until) == (Mode.MARKET, "context", close_of(now))
    assert sent[-1]["type"] == "mode" and sent[-1]["mode"] == "market"

    # In the middle of work, it only offers.
    modes.set(owner.id, Mode.KAAM, "voice")
    await day.at_open()
    assert sent[-1]["type"] == "mode_suggestion"
    assert modes.get(owner.id).mode is Mode.KAAM


@pytest.mark.anyio
async def test_after_the_close_market_mode_steps_back():
    runtime, owner, day, sent, _ = day_with("evening", ist(2026, 11, 30, 15, 35))
    modes = runtime.assistant.modes
    modes.set(owner.id, Mode.KAAM, "hand")
    modes.set(owner.id, Mode.MARKET, "voice")
    assert await day.at_close() == 1
    assert sent[-1] == {
        "type": "mode_suggestion",
        "mode": "kaam",
        "text": "Aaj ki trading poori. Wapas Kaam mode mein chalein?",
        "daily": False,
    }
    assert modes.get(owner.id).mode is Mode.MARKET  # an offer, never a switch


@pytest.mark.anyio
async def test_a_daily_market_mode_ends_with_the_close_on_every_client():
    now = [ist(2026, 11, 30, 9, 10)]
    runtime, owner, _, sent, _ = day_with("preopen", now[0])
    runtime.assistant.clock = lambda: now[0]
    day = MarketDay(runtime, clock=lambda: now[0])
    runtime.assistant.modes.set_daily(owner.id, True)
    await day.at_open()
    now[0] = ist(2026, 11, 30, 15, 35)
    await day.at_close()
    assert sent[-1]["type"] == "mode" and sent[-1]["mode"] == "sukoon"


def test_the_daily_switch_over_http(registry):
    from fastapi.testclient import TestClient

    from ira.channels.http import create_app

    runtime = make_runtime(registry=registry)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    code, _ = runtime.hub.devices.start_pairing(owner.id, "android", "Pixel", [])
    token, _ = runtime.hub.devices.redeem(code)
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app(runtime, start_channels=False)) as client:
        assert client.get("/v1/me/mode", headers=headers).json()["market_daily"] is False
        on = client.put("/v1/me/mode/daily", json={"market": True}, headers=headers).json()
        assert on["market_daily"] is True and on["mode"] == "sukoon"
        assert client.get("/v1/me/mode", headers=headers).json()["market_daily"] is True


@pytest.mark.anyio
async def test_the_web_app_hears_an_offer_as_a_mode_suggestion_event(tmp_path):
    import json

    from ira.channels.devices import my_event_stream

    runtime = make_runtime(data_dir=tmp_path)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    session, _ = runtime.accounts.start_session(owner)

    class Request:
        headers = {"authorization": f"Bearer {session}"}
        cookies: dict[str, str] = {}

        async def is_disconnected(self) -> bool:
            return False

    response = await my_event_stream(Request(), runtime.accounts.principal(session), runtime)
    stream = response.body_iterator
    assert await anext(stream) == ": connected\n\n"
    card = {"type": "mode_suggestion", "mode": "market", "text": "Market mode on karun?"}
    await MarketDay(runtime).tell(owner.id, card)
    heard = await anext(stream)
    assert heard.startswith("event: mode_suggestion\ndata: ")
    assert json.loads(heard.split("data: ", 1)[1]) == card
    await stream.aclose()
