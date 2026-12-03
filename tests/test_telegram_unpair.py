"""A new password, or signing out every other session, also unpairs the person's Telegram chats:
pairing one needs only a session, so a chat paired by whoever held the old one must not stay."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ira.channels.http import create_app
from ira.channels.telegram import create_pairing_code, paired_chats, redeem_pairing_code

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret
NEW_PASSWORD = "a-new-long-password-2"  # pragma: allowlist secret


def _paired(runtime, user_id: int, chat_id: int) -> None:
    code = create_pairing_code(runtime.store, user_id)
    assert redeem_pairing_code(runtime.store, code, chat_id) == user_id


def test_a_new_password_unpairs_only_that_persons_chats():
    runtime = make_runtime()
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    staff = runtime.accounts.create_user("staff@example.com", PASSWORD, "staff")
    _paired(runtime, owner.id, 101)
    _paired(runtime, staff.id, 202)
    unused = create_pairing_code(runtime.store, owner.id)
    runtime.accounts.set_password(owner.id, NEW_PASSWORD)
    assert [c["chat_id"] for c in paired_chats(runtime.store)] == [202]
    assert redeem_pairing_code(runtime.store, unused, 303) is None  # its open code went too


def test_over_http_password_change_and_sign_out_others_unpair(tmp_path):
    runtime = make_runtime(data_dir=tmp_path)
    owner = runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        body = {"email": "owner@example.com", "password": PASSWORD, "use_cookie": False}
        me = {
            "Authorization": "Bearer "
            + client.post("/v1/auth/login", json=body).json()["session_token"]
        }

        _paired(runtime, owner.id, 101)
        ended = client.post("/v1/me/sessions/revoke-others", headers=me)
        assert ended.status_code == 200 and paired_chats(runtime.store) == []

        _paired(runtime, owner.id, 102)
        changed = client.put(
            "/v1/me/password",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
            headers=me,
        )
        assert changed.status_code == 200 and paired_chats(runtime.store) == []
        # The session that made the change goes on.
        assert client.get("/v1/auth/me", headers=me).status_code == 200
