"""The price feed behind Market mode (docs/design/modes.md), and ``market_quote``.

A read-only feed of index prices, set in ira.yaml under ``market`` with its key in .env.
Its JSON goes to the person's clients unchanged, so they draw what the feed says and
nothing else. One request at a time, and a few seconds' cache: however many clients poll,
the feed sees one request in that time.

``market_quote`` is the same feed as a tool: one symbol's price, its change on the day and
the time the feed gives for it, for the model and for the fast path (docs/fast-path.md).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from ira.tools.personal import PersonalTool
from ira.tools.registry import ToolError

MAX_BYTES = 256 * 1024
# Other names for what the feed calls NIFTY, BANKNIFTY and GIFT Nifty, letters and digits only.
ALIASES = {"NIFTY50": "NIFTY", "NIFTYBANK": "BANKNIFTY", "GIFT": "GIFTNIFTY"}
_NOT_ALNUM = re.compile(r"[^A-Z0-9]+")
_FRACTION = re.compile(r"(\.\d{6})\d+")


class MarketError(RuntimeError):
    """The feed did not answer with prices; the message names no key."""


class MarketFeed:
    def __init__(
        self,
        url: str,
        key: str | None,
        *,
        key_header: str = "X-Widget-Key",
        seconds: float = 3.0,
        timeout: float = 4.0,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.url = url
        self.headers = {"Accept": "application/json"}
        if key:
            self.headers[key_header] = key
        self.seconds = seconds
        self.clock = clock
        self.client = client or httpx.AsyncClient(timeout=timeout, follow_redirects=False)
        self._owns_client = client is None
        self._lock = asyncio.Lock()
        self._body: dict[str, Any] | None = None
        self._at = 0.0

    async def get(self) -> dict[str, Any]:
        async with self._lock:
            if self._body is not None and self.clock() - self._at < self.seconds:
                return self._body
            body = await self._fetch()
            self._body, self._at = body, self.clock()
            return body

    async def _fetch(self) -> dict[str, Any]:
        try:
            response = await self.client.get(self.url, headers=self.headers)
        except httpx.HTTPError as exc:
            raise MarketError(f"the market feed did not answer ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise MarketError(f"the market feed answered {response.status_code}")
        if len(response.content) > MAX_BYTES:
            raise MarketError("the market feed sent more than 256 KB")
        try:
            body = response.json()
        except ValueError:
            raise MarketError("the market feed did not send JSON") from None
        if not isinstance(body, dict) or not isinstance(body.get("indices"), list):
            raise MarketError("the market feed sent no indices")
        return body

    def symbols(self) -> list[str]:
        """The symbols the feed last sent prices for (NIFTY, BANKNIFTY, SENSEX): what a question
        may name. Their names only: a price is always read from the feed again."""
        body = self._body or {}
        keys = [squash(i.get("key")) for i in body.get("indices") or [] if isinstance(i, dict)]
        if isinstance(body.get("gift"), dict):
            keys.append("GIFTNIFTY")
        return [key for key in keys if key]

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()


def squash(value: Any) -> str:
    """A symbol or name in capitals, letters and digits only: "Nifty 50" is NIFTY50."""
    return _NOT_ALNUM.sub("", str(value or "").upper())


def parse_time(value: Any) -> dt.datetime | None:
    """An ISO 8601 time with its zone ("2026-11-27T09:59:00Z"), else None: a time without its
    zone could be anyone's. .NET's seven decimal places are cut to Python's six."""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = dt.datetime.fromisoformat(_FRACTION.sub(r"\1", value))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def find_quote(body: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    """The feed's quote for a symbol, by its key or its name: NIFTY, "NIFTY 50", "Nifty Bank"."""
    wanted = squash(symbol)
    wanted = ALIASES.get(wanted, wanted)
    for index in body.get("indices") or []:
        if not isinstance(index, dict):
            continue
        names = {squash(index.get("key")), squash(index.get("name"))}
        if wanted in names | {ALIASES.get(name) for name in names}:
            return index
    gift = body.get("gift")
    if wanted == "GIFTNIFTY" and isinstance(gift, dict):
        return {"key": "GIFTNIFTY", **gift}
    return None


def quote_tool(feed: Callable[[], Any], local: Callable[[float], dt.datetime]) -> PersonalTool:
    """``market_quote``: one symbol's price from the market feed, read when it is called.
    ``feed`` gives the feed (None: none is set up); ``local`` puts a time in the person's zone."""

    async def run(arguments: dict[str, Any]) -> Any:
        market = feed()
        if market is None:
            raise ToolError("no market feed is set up on this server")
        symbol = str(arguments.get("symbol") or "").strip()
        if not symbol:
            raise ToolError("name a symbol, such as NIFTY")
        try:
            body = await market.get()
        except MarketError as exc:
            raise ToolError(str(exc)) from None
        index = find_quote(body, symbol)
        if index is None:
            have = [str(i.get("name") or i.get("key")) for i in body.get("indices") or []]
            raise ToolError(f"the market feed has no price for {symbol}; it has {', '.join(have)}")
        moment = parse_time(index.get("updatedUtc"))
        live = index.get("live")
        return {
            "symbol": squash(index.get("key")) or squash(symbol),
            "name": index.get("name") or index.get("key") or symbol,
            "price": index.get("price"),
            "change": index.get("change"),
            "change_percent": index.get("changePercent"),
            # The feed's own time for this price, in the person's time zone.
            "updated": local(moment.timestamp()).isoformat(timespec="seconds") if moment else None,
            "live": live if isinstance(live, bool) else None,
            "market": body.get("state"),
        }

    return PersonalTool(
        name="market_quote",
        description="The latest price of a market index from the market feed (such as NIFTY 50, "
        "BANK NIFTY and SENSEX), with its change on the day and the time of that price. live is "
        "true only while the market is open and the price is fresh; otherwise it is the last "
        "price, as of updated. market is the feed's own word for the session. Read only.",
        parameters={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "NIFTY, BANKNIFTY, SENSEX, ..."}
            },
            "required": ["symbol"],
        },
        tier=0,
        source="ira",
        label="market feed",
        run=run,
        skill="market",
    )
