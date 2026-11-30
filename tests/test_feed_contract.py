"""The feed's categories contract: a title and a body on each item, read marks kept on the
server, high items answered, a live frame for every client saying how loudly to arrive, and
questions asked inside a category, with the items they used."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ira.channels.http import create_app
from ira.config import Settings
from ira.feed import title_body
from ira.models.base import ChatResponse, ToolCall
from ira.modes import Mode, feed_delivery

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret
FEED_KEY = "test-feed-key-" + "x" * 20  # long enough, and plainly not a secret
OWNER = "owner@example.com"


def setup(monkeypatch, tmp_path: Path, provider=None):
    monkeypatch.setenv("IRA_FEED_KEY", FEED_KEY)
    runtime = make_runtime(
        settings=Settings(data_dir=tmp_path, feed={"owner": OWNER}), provider=provider
    )
    owner = runtime.accounts.create_first_owner(OWNER, PASSWORD)
    other = runtime.accounts.create_user("admin@example.com", PASSWORD, "admin")
    sent: list[dict] = []

    async def send_to_person(user_id, frame, *, except_device=None):
        sent.append({"user": user_id, **frame})
        return 1

    runtime.hub.send_to_person = send_to_person
    return runtime, owner, other, sent


def login(runtime, user) -> dict[str, str]:
    token, _ = runtime.accounts.start_session(user)
    return {"Authorization": f"Bearer {token}"}


def ingest(client, section: str, text: str, category: str = "Market", severity: str = "info"):
    body = {"category": category, "section": section, "text": text, "severity": severity}
    answer = client.post(
        "/v1/feed/ingest", json=body, headers={"Authorization": f"Bearer {FEED_KEY}"}
    )
    assert answer.status_code == 202, answer.text
    return answer.json()["id"]


# --- B1: a title and a body -------------------------------------------------------------


def test_each_item_has_a_title_and_a_body():
    text = (
        "✅ <b>Opener</b> · NIFTY - 1 leg closed\n\n<b>Closed</b>\n"
        "  <b>BUY</b> NIFTY 25700 PE · 1 lot × 65 = 65"
    )
    assert title_body(text) == (
        "Opener · NIFTY - 1 leg closed",
        "Closed\nBUY NIFTY 25700 PE · 1 lot × 65 = 65",
    )
    assert title_body("\n\n🔴🔴 <b>Stop</b>") == ("Stop", "")
    assert title_body("<b></b>") == ("", "")
    long_title, long_body = title_body("x" * 300 + "\n" + "y" * 900)
    assert len(long_title) == 120 and long_title.endswith("…")
    assert len(long_body) == 600 and long_body.endswith("…")
    assert title_body("ट्रेड बंद\nदूसरी पंक्ति") == ("ट्रेड बंद", "दूसरी पंक्ति")  # words in any script


def test_the_api_and_the_live_frame_carry_them(monkeypatch, tmp_path):
    runtime, owner, _, sent = setup(monkeypatch, tmp_path)
    web = runtime.hub.subscribe(owner.id)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        ingest(client, "Trades", "📈 <b>BUY</b> NIFTY\nat <code>112.5</code>")
        item = client.get("/v1/me/feed", headers=login(runtime, owner)).json()[0]
    assert (item["title"], item["body"], item["acked"]) == ("BUY NIFTY", "at 112.5", False)
    assert web.get_nowait()["feed"]["item"]["title"] == "BUY NIFTY"
    assert sent[0]["item"]["body"] == "at 112.5"


# --- B2: read marks on the server -------------------------------------------------------


def test_read_once_read_everywhere(monkeypatch, tmp_path):
    runtime, owner, other, sent = setup(monkeypatch, tmp_path)
    me = login(runtime, owner)
    web = runtime.hub.subscribe(owner.id)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        first = ingest(client, "Trades", "one")
        second = ingest(client, "Trades", "two")
        ingest(client, "Trades", "three")
        risk = ingest(client, "Risk", "close to the limit")
        market = client.get("/v1/me/feed/categories", headers=me).json()[0]
        assert (market["unread"], market["high"]) == (4, 0)

        read = client.put(
            "/v1/me/feed/read", json={"category": "market", "upto_id": second}, headers=me
        )
        assert read.status_code == 200
        assert read.json()["unread"] == 2 and read.json()["sections"]["Trades"]["unread"] == 1
        back = client.put(
            "/v1/me/feed/read", json={"category": "Market", "upto_id": first}, headers=me
        )
        assert back.json()["unread"] == 2  # a mark only moves forward
        section = client.put(
            "/v1/me/feed/read",
            json={"category": "Market", "section": "Risk", "upto_id": risk},
            headers=me,
        ).json()
        assert section["sections"] == {
            "Trades": {"unread": 1, "high": 0},
            "Risk": {"unread": 0, "high": 0},
        }
        market = client.get("/v1/me/feed/categories", headers=me).json()[0]
        assert market["unread"] == 1
        assert [(s["name"], s["unread"]) for s in market["sections"]] == [
            ("Trades", 1),
            ("Risk", 0),
        ]

        theirs = client.put(
            "/v1/me/feed/read",
            json={"category": "Market", "upto_id": 999},
            headers=login(runtime, other),
        )
        assert theirs.status_code == 404 and theirs.json() == {"detail": "Not Found"}
        bad = client.put("/v1/me/feed/read", json={"category": "<b>", "upto_id": 1}, headers=me)
        assert bad.status_code == 422
    frames = [f for f in sent if f["type"] == "feed_read"]
    assert len(frames) == 3 and frames[-1]["unread"] == 1 and frames[-1]["category"] == "Market"
    heard = []
    while not web.empty():
        heard.append(web.get_nowait())
    assert [list(h)[0] for h in heard].count("feed_read") == 3


# --- B3: a high item is answered, not just read -----------------------------------------


def test_a_high_item_stays_until_it_is_answered(monkeypatch, tmp_path):
    runtime, owner, other, sent = setup(monkeypatch, tmp_path)
    me = login(runtime, owner)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        ingest(client, "Trades", "<b>BUY</b> NIFTY")
        stop = ingest(
            client, "Risk", "🔴 <b>Strategy stopped</b> · Sniper\nday stop hit", severity="high"
        )
        later = ingest(client, "Pager", "<b>Desk down</b>", severity="high")
        market = client.get("/v1/me/feed/categories", headers=me).json()[0]
        assert market["high"] == 2
        assert (
            market["urgent"]["id"] == stop
            and market["urgent"]["title"] == "Strategy stopped · Sniper"
        )
        client.put("/v1/me/feed/read", json={"category": "Market", "upto_id": later}, headers=me)
        market = client.get("/v1/me/feed/categories", headers=me).json()[0]
        assert (market["unread"], market["high"]) == (0, 2)  # reading does not answer it

        assert (
            client.put(f"/v1/me/feed/{stop}/ack", headers=login(runtime, other)).status_code == 404
        )
        assert client.put("/v1/me/feed/99999/ack", headers=me).status_code == 404
        acked = client.put(f"/v1/me/feed/{stop}/ack", headers=me)
        assert acked.status_code == 200 and acked.json()["high"] == 1
        assert acked.json()["urgent"]["id"] == later
        assert client.put(f"/v1/me/feed/{stop}/ack", headers=me).json()["high"] == 1  # once
        items = {i["id"]: i for i in client.get("/v1/me/feed", headers=me).json()}
    assert items[stop]["acked"] and not items[later]["acked"]
    acks = [f for f in sent if f["type"] == "feed_ack"]
    assert acks[0]["id"] == stop and acks[0]["high"] == 1 and acks[0]["category"] == "Market"


# --- B4: one frame for every client, and how loudly it arrives --------------------------


def test_how_an_item_arrives_in_each_mode():
    table = {
        (Mode.SUKOON, "Market"): "quiet",
        (Mode.SUKOON, "GitHub"): "quiet",
        (Mode.KAAM, "Market"): "batch",
        (Mode.KAAM, "GitHub"): "now",
        (Mode.MARKET, "Market"): "now",
        (Mode.MARKET, "GitHub"): "quiet",
    }
    for (mode, category), how in table.items():
        assert feed_delivery(mode, category, "info") == how
        assert feed_delivery(mode, category, "warn") == how
        assert feed_delivery(mode, category, "high") == "now"
    assert feed_delivery(Mode.MARKET, "Pager", "warn") == "quiet"  # a category no mode keeps
    assert feed_delivery(Mode.KAAM, "github", "info") == "now"


def test_every_device_gets_the_item_with_its_counts(monkeypatch, tmp_path):
    runtime, owner, other, sent = setup(monkeypatch, tmp_path)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        runtime.assistant.modes.set(owner.id, Mode.KAAM, "hand")
        ingest(client, "Trades", "BUY")
        ingest(client, "CI", "<b>example/app</b> · main · CI failed", category="GitHub")
        runtime.assistant.modes.set(owner.id, Mode.MARKET, "hand")
        ingest(client, "CI", "passed", category="GitHub")
    feeds = [f for f in sent if f["type"] == "feed"]
    assert [f["deliver"] for f in feeds] == ["batch", "now", "quiet"]
    assert all(f["user"] == owner.id for f in sent)
    assert feeds[0]["unread"]["category"] == "Market" and feeds[0]["unread"]["unread"] == 1
    assert feeds[2]["unread"]["sections"] == {"CI": {"unread": 2, "high": 0}}


# --- B5: asking inside a category -------------------------------------------------------


def test_asking_inside_a_category_answers_from_it_and_cites_the_items(monkeypatch, tmp_path):
    from ira.models.fake import ScriptedProvider

    call = ToolCall("c1", "feed_read", json.dumps({"category": "Market", "section": "Trades"}))
    provider = ScriptedProvider(
        [ChatResponse(text="", tool_calls=[call]), "Do trades hue.", "Theek hai."]
    )
    runtime, owner, other, _ = setup(monkeypatch, tmp_path, provider=provider)
    me = login(runtime, owner)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        ids = [ingest(client, "Trades", "BUY"), ingest(client, "Trades", "SELL")]
        asked = client.post(
            "/v1/ask",
            json={"text": "aaj kitne trades hue?", "category": "Market", "section": "Trades"},
            headers=me,
        ).json()
        assert asked["conversation_id"] == "feed-market"
        assert sorted(asked["cites"]) == sorted(ids)
        prompt = provider.calls[0]["messages"][0].text
        assert "asking from their feed's Market, section Trades" in prompt

        # The exchange stays in the category: not among Chat's conversations.
        chat = client.post("/v1/ask", json={"text": "hello", "conversation_id": "c1"}, headers=me)
        assert chat.json()["cites"] is None
        listed = [c["id"] for c in client.get("/v1/conversations", headers=me).json()]
        assert listed == ["c1"]
        kept = client.get("/v1/conversations/feed-market", headers=me).json()
        assert [m["content"] for m in kept if m["role"] == "user"] == ["aaj kitne trades hue?"]
        categories = client.get("/v1/me/feed/categories", headers=me).json()
        assert categories[0]["conversation_id"] == "feed-market"

        theirs = client.post(
            "/v1/ask", json={"text": "trades?", "category": "Market"}, headers=login(runtime, other)
        )
        assert theirs.status_code == 404


def test_the_stream_says_what_it_cited(monkeypatch, tmp_path):
    from ira.models.fake import ScriptedProvider

    call = ToolCall("c1", "feed_read", json.dumps({"query": "stop", "limit": 1}))
    provider = ScriptedProvider([ChatResponse(text="", tool_calls=[call]), "09:41 par."])
    runtime, owner, _, _ = setup(monkeypatch, tmp_path, provider=provider)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        ingest(client, "Trades", "BUY")
        stop = ingest(client, "Risk", "stop hit")
        with client.stream(
            "POST",
            "/v1/ask/stream",
            json={"text": "last stop kab laga?", "category": "Market"},
            headers=login(runtime, owner),
        ) as response:
            events = [
                json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")
            ]
    done = events[-1]
    assert done["type"] == "done" and done["cites"] == [stop]
    assert events[0]["conversation_id"] == "feed-market"
