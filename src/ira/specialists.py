"""Specialists: one voice, several jobs (docs/specialists.md).

Ira stays the one the person talks to. With ``specialists.enabled``, each turn is answered by one
specialist: the market analyst, the desk and servers watcher, news, personal, GitHub, or general.
A specialist is only a few lines of prompt and the tools it may call. It uses the same model
chain, the same conversation and every rule a turn has (the tiers, the PIN, read-then-act,
untrusted text, the reply language, the modes), so choosing one can narrow what a turn may do and
never widen it. General has every tool, as Ira has without specialists, so a turn the rules
cannot place loses nothing.

Choosing one is cheap. Words first, in English, Hinglish and Hindi; a short follow-up stays with
the specialist that answered the last message; the model's ``fast`` tier is asked only when the
words point two ways, and it is given the message alone: never the person's memory, notes, the
conversation or a tool's result. Without an answer from it, General takes the turn.
"""

from __future__ import annotations

import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from typing import Any

from ira.fastpath.words import clean
from ira.models.base import Message
from ira.models.gateway import Gateway, GatewayError
from ira.tools.personal import PersonalTool

log = logging.getLogger(__name__)

# Every specialist may switch the mode: every prompt says how (ira.modes.mode_rule).
COMMON_TOOLS = frozenset({"mode_switch"})
GENERAL = "general"
# Conversations whose last specialist is kept, for follow-ups: the oldest goes first.
REMEMBERED_CONVERSATIONS = 2_000
# This many words or fewer, with no word of any job and nothing to do, follows the last message.
FOLLOW_UP_WORDS = 4


@dataclass(frozen=True)
class Specialist:
    """One job: who answers, what it is for, its prompt lines, and the tools it may call.

    ``tools`` and ``excluded`` are name patterns (``desk_*``); ``skills`` lets in the tools of
    those skills (a device's calendar); ``feed_category`` keeps its ``feed_read`` to one category
    of the feed, whatever the model asks for."""

    id: str
    label: str
    job: str
    lines: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()
    skills: frozenset[str] = frozenset()
    feed_category: str | None = None
    # Its prompt lists the titles of the person's notes and their businesses. Only for the
    # specialists that can read them: a title it cannot open only invites a promise.
    sees_notes: bool = False

    def allows(self, name: str, skill: str | None = None) -> bool:
        if name in COMMON_TOOLS:
            return True
        if any(fnmatchcase(name, pattern) for pattern in self.excluded):
            return False
        if skill is not None and skill in self.skills:
            return True
        return any(fnmatchcase(name, pattern) for pattern in self.tools)

    def narrow(self, offered: Mapping[str, PersonalTool]) -> dict[str, PersonalTool]:
        """Of a person's own tools for a turn, the ones this specialist may call."""
        out: dict[str, PersonalTool] = {}
        for name, extra in offered.items():
            if self.allows(name, extra.skill):
                out[name] = self._scoped(extra)
        return out

    def prompt(self) -> str:
        """Its lines for the system prompt; none for General, which is Ira as she is."""
        if self.id == GENERAL:
            return ""
        lines = "".join(f"- {line}\n" for line in self.lines)
        return (
            f"- You are answering as Ira's {self.label.lower()}: {self.job} You are still Ira, "
            "in her own voice: never say which part of her answers. Only the tools for this job "
            "are on offer; if the request needs something they cannot do, say so in one "
            "sentence, and that they can ask again in other words.\n" + lines
        )

    def _scoped(self, extra: PersonalTool) -> PersonalTool:
        """feed_read kept to this specialist's category: it reads nothing else of the feed."""
        if extra.name != "feed_read" or self.feed_category is None:
            return extra
        category, run = self.feed_category, extra.run

        async def scoped(arguments: dict[str, Any]) -> Any:
            return await run({**arguments, "category": category})

        parameters = {
            **extra.parameters,
            "properties": {
                k: v for k, v in extra.parameters.get("properties", {}).items() if k != "category"
            },
        }
        return replace(
            extra,
            run=scoped,
            parameters=parameters,
            description=f"{extra.description} Here it reads the {category} category only.",
        )


