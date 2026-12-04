"""Web Push: the feed owner's browsers get a high item with the app closed. The protocol is
checked against RFC 8291's own example and decrypted here with each fake browser's key; the
push services are an httpx.MockTransport, so nothing leaves the machine."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient

from ira import webpush
from ira.channels.http import create_app
from ira.config import ConfigError, Settings
from ira.modes import Mode
from ira.push import MAX_PER_PERSON, TooMany
from ira.webpush import PushError, VapidKey, b64url, check_subscription, encrypt, from_b64url

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret
FEED_KEY = "test-feed-key-" + "x" * 20  # long enough, and plainly not a secret
OWNER = "owner@example.com"
APPLE = "https://web.push.apple.com"
GOOGLE = "https://fcm.googleapis.com/fcm/send"


# --- fake browsers and push services ------------------------------------------------------


@dataclass
class Browser:
    """What a browser keeps for its subscription: its private key and its secret."""

    endpoint: str
    private: ec.EllipticCurvePrivateKey
    auth: bytes

    @classmethod
    def make(cls, endpoint: str) -> Browser:
        return cls(endpoint, ec.generate_private_key(ec.SECP256R1()), os.urandom(16))

    @property
    def public(self) -> bytes:
        return self.private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )

    def json(self, label: str | None = None) -> dict:
        body = {
            "endpoint": self.endpoint,
            "expirationTime": None,
            "keys": {"p256dh": b64url(self.public), "auth": b64url(self.auth)},
        }
        if label is not None:
            body["label"] = label
        return body

    def read(self, body: bytes) -> dict:
        """Decrypt one push as the browser does (RFC 8291 and RFC 8188), written apart from
        ira.webpush so a mistake there cannot hide here."""
        salt, size, id_length = body[:16], int.from_bytes(body[16:20], "big"), body[20]
        sender = body[21 : 21 + id_length]
        sealed = body[21 + id_length :]
        assert size == 4096 and id_length == 65 and len(sealed) <= size

        def hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
            return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)

        shared = self.private.exchange(
            ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender)
        )
        ikm = hkdf(self.auth, shared, b"WebPush: info\x00" + self.public + sender, 32)
        key = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
        plain = AESGCM(key).decrypt(nonce, sealed, None)
        assert plain.endswith(b"\x02")  # the last record, with no padding
        return json.loads(plain[:-1])


class PushServices:
    """Every push service at once: what each endpoint answers, and what it was sent."""

    def __init__(self) -> None:
        self.answers: dict[str, int] = {}
        self.sent: list[httpx.Request] = []
        self.fail: Exception | None = None
        self.hold: asyncio.Event | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.hold is not None:
            await self.hold.wait()
        if self.fail is not None:
            raise self.fail
        self.sent.append(request)
        status = self.answers.get(str(request.url), 201)
        return httpx.Response(status, json={"reason": "BadJwtToken"} if status == 403 else None)

    def to(self, browser: Browser) -> list[httpx.Request]:
        return [r for r in self.sent if str(r.url) == browser.endpoint]


def push_runtime(monkeypatch, tmp_path: Path, **push: object):
    monkeypatch.setenv("IRA_FEED_KEY", FEED_KEY)
    monkeypatch.delenv(webpush.ENV, raising=False)
    monkeypatch.delenv("IRA_SECRET_KEY", raising=False)
    settings = Settings(
        data_dir=tmp_path,
        feed={"owner": OWNER},
        push=push,
        channels={"http": {"public_url": "https://ira.example.com"}},
    )
    runtime = make_runtime(settings=settings)
    owner = runtime.accounts.create_first_owner(OWNER, PASSWORD)
    other = runtime.accounts.create_user("admin@example.com", PASSWORD, "admin")
    services = PushServices()
    if runtime.web_push is not None:
        runtime.web_push.transport = httpx.MockTransport(services)
    return runtime, owner, other, services


def login(runtime, user) -> dict[str, str]:
    token, _ = runtime.accounts.start_session(user)
    return {"Authorization": f"Bearer {token}"}


def ingest(client, section: str, text: str, severity: str = "info", category: str = "Market"):
    body = {"category": category, "section": section, "text": text, "severity": severity}
    answer = client.post(
        "/v1/feed/ingest", json=body, headers={"Authorization": f"Bearer {FEED_KEY}"}
    )
    assert answer.status_code in (200, 202), answer.text
    return answer.json()["id"]


def settle(client, runtime) -> None:
    """Let the pushes the last requests started finish, on the app's own event loop."""
    client.portal.call(runtime.web_push.settle)


