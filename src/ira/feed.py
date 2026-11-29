"""Your feed: messages your own systems push in, kept for one account and nobody else's.

A trading desk's alerts, a server's pager, the owner's GitHub activity: each item has a
category ("Market", "GitHub"), a section inside it ("Trades", "CI"), its text as it was sent
(Telegram-style HTML: <b>, <i>, <code>, <pre>, <a>), a time and a severity. ``feed.owner``
in ira.yaml names the one account it belongs to; for every other account it does not exist.
Clients draw the text from an allow-list of tags and escape the rest; the model is given it
as plain text inside a data wrapper, since whoever wrote it is not the person asking.
"""

from __future__ import annotations

import datetime as dt
import hmac
import html
import re
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from ira.accounts import Accounts
from ira.store import Store

DAY = 86400
BATCH = 1000
SEVERITIES = ("info", "warn", "high")
DEFAULT_CATEGORY = "Market"
MAX_NAME = 40
MAX_KEY = 200
MIN_KEY_CHARS = 24  # the shared key: long enough that guessing it is hopeless
MODEL_TEXT_CHARS = 500  # of one item, as the model reads it
MODEL_ITEMS = 40

# A category's or a section's name: letters of any script, digits, spaces and a few marks.
# Never < > or quotes, so a name can be listed in a tool's description and read as a name.
NAME = re.compile(r"^[^\W_](?:[\wऀ-ॿ .&/()+:'-]{0,39})$")
KEY = re.compile(r"^[\x21-\x7e]{1,200}$")


class FeedError(ValueError):
    """An item the feed refuses; the message is safe to send back to the sender."""


def clean_name(value: Any, what: str) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise FeedError(f"{what} is empty")
    if len(text) > MAX_NAME:
        raise FeedError(f"{what} is longer than {MAX_NAME} characters")
    if not NAME.fullmatch(text):
        raise FeedError(f"{what} may hold letters, digits, spaces and . & / ( ) + : ' - only")
    return text


def key_matches(given: str | None, key: str) -> bool:
    """The sender's key against ours, in constant time."""
    return bool(given) and hmac.compare_digest(str(given).encode(), key.encode())


def parse_time(value: str) -> float:
    """An ISO 8601 time ("2026-11-30T03:45:10Z"); one without a zone is UTC."""
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        raise FeedError("ts must be an ISO 8601 time, such as 2026-11-30T03:45:10Z") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    return moment.timestamp()