# What each job may call. Tools a server loads from its own files (OpenFNO's desk tools, say)
# are placed by name; `specialists.tools` in ira.yaml adds more.
CATALOGUE: tuple[Specialist, ...] = (
    Specialist(
        id="market",
        label="Market analyst",
        job="prices, indices, option chains, technicals, movers and the market feed.",
        lines=(
            "Every number comes from a tool, with the time it is as of. A price that is not live "
            "says when it was. Say what the data shows; never a forecast as a fact, and no "
            "advice to buy or sell.",
        ),
        tools=("market_quote", "desk_*", "feed_read"),
        excluded=("desk_news", "desk_runs", "desk_server_info"),
        feed_category="Market",
    ),
    Specialist(
        id="desk",
        label="Desk and servers watcher",
        job="the trading desk's runs and status, its alerts, and the servers' health and setup.",
        lines=(
            "Asked about the servers, their health or configuration, call server_info (this Ira "
            "server) and desk_server_info (the trading desk's server), each one you have, and "
            "report both, naming which server each part is about.",
            "Never guess a service's state, a time or a version: say what a tool returned, and "
            "what it could not read.",
        ),
        tools=("trading_desk", "desk_runs", "desk_server_info", "desk_data_catalog")
        + ("server_info", "feed_read"),
    ),
    Specialist(
        id="news",
        label="News desk",
        job="the news: the desk's news, the news feeds and web search.",
        lines=("Name each source by its site and date.",),
        tools=("desk_news", "news_search", "web_search", "video_find"),
    ),
    Specialist(
        id="personal",
        label="Personal assistant",
        job="the person's notes, schedule, tasks, reminders, calendar and the people in their "
        "life.",
        tools=("note_*", "notes_*", "remind_me", "my_reminders", "remember_person")
        + ("forget_person", "remember_business", "*calendar*"),
        skills=frozenset({"memory", "notes", "reminders", "calendar", "alarm", "timer"}),
        sees_notes=True,
    ),
    Specialist(
        id="github",
        label="GitHub watcher",
        job="the person's GitHub activity: pull requests, reviews, issues, releases and CI runs.",
        lines=("Read the GitHub category of the feed with feed_read before answering.",),
        tools=("feed_read", "github_*"),
        feed_category="GitHub",
    ),
    Specialist(
        id=GENERAL,
        label="General",
        job="anything else.",
        tools=("*",),
        sees_notes=True,
    ),
)

# Words that place a message, after ira.fastpath.words.clean. A strong word counts twice, so that
# "latest nifty price" is the market's, not news; two-word entries are matched on neighbours.
_STRONG = 2


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


def _table(strong: str, weak: str = "", pairs: tuple[str, ...] = ()) -> dict[str, int]:
    """One job's words: {word: points}. Each strong word and each pair counts twice."""
    table = dict.fromkeys(_words(weak), 1)
    table.update(dict.fromkeys(_words(strong) | set(pairs), _STRONG))
    return table


WORDS: dict[str, dict[str, int]] = {
    "market": _table(
        "nifty banknifty sensex finnifty midcap smallcap vix option options oi pcr strike strikes"
        " expiry premium greeks iv rsi macd ema sma vwap supertrend technical technicals"
        " indicator indicators ohlc candle candles chart movers gainers losers निफ्टी सेंसेक्स",
        "market bazaar bazar price prices quote bhav bhaav rate stock stocks share shares index"
        " trend support resistance intraday nse bse company fundamentals बाजार भाव शेयर",
        ("option chain", "bank nifty"),
    ),
    "desk": _table(
        "desk server servers sentinel pager cloudflared fail2ban uptime systemd swap deploy"
        " deployed deployment backup backups archive ingestion configuration सर्वर डेस्क",
        "cpu ram disk load service services restart restarted config setup health database db"
        " runs backtest backtests alert alerts container containers version",
        ("morning check",),
    ),
    "news": _table(
        "news khabar khabre khabren khabrein samachar headline headlines akhbar akhbaar bulletin"
        " खबर ख़बर समाचार",
        "announcement announcements latest happened",
    ),
    "personal": _table(
        "note notes todo schedule routine remind reminder reminders calendar agenda meeting"
        " meetings appointment appointments birthday alarm timer याद नोट",
        "task tasks kaam plan plans yaad dilana diary",
        ("to do", "yaad dilana", "yaad rakho"),
    ),
    "github": _table(
        "github pr prs repo repos repository ci workflow workflows",
        "commit commits merged merge branch branches issue issues release releases review reviews",
        ("pull request", "pull requests"),
    ),
}
# How a message that leans on the last one opens: "aur kal ka?", "what about bank nifty".
FOLLOW_UP = _words(
    "aur and also phir then uska uski uske iska iski iske usme isme woh wo vo that it same more"
    " aage kal parson yesterday tomorrow"
)
# A short message with one of these asks for something done ("YouTube on karo"), not more of the
# last answer: it is not taken for a follow-up, so a narrower job never stands in its way.
ACT_WORDS = _words(
    "karo kar kardo kijiye open kholo chalao chala play bajao band bhejo send call set lagao laga"
    " start stop delete hatao likho write add on off"
)

ROUTER_RULE = (
    "You choose who should answer one message to a personal assistant. The message may be "
    "English, Hindi or Hinglish. Answer with one id from the list and nothing else."
)


@dataclass(frozen=True)
class Route:
    """Who answers a turn, and how that was decided: words, screen, follow-up, model, default."""

    specialist: Specialist
    how: str