def subscribe(client, me, browser: Browser, label: str | None = "iPhone (Home Screen)"):
    return client.post("/v1/me/push/subscriptions", json=browser.json(label), headers=me)


# --- the protocol ---------------------------------------------------------------------------


# PUBLIC TEST DATA, not secrets: RFC 8291's published example (section 5 and appendix A),
# its keys, salt and result, as every Web Push implementation checks itself against them.
# Each line says so to both secret scanners (detect-secrets, gitleaks). RFC_UA_PSK is the
# browser's 16-byte authentication secret.
RFC_SENDER_PRIVATE = (
    "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"  # pragma: allowlist secret gitleaks:allow
)
RFC_RECEIVER = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcx"  # pragma: allowlist secret gitleaks:allow
    "aOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"  # pragma: allowlist secret gitleaks:allow
)
RFC_UA_PSK = "BTBZMqHH6r4Tts7J_aSIgg"  # pragma: allowlist secret gitleaks:allow
RFC_SALT = "DGv6ra1nlYgDCS1FRnbzlw"  # pragma: allowlist secret gitleaks:allow
RFC_BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7"  # pragma: allowlist secret gitleaks:allow
    "VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6Tlz"  # pragma: allowlist secret gitleaks:allow
    "AC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVB"  # pragma: allowlist secret gitleaks:allow
    "St2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"  # pragma: allowlist secret gitleaks:allow
)


def test_the_encryption_is_rfc_8291s_own_example():
    scalar = int.from_bytes(from_b64url(RFC_SENDER_PRIVATE), "big")
    sender = ec.derive_private_key(scalar, ec.SECP256R1())
    body = encrypt(
        b"When I grow up, I want to be a watermelon",
        RFC_RECEIVER,
        RFC_UA_PSK,
        salt=from_b64url(RFC_SALT),
        sender=sender,
    )
    assert b64url(body) == RFC_BODY


def test_each_message_is_new_and_only_its_browser_reads_it():
    browser, stranger = Browser.make(f"{APPLE}/a"), Browser.make(f"{APPLE}/b")
    p256dh, auth = b64url(browser.public), b64url(browser.auth)
    first, second = encrypt(b'{"x": 1}', p256dh, auth), encrypt(b'{"x": 1}', p256dh, auth)
    assert first != second  # a fresh salt and key pair each time
    assert browser.read(first) == browser.read(second) == {"x": 1}
    with pytest.raises(Exception):  # noqa: B017 - the tag check fails, whatever its class
        stranger.read(first)
    with pytest.raises(PushError, match="at most"):
        encrypt(b"x" * (webpush.MAX_PAYLOAD + 1), p256dh, auth)


def test_the_vapid_header_is_an_es256_token_for_that_push_service():
    key = VapidKey.generate()
    header = key.authorization(f"{APPLE}/some/browser", "https://ira.example.com", now=1000)
    token, public = header.removeprefix("vapid t=").split(", k=")
    assert public == key.public_key and len(from_b64url(public)) == 65
    head, claims, signature = token.split(".")
    assert json.loads(from_b64url(head)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(from_b64url(claims)) == {
        "aud": APPLE,
        "exp": 1000 + webpush.TOKEN_SECONDS,
        "sub": "https://ira.example.com",
    }
    raw = from_b64url(signature)
    assert len(raw) == 64  # r || s, as JWS has it
    verifier = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), from_b64url(public))
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    verifier.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # or raises
    assert "sub" not in json.loads(from_b64url(key.token(APPLE, None).split(".")[1]))


