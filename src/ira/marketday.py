"""Market mode's two moments in a trading day (docs/design/modes.md, "context").

At 09:10 IST, when the market feed says the market opens today, Ira offers Market mode:
"Market khulne wala hai. Market mode on karun?" (Haan / Abhi nahi / Roz khud karo). For a
person who said "Roz khud karo" it switches by itself, until the 15:30 close, unless they
are in the middle of something else (Kaam): then it only offers. After the close it offers
to step back to the mode they were in before. An offer never changes anything by itself,
and a day the feed cannot vouch for (a holiday, the feed down) has no offer at all.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from ira.market import MarketError
from ira.modes import DEFAULT_MODE, Mode

if TYPE_CHECKING:
    from ira.runtime import Runtime

log = logging.getLogger("ira.marketday")

IST = ZoneInfo("Asia/Kolkata")
OFFER_AT = dt.time(9, 10)
CLOSE_AT = dt.time(15, 30)
STEP_BACK_AT = dt.time(15, 35)
OFFER_TEXT = "Market khulne wala hai. Market mode on karun?"
STEP_BACK_TEXT = "Aaj ki trading poori. Wapas {label} mode mein chalein?"
OPENING_STATES = ("preopen", "open")


def next_moment(now: float) -> tuple[float, str]:
    """The next offer ("open", 09:10) or step back ("close", 15:35), Monday to Friday, IST."""
    today = dt.datetime.fromtimestamp(now, IST)
    for days in range(8):
        day = (today + dt.timedelta(days=days)).date()
        if day.weekday() >= 5:
            continue
        for at, kind in ((OFFER_AT, "open"), (STEP_BACK_AT, "close")):
            when = dt.datetime.combine(day, at, IST).timestamp()
            if when > now:
                return when, kind
    raise AssertionError("a weekday comes within a week")


def close_of(now: float) -> float:
    """Today's 15:30 IST, as a timestamp."""
    day = dt.datetime.fromtimestamp(now, IST).date()
    return dt.datetime.combine(day, CLOSE_AT, IST).timestamp()


def offer(mode: Mode, text: str, *, daily: bool) -> dict[str, Any]:
    """The card a client shows: Haan switches to ``mode``; ``daily`` adds Roz khud karo."""
    return {"type": "mode_suggestion", "mode": mode.value, "text": text, "daily": daily}


class MarketDay:
    def __init__(
        self,
        runtime: Runtime,
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self.runtime = runtime
        self.clock = clock
        self.sleep = sleep

    async def run(self) -> None:
        while True:
            when, kind = next_moment(self.clock())
            await self.sleep(max(0.0, when - self.clock()))
            try:
                await (self.at_open() if kind == "open" else self.at_close())
            except Exception:
                log.exception("Market mode's %s moment failed", kind)
            await self.sleep(1)  # past the moment, so it is not taken twice

    def people(self) -> list[int]:
        """Everyone with a paired device: the people a client can show a card to."""
        hub = self.runtime.hub
        if hub is None:
            return []
        return [u.id for u in self.runtime.accounts.users() if hub.devices.for_user(u.id)]

    async def at_open(self) -> int:
        """Offer Market mode (or switch, for "Roz khud karo") on a day the market opens.
        Returns how many people heard of it."""
        if self.runtime.market is None:
            return 0
        try:
            prices = await self.runtime.market.get()
        except MarketError as exc:
            log.warning("no Market mode offer today: %s", exc)
            return 0
        if prices.get("state") not in OPENING_STATES:
            return 0  # a holiday: the feed knows, the clock does not
        modes, told = self.runtime.assistant.modes, 0
        for user_id in self.people():
            now = modes.get(user_id)
            if now.mode is Mode.MARKET:
                continue
            if modes.daily(user_id) and now.mode is DEFAULT_MODE:
                state = modes.set(user_id, Mode.MARKET, "context", until=close_of(self.clock()))
                await self.runtime.mode_changed(user_id, state)
            else:
                await self.tell(user_id, offer(Mode.MARKET, OFFER_TEXT, daily=True))
            told += 1
        return told

    async def at_close(self) -> int:
        """After the close: a context Market mode has stepped back by itself, so the clients
        are told; a Market mode the person chose is offered a way back."""
        modes, told = self.runtime.assistant.modes, 0
        for user_id in self.people():
            now = modes.get(user_id)
            if now.mode is not Mode.MARKET:
                if modes.daily(user_id):
                    await self.runtime.mode_changed(user_id, now)
                    told += 1
                continue
            back = modes.before(user_id)
            if back is Mode.MARKET:
                back = DEFAULT_MODE
            await self.tell(
                user_id, offer(back, STEP_BACK_TEXT.format(label=back.label), daily=False)
            )
            told += 1
        return told

    async def tell(self, user_id: int, card: dict[str, Any]) -> None:
        hub = self.runtime.hub
        if hub is None:
            return
        await hub.send_to_person(user_id, card)
        hub.tell_listeners(user_id, card, kind="mode_suggestion")