_ANCHOR = re.compile(
    r"<a\b[^>]{0,500}?href\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)[^>]{0,500}>(.*?)</a\s*>",
    re.IGNORECASE | re.DOTALL,
)
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"</?[A-Za-z][\w-]*(?:\s[^>]{0,500})?/?>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def plain_text(text: str) -> str:
    """What a Telegram-style HTML message says, as plain text: tags go, a link keeps its
    address after its words, entities become characters."""

    def link(match: re.Match[str]) -> str:
        href = html.unescape(match.group(1).strip("\"'")).strip()
        words = _TAG.sub("", match.group(2))
        shown = html.unescape(words).strip()
        return words if not href or shown == href else f"{words} ({href})"

    out = _ANCHOR.sub(link, text)
    out = _BREAK.sub("\n", out)
    out = _TAG.sub("", out)
    out = _CONTROL.sub("", html.unescape(out))
    lines = [line.rstrip() for line in out.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip()


def _item(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "category": row["category"],
        "section": row["section"],
        "text": row["text"],
        "severity": row["severity"],
        "at": row["at"],
        "received_at": row["received_at"],
    }


class Window:
    """At most ``per_minute`` in any minute, for the whole server."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self.clock = clock
        self._taken: deque[float] = deque()

    def take(self) -> float | None:
        """None when this one may go; else the seconds until one may."""
        now = self.clock()
        while self._taken and now - self._taken[0] >= 60:
            self._taken.popleft()
        if len(self._taken) >= self.per_minute:
            return max(1.0, 60 - (now - self._taken[0]))
        self._taken.append(now)
        return None


class Feed:
    def __init__(
        self,
        store: Store,
        accounts: Accounts,
        *,
        owner: str | None,
        key: str = "",
        keep_days: int = 30,
        max_text: int = 16_000,
        per_minute: int = 240,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.accounts = accounts
        self.owner = owner
        self._key = key
        self.keep_days = keep_days
        self.max_text = max_text
        self.window = Window(per_minute)  # what the sender may post, for the whole server
        self.clock = clock

    def key_matches(self, given: str | None) -> bool:
        """The sender's key against the feed's, in constant time; no key set matches none."""
        return bool(self._key) and key_matches(given, self._key)

    # Whose it is. Asked afresh each time: an owner whose account was removed has no feed.

    def owner_id(self) -> int | None:
        if not self.owner:
            return None
        if self.owner.isdigit():
            user = self.accounts.get_user(int(self.owner))
        else:
            user = self.accounts.find_user(self.owner)
        return user.id if user is not None else None

    def is_owner(self, user_id: int | None) -> bool:
        return user_id is not None and user_id == self.owner_id()

    # Writing.

    def add(
        self,
        user_id: int,
        *,
        section: str,
        text: str,
        category: str | None = None,
        severity: str = "info",
        at: float | None = None,
        key: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Keep an item; (the item, True), or (the one already kept, False) when ``key``
        was seen before, so a sender's retry never makes a second."""
        category = clean_name(category or DEFAULT_CATEGORY, "category")
        section = clean_name(section, "section")
        if severity not in SEVERITIES:
            raise FeedError(f"severity is one of {', '.join(SEVERITIES)}")
        text = str(text or "")
        if not text.strip():
            raise FeedError("text is empty")
        if len(text) > self.max_text:
            raise FeedError(f"text is longer than {self.max_text} characters")
        if key is not None and not KEY.fullmatch(key):
            raise FeedError(f"id is 1 to {MAX_KEY} printable characters, without spaces")
        now = self.clock()
        # A time ahead of this server's clock counts as now: the item is kept, in order.
        at = now if at is None else min(float(at), now)
        with self.store.transaction():
            if key is not None:
                row = self.store.one(
                    "SELECT * FROM feed_items WHERE user_id = ? AND key = ?", (user_id, key)
                )
                if row is not None:
                    return _item(row), False
            category = self._spelling(user_id, "category", category)
            section = self._spelling(user_id, "section", section, category)
            cursor = self.store.execute(
                "INSERT INTO feed_items (user_id, category, section, text, plain, severity, at, "
                "received_at, key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, category, section, text, plain_text(text), severity, at, now, key),
            )
            row = self.store.one("SELECT * FROM feed_items WHERE id = ?", (cursor.lastrowid,))
        assert row is not None
        return _item(row), True

    def _spelling(self, user_id: int, column: str, name: str, category: str | None = None) -> str:
        """The spelling already kept for this name ("trades" joins "Trades")."""
        where, params = f"user_id = ? AND {column} = ? COLLATE NOCASE", [user_id, name]
        if category is not None:
            where += " AND category = ?"
            params.append(category)
        row = self.store.one(f"SELECT {column} FROM feed_items WHERE {where} LIMIT 1", params)
        return row[column] if row is not None else name

    # Reading: only ever one person's rows, by the id the caller was checked to be.

    @staticmethod
    def _where(
        user_id: int,
        category: str | None,
        section: str | None,
        since: float | None,
        query: str | None,
    ) -> tuple[list[str], list[Any]]:
        where, params = ["user_id = ?"], [user_id]
        if category:
            where.append("category = ? COLLATE NOCASE")
            params.append(" ".join(category.split()))
        if section:
            where.append("section = ? COLLATE NOCASE")
            params.append(" ".join(section.split()))
        if since is not None:
            where.append("at >= ?")
            params.append(since)
        for word in (query or "").split()[:8]:
            escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("plain LIKE ? ESCAPE '\\'")
            params.append(f"%{escaped}%")
        return where, params

    def items(
        self,
        user_id: int,
        *,
        category: str | None = None,
        section: str | None = None,
        since: float | None = None,
        query: str | None = None,
        before: float | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Newest first (by when each happened, then by id)."""
        where, params = self._where(user_id, category, section, since, query)
        if before is not None and before_id is not None:
            where.append("(at < ? OR (at = ? AND id < ?))")
            params += [before, before, before_id]
        elif before is not None:
            where.append("at < ?")
            params.append(before)
        rows = self.store.query(
            f"SELECT * FROM feed_items WHERE {' AND '.join(where)} "
            "ORDER BY at DESC, id DESC LIMIT ?",
            (*params, limit),
        )
        return [_item(r) for r in rows]

    def sections(
        self,
        user_id: int,
        *,
        category: str | None = None,
        section: str | None = None,
        since: float | None = None,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        """Each section's count, its newest time and its newest id (for unread marks)."""
        where, params = self._where(user_id, category, section, since, query)
        rows = self.store.query(
            "SELECT category, section, COUNT(*) AS count, MAX(at) AS last_at, MAX(id) AS last_id "
            f"FROM feed_items WHERE {' AND '.join(where)} GROUP BY category, section "
            "ORDER BY category COLLATE NOCASE, section COLLATE NOCASE",
            params,
        )
        return [dict(r) for r in rows]

    def categories(self, user_id: int) -> list[dict[str, Any]]:
        """The categories, Market first, each with its sections."""
        out: dict[str, dict[str, Any]] = {}
        for row in self.sections(user_id):
            category = out.setdefault(
                row["category"],
                {"name": row["category"], "count": 0, "last_at": 0.0, "last_id": 0, "sections": []},
            )
            category["count"] += row["count"]
            category["last_at"] = max(category["last_at"], row["last_at"])
            category["last_id"] = max(category["last_id"], row["last_id"])
            category["sections"].append(
                {k: row[k] for k in ("count", "last_at", "last_id")} | {"name": row["section"]}
            )
        return sorted(out.values(), key=lambda c: (c["name"] != DEFAULT_CATEGORY, c["name"]))

    def clean(self, now: float | None = None) -> int:
        return clean(self.store, self.keep_days, self.clock() if now is None else now)


# A person's own rows, whether or not the feed is on now: their export, their deletion, and
# the hourly clean, which goes on after ira.yaml stops naming an owner.


def export(store: Store, user_id: int) -> list[dict[str, Any]]:
    rows = store.query(
        "SELECT * FROM feed_items WHERE user_id = ? ORDER BY at DESC, id DESC", (user_id,)
    )
    return [_item(r) for r in rows]


def delete_user(store: Store, user_id: int) -> int:
    return store.execute("DELETE FROM feed_items WHERE user_id = ?", (user_id,)).rowcount


def clean(store: Store, keep_days: int, now: float | None = None) -> int:
    """Delete items older than ``keep_days``, by when they happened, a thousand at a time."""
    cutoff = (time.time() if now is None else now) - keep_days * DAY
    total = 0
    while True:
        cursor = store.execute(
            "DELETE FROM feed_items WHERE rowid IN "
            f"(SELECT rowid FROM feed_items WHERE at < ? LIMIT {BATCH})",
            (cutoff,),
        )
        total += cursor.rowcount
        if cursor.rowcount < BATCH:
            return total


# --- for the model ------------------------------------------------------------------

_SPAN = re.compile(r"^(\d{1,4})\s*(m|min|h|d)$")


def since_of(value: str | None, now: dt.datetime) -> float | None:
    """Where a window starts, from "today", "yesterday", "30m", "2h", "7d", a date or a time,
    in the person's own zone (``now`` carries it)."""
    text = " ".join(str(value or "").lower().split())
    if not text or text in ("all", "any", "ever"):
        return None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if text in ("today", "aaj", "आज"):
        return midnight.timestamp()
    if text in ("yesterday", "kal", "कल"):
        return (midnight - dt.timedelta(days=1)).timestamp()
    span = _SPAN.fullmatch(text)
    if span:
        unit = {"m": 60, "min": 60, "h": 3600, "d": DAY}[span.group(2)]
        return now.timestamp() - int(span.group(1)) * unit
    try:
        moment = dt.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        raise FeedError(
            "since is today, yesterday, a span such as 30m, 2h or 7d, or a date or time"
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=now.tzinfo)
    return moment.timestamp()


def tool_description(categories: list[dict[str, Any]]) -> str:
    named = "; ".join(
        f"{c['name']}: {', '.join(s['name'] for s in c['sections'][:20])}" for c in categories[:8]
    )
    words = (
        "Read the person's feed: messages their own systems sent to Ira (such as their trading "
        "desk's trades, risk and system alerts, or their GitHub activity), newest first, with a "
        "count for each category and section. Use it for any question about those messages: "
        "how many came today, the last one of a section, what one said, which contain a word. "
        "Filter by category and section, since (today, yesterday, 30m, 2h, 7d, or a date or "
        "time) and query (words the text must contain); the counts follow the same filters."
    )
    if named:
        words += f" Its categories and sections now: {named[:600]}."
    return words


TOOL_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "description": "A category, such as Market or GitHub"},
        "section": {"type": "string", "description": "A section in it, such as Trades or CI"},
        "since": {
            "type": "string",
            "description": "today, yesterday, 30m, 2h, 7d, or an ISO date or time",
        },
        "query": {"type": "string", "description": "Words the text must contain"},
        "limit": {"type": "integer", "minimum": 1, "maximum": MODEL_ITEMS},
    },
}


