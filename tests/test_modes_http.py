"""Modes over HTTP and in a turn: switched by voice or by hand, kept per person, and part
of the system prompt."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ira.channels.http import create_app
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