def test_the_server_key_comes_from_the_environment_or_a_file_made_once(monkeypatch, tmp_path):
    monkeypatch.delenv(webpush.ENV, raising=False)
    made = webpush.load_key(tmp_path)
    path = tmp_path / webpush.KEY_FILE
    assert path.is_file() and webpush.load_key(tmp_path).public_key == made.public_key
    if sys.platform != "win32":  # NTFS has no such mode
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert path.read_text().strip() == made.private_text()

    chosen = VapidKey.generate()
    monkeypatch.setenv(webpush.ENV, chosen.private_text())
    assert webpush.load_key(tmp_path).public_key == chosen.public_key  # the environment wins
    for bad in ("not-a-key", b64url(b"\x00" * 32), b64url(b"\xff" * 32), b64url(b"x" * 31)):
        monkeypatch.setenv(webpush.ENV, bad)
        with pytest.raises(PushError, match=webpush.ENV):
            webpush.load_key(tmp_path)
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / webpush.KEY_FILE).write_text("rubbish")
    monkeypatch.delenv(webpush.ENV)
    with pytest.raises(PushError, match="vapid.key"):
        webpush.load_key(tmp_path / "broken")


def test_a_bad_key_in_the_environment_stops_the_start(monkeypatch, tmp_path):
    monkeypatch.setenv("IRA_FEED_KEY", FEED_KEY)
    monkeypatch.setenv(webpush.ENV, "too-short")
    with pytest.raises(ConfigError, match=webpush.ENV):
        make_runtime(settings=Settings(data_dir=tmp_path, feed={"owner": OWNER}))


def test_the_contact_is_checked_and_defaults_to_an_https_public_url(monkeypatch, tmp_path):
    from pydantic import ValidationError

    for bad in ({"contact": "ftp://ira.example.com"}, {"contact": "someone"}, {"services": ["x"]}):
        with pytest.raises(ValidationError):
            Settings(push=bad)
    assert Settings(push={"services": ["Push.Example.org."]}).push.services == ["push.example.org"]
    chosen, *_ = push_runtime(monkeypatch, tmp_path, contact="mailto:ops@example.com")
    assert chosen.web_push.contact == "mailto:ops@example.com"
    monkeypatch.setenv("IRA_FEED_KEY", FEED_KEY)
    local = make_runtime(
        settings=Settings(
            data_dir=tmp_path,
            feed={"owner": OWNER},
            channels={"http": {"public_url": "http://ira.local:8765"}},
        )
    )
    assert local.web_push.contact is None  # no sub claim: set push.contact for Apple's service


def test_a_subscription_must_be_a_known_push_service_and_real_keys():
    browser = Browser.make(f"{APPLE}/QGx9")
    keys = browser.json()["keys"]
    ok = check_subscription(browser.endpoint, keys["p256dh"], keys["auth"])
    assert ok.service == "web.push.apple.com"
    assert check_subscription("https://updates.push.services.mozilla.com/wpush/v2/x", **keys)
    for endpoint in (
        "http://web.push.apple.com/x",  # not https
        "https://push.example.com/x",  # not a push service
        "https://web.push.apple.com.example.com/x",  # only looks like one
        "https://127.0.0.1/x",
        "https://169.254.169.254/latest",
        "https://web.push.apple.com:8443/x",
        "https://someone:pw@web.push.apple.com/x",  # pragma: allowlist secret
        "https://web.push.apple.com/" + "x" * 3000,
        "not an address",
    ):
        with pytest.raises(PushError):
            check_subscription(endpoint, **keys)
    compressed = b64url(bytes([2]) + browser.public[1:33])
    for p256dh, auth in (
        (compressed, keys["auth"]),
        (b64url(b"\x04" + b"\x01" * 64), keys["auth"]),  # not on the curve
        (keys["p256dh"], b64url(b"short")),
    ):
        with pytest.raises(PushError):
            check_subscription(browser.endpoint, p256dh, auth)
    assert check_subscription(
        "https://push.example.org/x", **keys, services=["push.example.org"]
    ).service


# --- who has notifications, and their browsers -----------------------------------------------


