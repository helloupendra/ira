"""Notifications for a closed app: Web Push to the browsers a person turned them on in.

Today they carry the feed, so only the feed's owner has any (docs/personal-assistant.md):

* **What is pushed.** A ``high`` item; and a ``warn`` one for a person who turned that on.
  Only when the feed's delivery rule (``modes.feed_delivery``, the categories contract's B4)
  says the item comes ``now``: a high item does in every mode, a warn item only in the mode
  that keeps its category live. ``batch`` and ``quiet`` items are not pushed.
* **When.** At once, beside the ingest and never in its way; but not for an item that no
  longer waits for the person when the push goes (a high item answered with "Theek hai",
  any other read): ``Feed.still_new``.
* **What it says.** The item's title, cut short, with its category and section, and where
  to open it. Never its body, which can hold what should not sit on a lock screen. Nothing
  the model wrote or a tool read ever reaches a push: one is made only from a feed item as
  its sender posted it, or from the fixed test text, and no tool can send one.
* **Failures** are logged, never retried and never raised to the sender. A subscription the
  push service calls gone (404, 410) is removed.

The protocol itself (encryption, VAPID, the POST) is in ``ira.webpush``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import httpx

from ira import __version__
from ira.connectors.sealed import Sealer, SealError
from ira.modes import NOW
from ira.store import Store
from ira.webpush import PUSH_SERVICES, PushError, Subscription, VapidKey, check_subscription, send

if TYPE_CHECKING:
    from ira.feed import Feed
    from ira.usersettings import UserSettings

log = logging.getLogger("ira.push")

MAX_PER_PERSON = 20  # browsers with notifications on, per person
MAX_LABEL = 40
TITLE_CHARS = 80  # of an item's title: about what a lock screen shows on one line
SEND_SECONDS = 10.0
CLOSE_SECONDS = 5.0  # what a shutdown waits for pushes still on their way
WARN_SETTING = "push_warn"
# How long a push service keeps a message for a phone that is off or out of reach. A high
# item waits for its answer, so it still matters a day later; a warn item is old in an hour.
TTL = {"high": 24 * 3600, "warn": 3600}
URGENCY = {"high": "high", "warn": "normal"}
TEST_PAYLOAD = {
    "kind": "test",
    "title": "Ira",
    "body": "Notifications from Ira reach this device.",
    "tag": "ira-test",
    "url": "/",
}

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# What a person sees of a browser: never its endpoint or keys.
_VIEW = "SELECT id, label, service, created_at, last_used_at FROM push_subscriptions"


class TooMany(PushError):
    """A person already has MAX_PER_PERSON browsers with notifications on."""


@dataclass(frozen=True)
class Target:
    id: int
    subscription: Subscription
    service: str


@dataclass(frozen=True)
class Sent:
    sent: int = 0
    removed: int = 0  # gone at their push service (404, 410), so forgotten here
    failed: int = 0


def clean_label(value: Any, fallback: str = "A browser") -> str:
    text = " ".join(_CONTROL.sub(" ", str(value or "")).split())[:MAX_LABEL].strip()
    return text or fallback


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def feed_payload(item: dict[str, Any]) -> dict[str, Any]:
    """What a push about a feed item says: its title (or where it is from, when it has
    none) and its severity, category and section. Never its body."""
    where = f"{item['category']} · {item['section']}"
    severity = "High" if item["severity"] == "high" else "Warn"
    link = urlencode({"panel": "feed", "category": item["category"], "item": item["id"]})
    return {
        "kind": "feed",
        "title": _short(item.get("title") or "", TITLE_CHARS) or where,
        "body": f"{severity} · {where}",
        "tag": f"feed-{item['id']}",
        "url": f"/#{link}",
        "id": item["id"],
        "category": item["category"],
        "section": item["section"],
        "severity": item["severity"],
        "at": item["at"],
    }


# --- the browsers -------------------------------------------------------------------------


class Subscriptions:
    """Each person's browsers. A subscription's endpoint is a capability address for that
    browser, so it and its keys are sealed with the server's key (IRA_SECRET_KEY, or
    data/secret.key): the database alone reaches nobody. A browser is one row, found again
    by its endpoint's hash."""

    def __init__(
        self, store: Store, sealer: Callable[[], Sealer], clock: Callable[[], float] = time.time
    ) -> None:
        self.store = store
        self._sealer = sealer
        self.clock = clock

    @staticmethod
    def _digest(endpoint: str) -> str:
        return hashlib.sha256(endpoint.encode()).hexdigest()

    @staticmethod
    def _context(digest: str) -> str:
        return f"push:{digest}"

    def add(
        self, user_id: int, subscription: Subscription, *, label: str, server_key: str
    ) -> tuple[dict[str, Any], bool]:
        """Keep a browser's subscription: (its view, True), or (its view, False) when this
        person had this browser already (its keys and label are renewed). A browser that was
        another account's becomes this one's alone."""
        digest = self._digest(subscription.endpoint)
        sealed = self._sealer().seal(
            {
                "endpoint": subscription.endpoint,
                "p256dh": subscription.p256dh,
                "auth": subscription.auth,
            },
            self._context(digest),
        )
        label = clean_label(label)
        with self.store.transaction():
            row = self.store.one(
                "SELECT id, user_id FROM push_subscriptions WHERE endpoint_hash = ?", (digest,)
            )
            if row is not None and row["user_id"] == user_id:
                self.store.execute(
                    "UPDATE push_subscriptions SET sealed = ?, server_key = ?, service = ?, "
                    "label = ? WHERE id = ?",
                    (sealed, server_key, subscription.service, label, row["id"]),
                )
                sub_id, new = row["id"], False
            else:
                if row is not None:
                    self.store.execute("DELETE FROM push_subscriptions WHERE id = ?", (row["id"],))
                count = self.store.one(
                    "SELECT COUNT(*) AS n FROM push_subscriptions WHERE user_id = ?", (user_id,)
                )["n"]
                if count >= MAX_PER_PERSON:
                    raise TooMany(
                        f"notifications are on in {MAX_PER_PERSON} browsers already; "
                        "remove one first"
                    )
                cursor = self.store.execute(
                    "INSERT INTO push_subscriptions (user_id, endpoint_hash, sealed, server_key, "
                    "service, label, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        user_id,
                        digest,
                        sealed,
                        server_key,
                        subscription.service,
                        label,
                        self.clock(),
                    ),
                )
                sub_id, new = int(cursor.lastrowid or 0), True
        view = self.get(user_id, sub_id)
        assert view is not None
        return view, new

    def get(self, user_id: int, sub_id: int) -> dict[str, Any] | None:
        row = self.store.one(f"{_VIEW} WHERE id = ? AND user_id = ?", (sub_id, user_id))
        return dict(row) if row is not None else None

    def list(self, user_id: int) -> list[dict[str, Any]]:
        return export(self.store, user_id)

    def remove(self, user_id: int, sub_id: int) -> bool:
        cursor = self.store.execute(
            "DELETE FROM push_subscriptions WHERE id = ? AND user_id = ?", (sub_id, user_id)
        )
        return cursor.rowcount > 0

    def targets(self, user_id: int, server_key: str) -> list[Target]:
        """Where a push for this person goes now. A subscription made for another server key
        can never be delivered (its push service checks the key), so it is removed here."""
        found: list[Target] = []
        rows = self.store.query(
            "SELECT id, endpoint_hash, sealed, server_key, service FROM push_subscriptions "
            "WHERE user_id = ? ORDER BY id",
            (user_id,),
        )
        for row in rows:
            if row["server_key"] != server_key:
                self.gone(row["id"])
                log.info("push subscription %d was made for an older key: removed", row["id"])
                continue
            try:
                value = self._sealer().open(row["sealed"], self._context(row["endpoint_hash"]))
                subscription = Subscription(value["endpoint"], value["p256dh"], value["auth"])
            except (SealError, KeyError) as exc:
                log.warning("push subscription %d cannot be opened: %s", row["id"], exc)
                continue
            found.append(Target(row["id"], subscription, row["service"]))
        return found

    def used(self, sub_id: int) -> None:
        self.store.execute(
            "UPDATE push_subscriptions SET last_used_at = ? WHERE id = ?", (self.clock(), sub_id)
        )

    def gone(self, sub_id: int) -> None:
        self.store.execute("DELETE FROM push_subscriptions WHERE id = ?", (sub_id,))


