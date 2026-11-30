"""Drop links: a link the owner gives to anyone, who can then put files and text in the
owner's Drop without an account: once by default, or until the link expires.

Whoever opens the link can send through it and do nothing else. Nothing is read or listed
through it, and its page says nothing about whose Drop it is. The link's token is shown once,
when it is made; only its SHA-256 is kept, so the database cannot give it back.

A send is claimed in one UPDATE before any of it is kept, so of two sends at once through a
one-time link, one gets it and the other is told the link no longer works. Its files then
come one per request (a Cloudflare tunnel refuses bodies over 100 MB), each tied to the send
by a second token of its own. What arrives becomes ordinary Drop items, marked with the
link's label and the sender's name. Those are someone else's words: Ira reads them as data.

A file's type comes from its first bytes, never from its name or the type the browser
claimed, and its name is made to agree. Nothing personal reaches a log: only ids and counts.
"""

from __future__ import annotations

import datetime as dt
import hmac
import logging
import secrets
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import IO, Any

from ira.accounts import LoginLimiter
from ira.drop import Drop, DropError, Item, clean_name
from ira.security import sha256_hex
from ira.store import Store

log = logging.getLogger("ira.droplinks")

MB = 1024 * 1024
EXPIRIES = {"1h": 3600, "24h": 86400, "7d": 7 * 86400}
DEFAULT_EXPIRY = "24h"
MAX_FILES = 20  # in one send
MAX_TOTAL_BYTES = 200 * MB  # one send's files together; each is also held to Drop's own limit
MAX_TEXT = 20_000  # characters
MAX_WORDS = 40  # a label, or the sender's name
UNTIL_EXPIRY_SENDS = 50  # a link that works until it expires still stops after this many
MAX_OPEN_LINKS = 50  # per person
SEND_SECONDS = 2 * 3600  # for a send's files to arrive, once it is claimed
SNIFF_BYTES = 512

# Per address, over every link: requests in 10 minutes, and tries at a link that does not
# work in 15 minutes (a send of 20 files is 22 requests).
REQUESTS = 60
MISSES = 20


class LinkClosed(DropError):
    """Unknown, used, expired or revoked: the same answer for each, so it tells nothing."""

    def __init__(self) -> None:
        super().__init__("this link no longer works", 404)


