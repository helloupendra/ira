"""The price feed behind Market mode (docs/design/modes.md).

A read-only feed of index prices, set in ira.yaml under ``market`` with its key in .env.
Its JSON goes to the person's clients unchanged, so they draw what the feed says and
nothing else. One request at a time, and a few seconds' cache: however many clients poll,
the feed sees one request in that time.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx

MAX_BYTES = 256 * 1024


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

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()
