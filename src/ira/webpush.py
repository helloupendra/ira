"""Web Push, as the standards define it: one message for one browser, readable by it alone.

When a person allows notifications, their browser makes a *subscription*: an address at its
push service (Apple's, Google's, Mozilla's or Microsoft's) and two keys of its own. A push is
one POST to that address:

* RFC 8291, message encryption: the payload is encrypted for the browser's keys (ECDH on
  P-256, HKDF-SHA-256, then AES-128-GCM in the ``aes128gcm`` coding of RFC 8188), so the
  push service carries it without being able to read it.
* RFC 8292, VAPID: a short-lived ES256 token signed with this server's key. The browser
  subscribed with the matching public key, so its push service takes messages from this
  server and from nobody else.
* RFC 8030, the protocol: ``TTL`` (how long the service may hold a message for a device that
  is off) and ``Urgency``. ``201`` means taken; ``404`` and ``410`` mean the subscription is
  gone for good.

Built on ``cryptography`` (already here for sealed secrets) and ``httpx`` (already the
server's HTTP client), a send is a plain coroutine on the server's event loop. pywebpush
would bring requests, py-vapid, http-ece and six for the same few dozen lines, and send
synchronously from a thread. tests/test_web_push.py checks the encryption byte for byte
against the worked example in RFC 8291.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ENV = "IRA_VAPID_PRIVATE_KEY"
KEY_FILE = "vapid.key"

# One record of 4,096 bytes, the size every push service must take (RFC 8291, section 4):
# the header (86 bytes with our key as its id), the text with its one-byte delimiter, and
# the 16-byte tag.
RECORD_SIZE = 4096
HEADER_SIZE = 16 + 4 + 1 + 65
MAX_PAYLOAD = RECORD_SIZE - HEADER_SIZE - 1 - 16

TOKEN_SECONDS = 12 * 3600  # a VAPID token's life; RFC 8292 allows up to 24 hours
MAX_ENDPOINT = 2048
URGENCIES = ("very-low", "low", "normal", "high")

# The push services browsers use today, by host: Safari (Apple), Chrome, Android, Brave,
# Opera and Samsung Internet (Google's FCM), Firefox (Mozilla), Edge (Windows' WNS). An
# endpoint is only ever one of these, so a stored address can never point the server at
# anything else (a service on its own network, say). push.services in ira.yaml adds others.
PUSH_SERVICES = (
    "push.apple.com",
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "notify.windows.com",
)


class PushError(ValueError):
    """A key or a subscription that cannot be used; the message is safe to show."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def from_b64url(text: str) -> bytes:
    """URL-safe base64 with or without its padding, as browsers write a subscription's keys."""
    text = text.strip()
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise PushError("not URL-safe base64") from None


# --- this server's key (VAPID) -------------------------------------------------------------


class VapidKey:
    """This server's P-256 key: it signs each push, and browsers subscribe with its public
    half (the "application server key")."""

    def __init__(self, private: ec.EllipticCurvePrivateKey) -> None:
        self._private = private
        raw = private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self.public_key = b64url(raw)  # 65 bytes, as PushManager.subscribe() takes it

    @classmethod
    def generate(cls) -> VapidKey:
        return cls(ec.generate_private_key(ec.SECP256R1()))

    @classmethod
    def from_text(cls, text: str, source: str = ENV) -> VapidKey:
        """The private key as its 32 bytes in URL-safe base64: what ``ira push key`` prints,
        and the format other Web Push tools use."""
        try:
            raw = from_b64url(text)
            if len(raw) != 32:
                raise ValueError
            return cls(ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1()))
        except ValueError:
            raise PushError(
                f"{source} must be a P-256 private key: 32 bytes in URL-safe base64"
            ) from None

    def private_text(self) -> str:
        return b64url(self._private.private_numbers().private_value.to_bytes(32, "big"))

    def token(self, audience: str, subject: str | None, now: float | None = None) -> str:
        """A VAPID JWT (ES256) for one push service, ``audience`` being its origin."""
        claims: dict[str, object] = {
            "aud": audience,
            "exp": int(time.time() if now is None else now) + TOKEN_SECONDS,
        }
        if subject:
            claims["sub"] = subject
        head = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        body = b64url(json.dumps(claims, separators=(",", ":")).encode())
        signing_input = f"{head}.{body}".encode("ascii")
        r, s = decode_dss_signature(self._private.sign(signing_input, ec.ECDSA(hashes.SHA256())))
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")  # JWS wants r || s, not DER
        return f"{head}.{body}.{b64url(signature)}"

    def authorization(self, endpoint: str, subject: str | None, now: float | None = None) -> str:
        parts = urlsplit(endpoint)
        token = self.token(f"{parts.scheme}://{parts.netloc}", subject, now)
        return f"vapid t={token}, k={self.public_key}"