def _iso(at: float) -> str:
    return dt.datetime.fromtimestamp(at, dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_words(value: Any, limit: int = MAX_WORDS) -> str:
    """A label or a name, as plain words: letters of any script (with their marks), digits,
    spaces and . ' - &. Never < > quotes or brackets, so it reads as a name wherever shown."""
    text = unicodedata.normalize("NFC", str(value or ""))
    kept = "".join(
        ch if unicodedata.category(ch)[0] in "LMN" or ch in ".'-&" else " " for ch in text
    )
    return " ".join(kept.split())[:limit].strip()


def from_label(label: str, sender: str) -> str:
    """What a link's items say they came from: "link: Ramesh", "Ramesh K (link: Ramesh)"."""
    where = f"link: {label}" if label else "a drop link"
    return f"{sender} ({where})" if sender else where


HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
ZIP_NAMES = ("zip", "docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "apk", "jar", "ipa")


def _utf8(head: bytes) -> bool:
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        return exc.start >= len(head) - 3  # only a character cut off at the end
    return True


def sniff(head: bytes) -> tuple[str, tuple[str, ...]]:
    """A file's type from its first bytes, and the extensions its name may end with (none:
    any). Unknown bytes are application/octet-stream; nothing is ever HTML or SVG."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ("png",)
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ("jpg", "jpeg")
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif", ("gif",)
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp", ("webp",)
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav", ("wav",)
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in HEIF_BRANDS:
            return "image/heic", ("heic", "heif")
        if brand in (b"avif", b"avis"):
            return "image/avif", ("avif",)
        if brand == b"qt  ":
            return "video/quicktime", ("mov",)
        if brand.startswith(b"3g"):
            return "video/3gpp", ("3gp", "3g2")
        if brand in (b"M4A ", b"M4B "):
            return "audio/mp4", ("m4a", "m4b")
        return "video/mp4", ("mp4", "m4v")
    if head.startswith(b"%PDF-"):
        return "application/pdf", ("pdf",)
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "application/zip", ZIP_NAMES
    if head.startswith(b"\x1f\x8b"):
        return "application/gzip", ("gz", "tgz")
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm", ("webm", "mkv")
    if head.startswith(b"OggS"):
        return "audio/ogg", ("ogg", "oga", "opus")
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg", ("mp3",)
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff", ("tif", "tiff")
    if head and b"\x00" not in head and _utf8(head):
        return "text/plain", ()
    return "application/octet-stream", ()


def named(name: str | None, extensions: tuple[str, ...]) -> str:
    """The sender's file name, cleaned, ending in an extension its bytes agree with: a PNG
    named "page.html" is kept as "page.html.png", so nothing opens it as a web page."""
    base = clean_name(name)
    if not extensions:
        return base
    extension = base.rsplit(".", 1)[-1].lower() if "." in base else ""
    return base if extension in extensions else f"{base}.{extensions[0]}"


@dataclass(frozen=True)
class Link:
    id: int
    user_id: int
    label: str
    once: bool
    sends: int
    sends_left: int
    created_at: float
    expires_at: float
    revoked_at: float | None

    def open(self, now: float) -> bool:
        return self.revoked_at is None and self.expires_at > now and self.sends_left > 0

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "once": self.once,
            "sends": self.sends,
            "sends_left": self.sends_left,
            "created_at": _iso(self.created_at),
            "expires_at": _iso(self.expires_at),
        }


def _link(row: Any) -> Link:
    return Link(
        id=row["id"],
        user_id=row["user_id"],
        label=row["label"],
        once=bool(row["once"]),
        sends=row["sends"],
        sends_left=row["sends_left"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        revoked_at=row["revoked_at"],
    )


@dataclass(frozen=True)
class Send:
    """One send through a link: what the sender said would come, and what has."""

    id: int
    link_id: int
    user_id: int
    label: str
    sender: str
    files: int
    arrived: int
    photos: int
    videos: int
    others: int
    text: bool
    done: bool

    @property
    def source(self) -> str:
        return from_label(self.label, self.sender)


def _send(row: Any) -> Send:
    return Send(
        id=row["id"],
        link_id=row["link_id"],
        user_id=row["user_id"],
        label=row["label"],
        sender=row["sender"],
        files=row["files"],
        arrived=row["arrived"],
        photos=row["photos"],
        videos=row["videos"],
        others=row["others"],
        text=bool(row["text"]),
        done=row["done_at"] is not None,
    )


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def summary(send: Send) -> tuple[str, str]:
    """The owner's one notification for a send: "Ramesh ne 3 photos aur text bheja"."""
    parts = [
        _plural(count, word)
        for count, word in ((send.photos, "photo"), (send.videos, "video"), (send.others, "file"))
        if count
    ]
    if send.text:
        parts.append("text")
    what = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} aur {parts[-1]}"
    who = send.sender or send.label or "Kisi"
    where = f"link “{send.label}”" if send.label else "aapke drop link"
    text = f"Aapke Drop mein, {where} se."
    if send.arrived < send.files:
        text += f" {send.files - send.arrived} of {send.files} files nahi aayi."
    return f"{who} ne {what or 'kuch nahi'} bheja", text


_SEND_ROW = (
    "SELECT s.*, l.label FROM drop_link_sends s JOIN drop_links l ON l.id = s.link_id "
    "WHERE s.id = ?"
)


class DropLinks:
    def __init__(self, store: Store, drop: Drop, *, clock: Callable[[], float] = time.time) -> None:
        self.store = store
        self.drop = drop
        self.clock = clock
        self.requests = LoginLimiter(limit=REQUESTS, window=600, clock=clock)
        self.misses = LoginLimiter(limit=MISSES, window=900, clock=clock)

    # Each address's limits.

    def allow(self, address: str) -> bool:
        """Count one request from an address; False once it made too many, or too many tries
        at links that do not work."""
        key = f"droplink:{address}"
        if self.misses.blocked(key):
            return False
        return self.requests.take(key) is not None

    def missed(self, address: str) -> None:
        self.misses.fail(f"droplink:{address}")

    # The owner's side.

    def make(
        self, user_id: int, *, label: Any = "", expires: str = DEFAULT_EXPIRY, once: bool = True
    ) -> tuple[str, Link]:
        """A new link. Returns (token, link); the token is shown this once."""
        if expires not in EXPIRIES:
            raise DropError(f"expires is one of {', '.join(EXPIRIES)}")
        now = self.clock()
        if len(self.open_links(user_id)) >= MAX_OPEN_LINKS:
            raise DropError(f"at most {MAX_OPEN_LINKS} links at once: revoke one first", 409)
        token = secrets.token_urlsafe(32)
        cursor = self.store.execute(
            "INSERT INTO drop_links (user_id, token_hash, label, once, sends_left, "
            "created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                sha256_hex(token),
                clean_words(label),
                int(once),
                1 if once else UNTIL_EXPIRY_SENDS,
                now,
                now + EXPIRIES[expires],
            ),
        )
        link_id = int(cursor.lastrowid or 0)
        log.info("drop link %s made, %s", link_id, "once" if once else "until it expires")
        row = self.store.one("SELECT * FROM drop_links WHERE id = ?", (link_id,))
        return token, _link(row)

    def open_links(self, user_id: int) -> list[Link]:
        """The person's links that still work, newest first."""
        rows = self.store.query(
            "SELECT * FROM drop_links WHERE user_id = ? AND revoked_at IS NULL "
            "AND expires_at > ? AND sends_left > 0 ORDER BY id DESC",
            (user_id, self.clock()),
        )
        return [_link(r) for r in rows]

    def revoke(self, user_id: int, link_id: int) -> bool:
        """Stop a link at once, a send under way through it too."""
        cursor = self.store.execute(
            "UPDATE drop_links SET revoked_at = ? WHERE id = ? AND user_id = ? "
            "AND revoked_at IS NULL",
            (self.clock(), link_id, user_id),
        )
        if cursor.rowcount:
            log.info("drop link %s revoked", link_id)
        return cursor.rowcount == 1

    def export(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT * FROM drop_links WHERE user_id = ? ORDER BY id", (user_id,)
        )
        return [_link(r).public() for r in rows]

    def delete_user(self, user_id: int) -> int:
        self.store.execute("DELETE FROM drop_link_sends WHERE user_id = ?", (user_id,))
        return self.store.execute("DELETE FROM drop_links WHERE user_id = ?", (user_id,)).rowcount

    # The sender's side.

    def _row(self, token: str) -> Any:
        """A link's row by its token, whatever its state. The lookup is by the token's hash
        (an index can find it without comparing secrets), and the hash found is compared
        once more in constant time."""
        wanted = sha256_hex(str(token or ""))
        row = self.store.one("SELECT * FROM drop_links WHERE token_hash = ?", (wanted,))
        if row is None or not hmac.compare_digest(row["token_hash"], wanted):
            return None
        return row

    def find(self, token: str) -> Link | None:
        """The link a token opens, while it still works."""
        row = self._row(token)
        if row is None:
            return None
        link = _link(row)
        return link if link.open(self.clock()) else None

    def start(
        self, token: str, *, sender: Any, text: str | None, files: list[tuple[str, int]]
    ) -> tuple[str | None, Send, list[Item]]:
        """Claim a send through a link, after checking what is coming against the limits.

        Returns (the send's own token, the send, the items kept now). The text is kept at
        once; files follow with ``receive``. A send with no files is done here, and its
        token is None.
        """
        sender = clean_words(sender)
        text = (text or "").strip()
        if not text and not files:
            raise DropError("choose a file or write something first")
        if len(text) > MAX_TEXT:
            raise DropError(f"text is limited to {MAX_TEXT:,} characters", 413)
        if len(files) > MAX_FILES:
            raise DropError(f"at most {MAX_FILES} files at a time", 413)
        per_file = self.drop.max_file_bytes
        if any(size < 0 for _, size in files):
            raise DropError("a file's size is not right")
        if any(size > per_file for _, size in files):
            raise DropError(f"a file is limited to {per_file // MB} MB", 413)
        total = sum(size for _, size in files)
        if total > MAX_TOTAL_BYTES:
            raise DropError(f"the files together are limited to {MAX_TOTAL_BYTES // MB} MB", 413)
        row = self._row(token)
        if row is None:
            raise LinkClosed()
        now = self.clock()
        send_token = secrets.token_urlsafe(32)
        with self.store.transaction():
            # One statement takes the link's last send: two at once cannot both get it.
            claimed = self.store.execute(
                "UPDATE drop_links SET sends_left = sends_left - 1, sends = sends + 1, "
                "last_sent_at = ? WHERE id = ? AND sends_left > 0 AND revoked_at IS NULL "
                "AND expires_at > ?",
                (now, row["id"], now),
            )
            if claimed.rowcount != 1:
                raise LinkClosed()
            cursor = self.store.execute(
                "INSERT INTO drop_link_sends (link_id, user_id, token_hash, sender, files, "
                "total, text, created_at, expires_at, done_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["id"],
                    row["user_id"],
                    sha256_hex(send_token),
                    sender,
                    len(files),
                    total,
                    int(bool(text)),
                    now,
                    now + SEND_SECONDS,
                    None if files else now,
                ),
            )
        send_id = int(cursor.lastrowid or 0)
        items: list[Item] = []
        if text:
            try:
                items.append(
                    self.drop.add_text(
                        row["user_id"], text, from_label=from_label(row["label"], sender)
                    )
                )
            except BaseException:
                self._give_back(row["id"], send_id)
                raise
        log.info("drop link %s: send %s, %d file(s) to come", row["id"], send_id, len(files))
        send = _send(self.store.one(_SEND_ROW, (send_id,)))
        return (send_token if files else None), send, items

    def _give_back(self, link_id: int, send_id: int) -> None:
        """Undo a claimed send that kept nothing, so the sender may try again."""
        self.store.execute("DELETE FROM drop_link_sends WHERE id = ?", (send_id,))
        self.store.execute(
            "UPDATE drop_links SET sends_left = sends_left + 1, sends = sends - 1 WHERE id = ?",
            (link_id,),
        )

    def sending(self, token: str, send_token: str) -> Send:
        """The send a file belongs to, while it may still take files; before its body is read."""
        row = self._row(token)
        if row is None or row["revoked_at"] is not None:
            raise LinkClosed()
        wanted = sha256_hex(str(send_token or ""))
        found = self.store.one(
            "SELECT s.*, l.label FROM drop_link_sends s JOIN drop_links l ON l.id = s.link_id "
            "WHERE s.token_hash = ? AND s.link_id = ?",
            (wanted, row["id"]),
        )
        if found is None or not hmac.compare_digest(found["token_hash"], wanted):
            raise LinkClosed()
        if found["done_at"] is not None or found["expires_at"] <= self.clock():
            raise LinkClosed()
        return _send(found)

    def receive(
        self, token: str, send_token: str, source: IO[bytes], name: str | None, size: int
    ) -> tuple[Item, Send | None]:
        """Keep one file of a send. Returns the item, and the send when this was its last
        file (it is then done, once: never twice for two last files at once)."""
        send = self.sending(token, send_token)
        if size > self.drop.max_file_bytes:
            raise DropError(f"a file is limited to {self.drop.max_file_bytes // MB} MB", 413)
        now = self.clock()
        # A place for this file and its bytes, in one statement: never more files or bytes
        # than the send said, however many arrive at once.
        claimed = self.store.execute(
            "UPDATE drop_link_sends SET started = started + 1, bytes = bytes + ? "
            "WHERE id = ? AND done_at IS NULL AND expires_at > ? AND started < files "
            "AND bytes + ? <= total",
            (size, send.id, now, size),
        )
        if claimed.rowcount != 1:
            raise DropError("this send has had all the files it said it would", 409)
        try:
            mime, extensions = sniff(source.read(SNIFF_BYTES))
            source.seek(0)
            item = self.drop.add_file(
                send.user_id, source, named(name, extensions), mime, from_label=send.source
            )
        except BaseException:
            self.store.execute(
                "UPDATE drop_link_sends SET started = started - 1, bytes = bytes - ? WHERE id = ?",
                (size, send.id),
            )
            raise
        kind = "others"
        if mime.startswith(("image/", "video/")):
            kind = "photos" if mime.startswith("image/") else "videos"
        self.store.execute(
            f"UPDATE drop_link_sends SET arrived = arrived + 1, {kind} = {kind} + 1 WHERE id = ?",
            (send.id,),
        )
        finished = self.store.execute(
            "UPDATE drop_link_sends SET done_at = ? WHERE id = ? AND done_at IS NULL "
            "AND arrived >= files",
            (now, send.id),
        )
        done = _send(self.store.one(_SEND_ROW, (send.id,))) if finished.rowcount == 1 else None
        return item, done

    def ended(self) -> list[Send]:
        """Sends whose time ran out before all their files came: each is done now. One that
        kept nothing gives its use back to the link; the others are returned, to be told."""
        rows = self.store.query(
            "SELECT s.*, l.label FROM drop_link_sends s JOIN drop_links l ON l.id = s.link_id "
            "WHERE s.done_at IS NULL AND s.expires_at <= ?",
            (self.clock(),),
        )
        told = []
        for row in rows:
            closed = self.store.execute(
                "UPDATE drop_link_sends SET done_at = ? WHERE id = ? AND done_at IS NULL",
                (self.clock(), row["id"]),
            )
            if closed.rowcount != 1:
                continue
            if row["arrived"] == 0 and not row["text"]:
                self.store.execute(
                    "UPDATE drop_links SET sends_left = sends_left + 1, sends = sends - 1 "
                    "WHERE id = ? AND revoked_at IS NULL",
                    (row["link_id"],),
                )
                continue
            told.append(_send(row))
        return told
