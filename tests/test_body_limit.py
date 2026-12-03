"""A request body is stopped at a limit before any route reads it, signed in or not; the routes
that take files and audio keep their own, larger limits."""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

from ira.channels.http import create_app
from ira.channels.limits import MAX_BODY_BYTES

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret


def _app(tmp_path):
    runtime = make_runtime(data_dir=tmp_path)
    runtime.accounts.create_first_owner("owner@example.com", PASSWORD)
    return runtime, TestClient(create_app(runtime, start_channels=False))


def test_a_huge_body_is_refused_before_sign_in_reads_it(tmp_path):
    _, client = _app(tmp_path)
    with client:
        huge = b'{"email": "owner@example.com", "password": "' + b"x" * MAX_BODY_BYTES + b'"}'
        refused = client.post(
            "/v1/auth/login", content=huge, headers={"Content-Type": "application/json"}
        )
        assert refused.status_code == 413
        assert refused.json() == {"detail": "the request is too large"}
        # Still with the usual headers.
        assert refused.headers["x-content-type-options"] == "nosniff"
        # An ordinary sign-in is untouched.
        body = {"email": "owner@example.com", "password": PASSWORD, "use_cookie": False}
        assert client.post("/v1/auth/login", json=body).status_code == 200


def test_a_body_without_a_length_is_stopped_as_it_arrives(tmp_path):
    _, client = _app(tmp_path)

    def chunks():
        yield b'{"email": "owner@example.com", "password": "'
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b"x" * 65536
        yield b'"}'

    with client:
        refused = client.post(
            "/v1/auth/login", content=chunks(), headers={"Content-Type": "application/json"}
        )
        assert refused.status_code == 413


def test_a_drop_file_keeps_its_own_larger_limit(tmp_path):
    runtime, client = _app(tmp_path)
    with client:
        body = {"email": "owner@example.com", "password": PASSWORD, "use_cookie": False}
        token = client.post("/v1/auth/login", json=body).json()["session_token"]
        me = {"Authorization": f"Bearer {token}"}
        data = os.urandom(MAX_BODY_BYTES + 4096)
        sent = client.post(
            "/v1/me/drop", files={"file": ("big.bin", data, "application/octet-stream")}, headers=me
        )
        assert sent.status_code == 201 and sent.json()["size"] == len(data)
        # Drop's other routes are not exempt.
        made = client.post(
            "/v1/me/drop/links",
            content=b"{" + b" " * (MAX_BODY_BYTES + 1) + b"}",
            headers={**me, "Content-Type": "application/json"},
        )
        assert made.status_code == 413