def load_key(data_dir: Path) -> VapidKey:
    """``IRA_VAPID_PRIVATE_KEY``, or else a key file made on first use in the data folder
    (``vapid.key``, readable only by its owner), as the server's other secrets are kept.

    Browsers subscribe with this key's public half: a new key makes every subscription
    useless, and each browser has to turn notifications on again.
    """
    text = os.environ.get(ENV, "").strip()
    if text:
        return VapidKey.from_text(text, ENV)
    path = data_dir / KEY_FILE
    if not path.is_file():
        data_dir.mkdir(parents=True, exist_ok=True)
        key = VapidKey.generate()
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass  # another process made it a moment ago: read theirs below
        else:
            with os.fdopen(fd, "w", encoding="ascii") as handle:
                handle.write(key.private_text() + "\n")
            return key
    return VapidKey.from_text(path.read_text(encoding="ascii"), str(path))


# --- a browser's subscription --------------------------------------------------------------


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: str  # the browser's public key, 65 bytes in URL-safe base64
    auth: str  # its authentication secret, 16 bytes

    @property
    def service(self) -> str:
        return urlsplit(self.endpoint).hostname or ""


def service_allowed(host: str, services: tuple[str, ...] | list[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == s or host.endswith("." + s) for s in (x.lower() for x in services))


def check_subscription(
    endpoint: str, p256dh: str, auth: str, services: tuple[str, ...] | list[str] = PUSH_SERVICES
) -> Subscription:
    """A subscription as PushSubscription.toJSON() gives it, checked: an https address at a
    known push service, a real P-256 public key, and a 16-byte secret."""
    endpoint = endpoint.strip()
    if len(endpoint) > MAX_ENDPOINT:
        raise PushError(f"the endpoint is longer than {MAX_ENDPOINT} characters")
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        raise PushError("the endpoint is not an address") from None
    if parts.scheme != "https" or not parts.hostname:
        raise PushError("the endpoint must be an https:// address")
    if parts.username or parts.password or port not in (None, 443):
        raise PushError("the endpoint must be a plain https:// address")
    if not service_allowed(parts.hostname, services):
        raise PushError(
            f"{parts.hostname} is not a push service Ira sends to ({', '.join(services)})"
        )
    key = from_b64url(p256dh)
    try:
        if len(key) != 65:  # uncompressed, as browsers give it and RFC 8291 uses it
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
    except ValueError:
        raise PushError("keys.p256dh is not an uncompressed P-256 public key") from None
    if len(from_b64url(auth)) != 16:
        raise PushError("keys.auth must be 16 bytes")
    return Subscription(endpoint, p256dh.strip(), auth.strip())


# --- encryption (RFC 8291) -----------------------------------------------------------------


def encrypt(
    payload: bytes,
    p256dh: str,
    auth: str,
    *,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """The request body: one ``aes128gcm`` record for this browser. A fresh key pair and salt
    for every message; ``salt`` and ``sender`` are given only to reproduce the RFC's example."""
    if len(payload) > MAX_PAYLOAD:
        raise PushError(f"a push carries at most {MAX_PAYLOAD} bytes")
    receiver_raw = from_b64url(p256dh)
    receiver = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver_raw)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    sender_raw = sender.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    salt = salt or secrets.token_bytes(16)

    shared = sender.exchange(ec.ECDH(), receiver)
    key_info = b"WebPush: info\x00" + receiver_raw + sender_raw
    ikm = _hkdf(salt=from_b64url(auth), ikm=shared, info=key_info, length=32)
    cek = _hkdf(salt=salt, ikm=ikm, info=b"Content-Encoding: aes128gcm\x00", length=16)
    nonce = _hkdf(salt=salt, ikm=ikm, info=b"Content-Encoding: nonce\x00", length=12)
    # The last (and only) record ends with the delimiter 0x02; no padding after it.
    sealed = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(sender_raw)]) + sender_raw
    return header + sealed


def _hkdf(*, salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


# --- one push ------------------------------------------------------------------------------


async def send(
    client: httpx.AsyncClient,
    subscription: Subscription,
    payload: bytes,
    key: VapidKey,
    *,
    subject: str | None,
    ttl: int,
    urgency: str = "normal",
) -> httpx.Response:
    """POST one encrypted message to the browser's push service. Its answer is returned as
    it is; a network failure raises ``httpx.HTTPError``. Redirects are not followed."""
    if urgency not in URGENCIES:
        raise ValueError(f"urgency is one of {', '.join(URGENCIES)}")
    headers = {
        "Authorization": key.authorization(subscription.endpoint, subject),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(max(0, int(ttl))),
        "Urgency": urgency,
    }
    body = encrypt(payload, subscription.p256dh, subscription.auth)
    return await client.post(subscription.endpoint, content=body, headers=headers)