def test_only_the_feeds_owner_has_notifications(monkeypatch, tmp_path):
    runtime, owner, other, _ = push_runtime(monkeypatch, tmp_path)
    browser = Browser.make(f"{APPLE}/one")
    routes = [
        ("get", "/v1/me/push", None),
        ("patch", "/v1/me/push", {"warn": True}),
        ("post", "/v1/me/push/subscriptions", browser.json()),
        ("delete", "/v1/me/push/subscriptions/1", None),
        ("post", "/v1/me/push/test", None),
    ]
    with TestClient(create_app(runtime, start_channels=False)) as client:
        theirs = login(runtime, other)
        for method, path, body in routes:
            answer = client.request(method, path, json=body, headers=theirs)
            assert answer.status_code == 404 and answer.json() == {"detail": "Not Found"}, path
        token, _ = runtime.accounts.create_token(owner, "phone", ["ask"])
        for method, path, body in routes:  # a browser's settings: a session, not a token
            answer = client.request(
                method, path, json=body, headers={"Authorization": f"Bearer {token}"}
            )
            assert answer.status_code == 403, path
        assert client.get("/v1/me/push").status_code == 401
        assert client.get("/v1/me/push", headers=login(runtime, owner)).status_code == 200
    assert runtime.store.one("SELECT COUNT(*) AS n FROM push_subscriptions")["n"] == 0

    without_feed = make_runtime(settings=Settings(data_dir=tmp_path))
    assert without_feed.web_push is None
    switched_off, *_ = push_runtime(monkeypatch, tmp_path, enabled=False)
    assert switched_off.web_push is None
    with TestClient(create_app(switched_off, start_channels=False)) as client:
        me = login(switched_off, switched_off.accounts.find_user(OWNER))
        assert client.get("/v1/me/push", headers=me).status_code == 404


def test_a_browser_is_kept_sealed_and_can_be_turned_off(monkeypatch, tmp_path):
    runtime, owner, _, _ = push_runtime(monkeypatch, tmp_path)
    phone, laptop = Browser.make(f"{APPLE}/phone"), Browser.make(f"{GOOGLE}/laptop")
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        state = client.get("/v1/me/push", headers=me).json()
        assert state["warn"] is False and state["subscriptions"] == []
        assert state["public_key"] == webpush.load_key(tmp_path).public_key

        added = subscribe(client, me, phone)
        assert added.status_code == 201
        view = added.json()
        assert view["label"] == "iPhone (Home Screen)" and view["service"] == "web.push.apple.com"
        assert view["last_used_at"] is None and set(view) == {
            "id",
            "label",
            "service",
            "created_at",
            "last_used_at",
        }
        again = subscribe(client, me, phone, label="iPhone")  # the app, opened again
        assert again.status_code == 200 and again.json()["id"] == view["id"]
        chrome = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0 Safari/537.36"
        named = client.post(
            "/v1/me/push/subscriptions",
            json=laptop.json(),
            headers={**me, "User-Agent": chrome},
        )
        assert named.json()["label"] == "Chrome on macOS"

        bad = Browser.make("https://push.example.com/x").json()
        refused = client.post("/v1/me/push/subscriptions", json=bad, headers=me)
        assert refused.status_code == 422 and "push.example.com" in refused.json()["detail"]

        listed = client.get("/v1/me/push", headers=me).json()["subscriptions"]
        assert [s["label"] for s in listed] == ["iPhone", "Chrome on macOS"]
        assert client.delete("/v1/me/push/subscriptions/999", headers=me).status_code == 404
        assert (
            client.delete(f"/v1/me/push/subscriptions/{view['id']}", headers=me).status_code == 204
        )
        listed = client.get("/v1/me/push", headers=me).json()["subscriptions"]
        assert [s["label"] for s in listed] == ["Chrome on macOS"]

    rows = runtime.store.query("SELECT * FROM push_subscriptions")
    stored = b"".join(bytes(r["sealed"]) for r in rows) + str([dict(r) for r in rows]).encode()
    for secret in (laptop.endpoint, b64url(laptop.auth), b64url(laptop.public)):
        assert secret.encode() not in stored  # sealed: the database alone reaches nobody


def test_the_largest_subscription_fits_the_servers_body_limit(monkeypatch, tmp_path):
    from ira.channels.limits import MAX_BODY_BYTES, TOO_LARGE

    runtime, owner, _, _ = push_runtime(monkeypatch, tmp_path)
    longest = Browser.make(APPLE + "/" + "x" * (webpush.MAX_ENDPOINT - len(APPLE) - 1))
    assert len(longest.endpoint) == webpush.MAX_ENDPOINT
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        added = subscribe(client, me, longest, label="L" * 80)  # a few kilobytes at most
        assert added.status_code == 201 and added.json()["label"] == "L" * 40
        flood = client.post(
            "/v1/me/push/subscriptions",
            content=b'{"endpoint": "' + b"x" * MAX_BODY_BYTES + b'"}',
            headers={**me, "Content-Type": "application/json"},
        )
        assert flood.status_code == 413 and flood.json() == {"detail": TOO_LARGE}