# A person's own rows, whether or not push is on now: their export and their deletion.


def export(store: Store, user_id: int) -> list[dict[str, Any]]:
    """The browsers they turned notifications on in, oldest first; never an endpoint or a key."""
    rows = store.query(f"{_VIEW} WHERE user_id = ? ORDER BY id", (user_id,))
    return [dict(r) for r in rows]


def delete_user(store: Store, user_id: int) -> int:
    return store.execute("DELETE FROM push_subscriptions WHERE user_id = ?", (user_id,)).rowcount


# --- sending -------------------------------------------------------------------------------


class WebPush:
    """The server's pushes. Its key is read, or made, on first use (``webpush.load_key``)."""

    def __init__(
        self,
        subscriptions: Subscriptions,
        key: Callable[[], VapidKey],
        *,
        feed: Feed,
        settings: UserSettings,
        contact: str | None,
        services: tuple[str, ...] | list[str] = PUSH_SERVICES,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.subscriptions = subscriptions
        self.feed = feed
        self.settings = settings
        self.contact = contact  # the VAPID "sub": how a push service can reach whoever runs it
        self.services = tuple(services)
        self._load_key = key
        self._key: VapidKey | None = None
        self.transport = transport  # tests put an httpx.MockTransport here
        self._client: httpx.AsyncClient | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    async def key(self) -> VapidKey:
        """The server's key, read (or made: a file write) off the event loop the first time."""
        if self._key is None:
            self._key = await asyncio.to_thread(self._load_key)
        return self._key

    def check(self, endpoint: str, p256dh: str, auth: str) -> Subscription:
        return check_subscription(endpoint, p256dh, auth, self.services)

    def warn_on(self, user_id: int) -> bool:
        return self.settings.value(user_id, WARN_SETTING) is True

    def set_warn(self, user_id: int, on: bool) -> None:
        self.settings.set(user_id, WARN_SETTING, True if on else None)  # off is the default

    # The feed.

    def feed_item(self, user_id: int, item: dict[str, Any], deliver: str) -> None:
        """A new feed item, with how the feed delivers it in the person's mode now. When it
        may be pushed, the push goes in the background; this returns at once either way."""
        if deliver != NOW or item.get("severity") not in TTL:
            return
        self._later(self._feed_item(user_id, item))

    async def _feed_item(self, user_id: int, item: dict[str, Any]) -> None:
        severity = item["severity"]
        if severity == "warn" and not await asyncio.to_thread(self.warn_on, user_id):
            return
        if not await asyncio.to_thread(self.feed.still_new, user_id, item["id"]):
            return  # answered or read on another client before it went: nothing to say
        await self.deliver(
            user_id, feed_payload(item), ttl=TTL[severity], urgency=URGENCY[severity]
        )

    async def test(self, user_id: int) -> Sent:
        """One test notification to each of the person's browsers, now."""
        return await self.deliver(user_id, TEST_PAYLOAD, ttl=60, urgency="high")

    async def deliver(
        self, user_id: int, payload: dict[str, Any], *, ttl: int, urgency: str
    ) -> Sent:
        """One payload to every browser of the person that can still take it, all at once."""
        key = await self.key()
        targets = await asyncio.to_thread(self.subscriptions.targets, user_id, key.public_key)
        if not targets:
            return Sent()
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        outcomes = await asyncio.gather(
            *(self._one(target, body, key, ttl, urgency) for target in targets)
        )
        return Sent(
            sent=outcomes.count("sent"),
            removed=outcomes.count("removed"),
            failed=outcomes.count("failed"),
        )

    async def _one(self, target: Target, body: bytes, key: VapidKey, ttl: int, urgency: str) -> str:
        # Logs name the push service and the row, never the endpoint: it is the browser's key.
        try:
            answer = await send(
                self._http(),
                target.subscription,
                body,
                key,
                subject=self.contact,
                ttl=ttl,
                urgency=urgency,
            )
        except httpx.HTTPError as exc:
            log.warning("push %d to %s failed: %s", target.id, target.service, type(exc).__name__)
            return "failed"
        if answer.status_code in (404, 410):
            await asyncio.to_thread(self.subscriptions.gone, target.id)
            log.info(
                "push subscription %d is gone at %s (%d): removed",
                target.id,
                target.service,
                answer.status_code,
            )
            return "removed"
        if answer.is_success:
            await asyncio.to_thread(self.subscriptions.used, target.id)
            return "sent"
        reason = " ".join(answer.text.split())[:200]
        log.warning(
            "push %d refused by %s (%d): %s", target.id, target.service, answer.status_code, reason
        )
        return "failed"

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self.transport,
                timeout=SEND_SECONDS,
                follow_redirects=False,
                headers={"User-Agent": f"ira/{__version__}"},
            )
        return self._client

    # In the background.

    def _later(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(self._quietly(work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    async def _quietly(work: Coroutine[Any, Any, None]) -> None:
        try:
            await work
        except Exception:
            log.exception("a push failed")

    async def settle(self) -> None:
        """Wait for the pushes on their way (tests, and a clean shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def aclose(self) -> None:
        if self._tasks:
            _, late = await asyncio.wait(set(self._tasks), timeout=CLOSE_SECONDS)
            for task in late:
                task.cancel()
        if self._client is not None:
            await self._client.aclose()
            self._client = None