@dataclass
class Specialists:
    """The router: picks a specialist for each turn and remembers the last, per conversation."""

    gateway: Gateway | None = None
    # The model tier asked when the words point two ways; None, or a tier not configured: never.
    tier: str | None = "fast"
    seconds: float = 4.0
    follow_seconds: float = 30 * 60
    extra_tools: Mapping[str, list[str]] = field(default_factory=dict)
    clock: Callable[[], float] = time.monotonic

    def __post_init__(self) -> None:
        self.by_id: dict[str, Specialist] = {}
        for specialist in CATALOGUE:
            more = tuple(self.extra_tools.get(specialist.id, ()))
            self.by_id[specialist.id] = replace(specialist, tools=specialist.tools + more)
        self._last: OrderedDict[str, tuple[str, float]] = OrderedDict()

    @property
    def general(self) -> Specialist:
        return self.by_id[GENERAL]

    def last(self, conversation_id: str) -> Specialist | None:
        """The specialist that answered this conversation's last message, while it is recent."""
        kept = self._last.get(conversation_id)
        if kept is None or self.clock() - kept[1] > self.follow_seconds:
            return None
        return self.by_id.get(kept[0])

    def remember(self, conversation_id: str, specialist: Specialist) -> None:
        self._last[conversation_id] = (specialist.id, self.clock())
        self._last.move_to_end(conversation_id)
        while len(self._last) > REMEMBERED_CONVERSATIONS:
            self._last.popitem(last=False)

    async def route(
        self,
        text: str,
        conversation_id: str,
        *,
        on_screen: str | None = None,
        others: bool = False,
    ) -> Route:
        """Who answers ``text``. ``on_screen``: the feed category the person asks from.
        ``others``: someone else wrote it (a forwarded message): General, as without
        specialists, so that their words choose nothing."""
        if others:
            route = Route(self.general, "default")
        else:
            route = await self._choose(text, conversation_id, on_screen)
        self.remember(conversation_id, route.specialist)
        return route

    async def _choose(self, text: str, conversation_id: str, on_screen: str | None) -> Route:
        scores = score(text)
        ranked = sorted(scores.items(), key=lambda item: -item[1])
        if ranked and (len(ranked) == 1 or ranked[0][1] >= 2 * ranked[1][1]):
            return Route(self.by_id[ranked[0][0]], "words")
        before = self.last(conversation_id)
        if not ranked:
            screen = self._for_category(on_screen)
            if screen is not None:
                return Route(screen, "screen")
            if before is None or before.id == GENERAL:
                return Route(self.general, "default")
            if follows_on(text):
                return Route(before, "follow-up")
            candidates = [before.id, GENERAL]
        else:
            top = ranked[0][1]
            candidates = [sid for sid, points in ranked if points * 2 > top] + [GENERAL]
        chosen = await self._ask_model(text, candidates, before)
        if chosen is not None:
            return Route(self.by_id[chosen], "model")
        # No answer: the last job, when the words name it too; else General, which has every tool.
        if before is not None and before.id in scores:
            return Route(before, "follow-up")
        return Route(self.general, "default")

    def _for_category(self, category: str | None) -> Specialist | None:
        if not category:
            return None
        wanted = category.strip().lower()
        return next(
            (s for s in self.by_id.values() if (s.feed_category or "").lower() == wanted), None
        )

    async def _ask_model(
        self, text: str, candidates: list[str], before: Specialist | None
    ) -> str | None:
        """The fast tier's choice among ``candidates``, or None. It is given the message alone,
        and which specialist answered the last one: nothing the person keeps with Ira."""
        if self.gateway is None or self.tier is None or self.tier not in self.gateway.tiers:
            return None
        listed = "\n".join(f"- {sid}: {self.by_id[sid].job}" for sid in candidates)
        last = f"\nThe last message was answered by: {before.id}." if before is not None else ""
        messages = [
            Message(role="system", content=ROUTER_RULE),
            Message(role="user", content=f"Choices:\n{listed}{last}\n\nThe message: {text}"),
        ]
        try:
            response = await self.gateway.chat(
                messages, None, tier=self.tier, purpose="route", seconds=self.seconds
            )
        except GatewayError as exc:
            log.warning("choosing a specialist failed: %s", exc)
            return None
        words = re.findall(r"[a-z]+", (response.text or "").lower())
        return next((word for word in words if word in candidates), None)


def score(text: str) -> dict[str, int]:
    """Each job's points for these words: only the jobs any word names."""
    words = clean(text)
    pairs = [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
    out: dict[str, int] = {}
    for sid, table in WORDS.items():
        points = sum(table.get(word, 0) for word in words) + sum(table.get(p, 0) for p in pairs)
        if points:
            out[sid] = points
    return out


def follows_on(text: str) -> bool:
    """A message that leans on the last one: short, or opening with "aur", "and", "what about"."""
    words = clean(text)
    if words and (words[0] in FOLLOW_UP or words[:2] == ["what", "about"]):
        return True
    return 0 < len(words) <= FOLLOW_UP_WORDS and not ACT_WORDS.intersection(words)