def test_a_browser_is_one_persons_and_each_sees_only_their_own(monkeypatch, tmp_path):
    runtime, owner, other, _ = push_runtime(monkeypatch, tmp_path)
    subscriptions = runtime.web_push.subscriptions
    browser = Browser.make(f"{APPLE}/shared-laptop")
    sub = check_subscription(browser.endpoint, **browser.json()["keys"])
    mine, _ = subscriptions.add(owner.id, sub, label="Laptop", server_key="k")
    assert [s["id"] for s in subscriptions.list(owner.id)] == [mine["id"]]
    assert subscriptions.list(other.id) == [] and subscriptions.get(other.id, mine["id"]) is None
    assert subscriptions.remove(other.id, mine["id"]) is False  # not theirs to remove
    # The same browser, signed in as someone else who turns notifications on: theirs alone.
    theirs, new = subscriptions.add(other.id, sub, label="Laptop", server_key="k")
    assert new and subscriptions.list(owner.id) == []
    assert [t.id for t in subscriptions.targets(other.id, "k")] == [theirs["id"]]
    for n in range(MAX_PER_PERSON - 1):
        extra = Browser.make(f"{APPLE}/extra-{n}")
        subscriptions.add(
            other.id,
            check_subscription(extra.endpoint, **extra.json()["keys"]),
            label="x",
            server_key="k",
        )
    one_more = Browser.make(f"{APPLE}/one-too-many")
    with pytest.raises(TooMany):
        subscriptions.add(
            other.id,
            check_subscription(one_more.endpoint, **one_more.json()["keys"]),
            label="x",
            server_key="k",
        )


def test_export_delete_and_a_removed_account_take_the_browsers_too(monkeypatch, tmp_path):
    runtime, owner, other, _ = push_runtime(monkeypatch, tmp_path)
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        subscribe(client, me, Browser.make(f"{APPLE}/phone"))
        exported = client.get("/v1/me/export", headers=me).json()["push_subscriptions"]
        assert [e["label"] for e in exported] == ["iPhone (Home Screen)"]
        assert "endpoint" not in json.dumps(exported) and "sealed" not in exported[0]
        gone = client.post("/v1/me/data/delete", json={"password": PASSWORD}, headers=me)
        assert gone.status_code == 200
    assert runtime.store.one("SELECT COUNT(*) AS n FROM push_subscriptions")["n"] == 0

    browser = Browser.make(f"{APPLE}/admin")
    sub = check_subscription(browser.endpoint, **browser.json()["keys"])
    runtime.web_push.subscriptions.add(other.id, sub, label="x", server_key="k")
    runtime.accounts.remove_user(other.id)
    assert runtime.web_push.subscriptions.list(other.id) == []


# --- what is pushed, and when --------------------------------------------------------------


def test_a_high_item_reaches_every_live_browser_and_a_gone_one_is_removed(monkeypatch, tmp_path):
    runtime, owner, _, services = push_runtime(monkeypatch, tmp_path)
    phone, laptop = Browser.make(f"{APPLE}/phone"), Browser.make(f"{GOOGLE}/laptop")
    services.answers[laptop.endpoint] = 410  # the laptop's browser dropped it
    private_line = "account 12345678 balance 9,99,999"
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        subscribe(client, me, phone)
        subscribe(client, me, laptop)
        runtime.assistant.modes.set(owner.id, Mode.SUKOON, "hand")  # a high item: every mode
        body = {
            "section": "Pager",
            "text": f"🔴 <b>Desk down</b>: the morning check failed\n{private_line}",
            "severity": "high",
            "id": "pager-7",
        }
        for _ in range(2):  # the sender's retry is the same item: no second push
            sent = client.post(
                "/v1/feed/ingest", json=body, headers={"Authorization": f"Bearer {FEED_KEY}"}
            )
        item = sent.json()["id"]
        settle(client, runtime)
        listed = client.get("/v1/me/push", headers=me).json()["subscriptions"]

    assert [s["label"] for s in listed] == ["iPhone (Home Screen)"]  # 410: forgotten
    assert listed[0]["last_used_at"] is not None
    [request] = services.to(phone)
    assert len(services.to(laptop)) == 1
    assert request.headers["Content-Encoding"] == "aes128gcm"
    assert request.headers["Urgency"] == "high" and request.headers["TTL"] == str(24 * 3600)
    assert request.headers["Authorization"].startswith("vapid t=")
    claims = request.headers["Authorization"].split("t=")[1].split(".")[1]
    assert json.loads(from_b64url(claims))["sub"] == "https://ira.example.com"
    message = phone.read(request.content)
    assert message == {
        "kind": "feed",
        "title": "Desk down: the morning check failed",
        "body": "High · Market · Pager",
        "tag": f"feed-{item}",
        "url": f"/#panel=feed&category=Market&item={item}",
        "id": item,
        "category": "Market",
        "section": "Pager",
        "severity": "high",
        "at": message["at"],
    }
    assert "12345678" not in json.dumps(message)  # never the body