def read_for_model(
    feed: Feed, user_id: int, arguments: dict[str, Any], now: dt.datetime
) -> dict[str, Any]:
    """The feed_read tool's answer: counts first (they survive a cut), then the items."""
    since = since_of(arguments.get("since"), now)
    filters = {
        "category": str(arguments.get("category") or "").strip() or None,
        "section": str(arguments.get("section") or "").strip() or None,
        "since": since,
        "query": str(arguments.get("query") or "").strip()[:100] or None,
    }
    try:
        limit = max(1, min(int(arguments.get("limit") or 20), MODEL_ITEMS))
    except (TypeError, ValueError):
        limit = 20

    def local(at: float, seconds: bool = False) -> str:
        shape = "%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M"
        return dt.datetime.fromtimestamp(at, now.tzinfo).strftime(shape)

    counts = feed.sections(user_id, **filters)
    rows = feed.items(user_id, **filters, limit=limit + 1)
    items = []
    for row in rows[:limit]:
        text = plain_text(row["text"])
        if len(text) > MODEL_TEXT_CHARS:
            text = text[:MODEL_TEXT_CHARS] + " …"
        items.append(
            {
                "category": row["category"],
                "section": row["section"],
                "severity": row["severity"],
                "at": local(row["at"], seconds=True),
                "text": text,
            }
        )
    zone = str(now.tzinfo) if now.tzinfo else "UTC"
    return {
        "now": f"{now:%Y-%m-%d %H:%M} ({zone})",
        "since": local(since) if since is not None else None,
        "total": sum(c["count"] for c in counts),
        "counts": [
            {
                "category": c["category"],
                "section": c["section"],
                "count": c["count"],
                "last": local(c["last_at"]),
            }
            for c in counts
        ],
        "items": items,
        "more": len(rows) > limit,
    }