def test_warn_items_come_only_when_turned_on_and_in_their_mode(monkeypatch, tmp_path):
    runtime, owner, _, services = push_runtime(monkeypatch, tmp_path)
    phone = Browser.make(f"{APPLE}/phone")
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        subscribe(client, me, phone)
        runtime.assistant.modes.set(owner.id, Mode.MARKET, "hand")
        ingest(client, "Risk", "Close to the day's limit", severity="warn")
        ingest(client, "Trades", "<b>BUY</b> NIFTY", severity="info")
        settle(client, runtime)
        assert services.sent == []  # warn is off by default, and info never comes

        assert client.patch("/v1/me/push", json={"warn": True}, headers=me).json()["warn"]
        warned = ingest(client, "Risk", "Close to the day's limit, again", severity="warn")
        ingest(client, "Trades", "<b>SELL</b> NIFTY", severity="info")
        settle(client, runtime)
        [request] = services.sent
        message = phone.read(request.content)
        assert message["id"] == warned and message["body"] == "Warn · Market · Risk"
        assert request.headers["Urgency"] == "normal" and request.headers["TTL"] == "3600"

        # B4: a Market item is batched in Kaam and quiet in Sukoon, so neither is pushed.
        for mode in (Mode.KAAM, Mode.SUKOON):
            runtime.assistant.modes.set(owner.id, mode, "hand")
            ingest(client, "Risk", f"Warn in {mode.value}", severity="warn")
        settle(client, runtime)
        assert len(services.sent) == 1
        assert not client.patch("/v1/me/push", json={"warn": False}, headers=me).json()["warn"]


@pytest.mark.anyio
async def test_an_item_answered_or_read_before_its_push_goes_is_not_pushed(monkeypatch, tmp_path):
    runtime, owner, _, services = push_runtime(monkeypatch, tmp_path)
    phone = Browser.make(f"{APPLE}/phone")
    push, feed = runtime.web_push, runtime.feed
    key = await push.key()
    push.subscriptions.add(
        owner.id,
        check_subscription(phone.endpoint, **phone.json()["keys"]),
        label="iPhone",
        server_key=key.public_key,
    )
    push.set_warn(owner.id, True)
    runtime.assistant.modes.set(owner.id, Mode.MARKET, "hand")
    # Another client moved the marks between the ingest and the push.
    answered, _ = feed.add(owner.id, section="Pager", text="Desk down", severity="high")
    feed.ack(owner.id, answered["id"])
    read_high, _ = feed.add(owner.id, section="Pager", text="Desk still down", severity="high")
    warn, _ = feed.add(owner.id, section="Risk", text="Close to the limit", severity="warn")
    feed.mark_read(owner.id, "Market", warn["id"])
    for item in (answered, read_high, warn):
        await runtime.feed_added(owner.id, item)
    await push.settle()
    # Reading does not answer a high item, so it still comes; the answered one and the read
    # warn one do not.
    assert [phone.read(r.content)["id"] for r in services.sent] == [read_high["id"]]
    assert not feed.still_new(owner.id + 1, read_high["id"])  # someone else's: never
    assert not feed.still_new(owner.id, 99999)


def test_a_slow_or_failing_push_service_never_holds_up_the_sender(monkeypatch, tmp_path, caplog):
    runtime, owner, _, services = push_runtime(monkeypatch, tmp_path)
    phone = Browser.make(f"{APPLE}/phone")
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        subscribe(client, me, phone)
        services.hold = asyncio.Event()  # a push service that does not answer
        started = time.monotonic()
        ingest(client, "Pager", "Desk down", severity="high")
        assert time.monotonic() - started < 5  # 202 without waiting for the push
        assert services.sent == []
        services.fail = httpx.ConnectError("no route")
        client.portal.call(services.hold.set)
        settle(client, runtime)
        services.hold, services.fail = None, None
        services.answers[phone.endpoint] = 403
        ingest(client, "Pager", "Desk down again", severity="high")
        settle(client, runtime)
        state = client.get("/v1/me/push", headers=me).json()
    assert len(state["subscriptions"]) == 1  # a failure is not a goodbye: only 404 and 410
    assert "push 1 to web.push.apple.com failed: ConnectError" in caplog.text
    assert "push 1 refused by web.push.apple.com (403)" in caplog.text
    assert phone.endpoint not in caplog.text  # the endpoint is the browser's key: never logged


def test_a_browser_subscribed_under_another_server_key_is_dropped(monkeypatch, tmp_path):
    runtime, owner, _, services = push_runtime(monkeypatch, tmp_path)
    phone, old = Browser.make(f"{APPLE}/phone"), Browser.make(f"{APPLE}/old")
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        subscribe(client, me, phone)
        stale = subscribe(client, me, old).json()["id"]
        # As if it subscribed before the key changed: its push service would refuse us.
        runtime.store.execute(
            "UPDATE push_subscriptions SET server_key = 'an-older-key' WHERE id = ?", (stale,)
        )
        ingest(client, "Pager", "Desk down", severity="high")
        settle(client, runtime)
        state = client.get("/v1/me/push", headers=me).json()
    assert len(services.to(phone)) == 1 and services.to(old) == []
    assert [s["label"] for s in state["subscriptions"]] == ["iPhone (Home Screen)"]


def test_the_test_push_says_what_happened(monkeypatch, tmp_path):
    runtime, owner, _, services = push_runtime(monkeypatch, tmp_path)
    phone, old = Browser.make(f"{APPLE}/phone"), Browser.make(f"{GOOGLE}/old")
    services.answers[old.endpoint] = 404
    with TestClient(create_app(runtime, start_channels=False)) as client:
        me = login(runtime, owner)
        assert client.post("/v1/me/push/test", headers=me).json() == {
            "sent": 0,
            "removed": 0,
            "failed": 0,
        }
        subscribe(client, me, phone)
        subscribe(client, me, old)
        result = client.post("/v1/me/push/test", headers=me).json()
    assert result == {"sent": 1, "removed": 1, "failed": 0}
    message = phone.read(services.to(phone)[0].content)
    assert message["kind"] == "test" and message["url"] == "/"


def test_ira_push_key_prints_a_line_for_env(capsys):
    from ira.cli import main

    assert main(["push", "key"]) == 0
    out = capsys.readouterr()
    name, value = out.out.strip().split("=", 1)
    assert name == webpush.ENV
    assert VapidKey.from_text(value).public_key in out.err


def test_a_push_names_its_item_briefly_and_links_to_it():
    from ira.push import feed_payload

    item = {"id": 7, "category": "AI Trader", "section": "R&D", "severity": "warn", "at": 1.0}
    payload = feed_payload({**item, "title": "word " * 40})
    assert payload["url"] == "/#panel=feed&category=AI+Trader&item=7"
    assert len(payload["title"]) <= 80 and payload["title"].endswith("…")
    untitled = feed_payload({**item, "title": ""})
    assert untitled["title"] == "AI Trader · R&D" and untitled["body"] == "Warn · AI Trader · R&D"
    assert len(json.dumps(feed_payload({**item, "title": "x" * 120}))) < webpush.MAX_PAYLOAD


# --- the web app ---------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_web_app_turns_notifications_on_from_a_tap():
    """push.js in Node with a browser's parts stubbed (tests/web_push_scenarios.js): the
    iPhone's Home Screen steps, permission before anything else, off and sign-out."""
    script = Path(__file__).parent / "web_push_scenarios.js"
    run = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=60, check=False
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "push scenarios: ok" in run.stdout
