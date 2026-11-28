"""Ira's three modes — Market, Kaam and Sukoon — and the rules around them.

One Ira, three moods. A mode changes how Ira looks on a client, how it talks, and how
alerts reach the person; it never changes what needs their yes. This module is pure:
the phrases that switch a mode, each mode's lines for the system prompt, and its alert
policy. Where the current mode is kept, and how devices hear about a change, live with
the store and the channels. docs/design/modes.md has the whole design.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol


class Mode(StrEnum):
    MARKET = "market"  # trading hours: numbers first, alerts at once
    KAAM = "kaam"  # work: tasks, servers, deploys; shows more, says less
    SUKOON = "sukoon"  # the rest of the day: calm, only what matters

    @property
    def label(self) -> str:
        return self.value.capitalize()


DEFAULT_MODE = Mode.SUKOON

# Who set the mode. The person's own choice ("voice", "hand") is never overridden
# by "context"; "default" is what a person starts in.
SOURCES = ("voice", "hand", "context", "default")
PERSONAL_SOURCES = ("voice", "hand")

# What a person says to switch, after the wake word. Matched against the whole
# message once the name, politeness and "mode on" words are taken off, so a
# sentence that merely contains "bas" or "market" never switches anything.
#
# A bare "market" or "kaam" is left out on purpose: "Ira, market?" is a question about the
# market, not a request to switch. So is "bas", which mostly means "stop talking".
PHRASES: dict[Mode, tuple[str, ...]] = {
    Mode.MARKET: (
        "market mode",
        "trading mode",
        "trade mode",
        "market shuru",
        "market chalu",
        "trading shuru",
        "मार्केट मोड",
        "ट्रेडिंग मोड",
        "मार्केट शुरू",
    ),
    Mode.KAAM: (
        "kaam mode",
        "kaam shuru",
        "kaam chalu",
        "work mode",
        "start work",
        "lets start work",
        "let us start work",
        "office mode",
        "काम मोड",
        "काम शुरू",
        "चलो काम शुरू",
    ),
    Mode.SUKOON: (
        "sukoon",
        "sukoon mode",
        "normal mode",
        "calm mode",
        "सुकून",
        "सुकून मोड",
        "नॉर्मल मोड",
    ),
}

# Words that may surround a switch phrase without changing what it asks for.
_FILLER = (
    "hey",
    "ok",
    "okay",
    "please",
    "pls",
    "now",
    "on",
    "karo",
    "kar",
    "do",
    "kardo",
    "kar do",
    "chalu karo",
    "switch to",
    "switch",
    "go to",
    "abhi",
    "zara",
    "yaar",
    "bhai",
    "turn on",
    "करो",
    "कर दो",
    "चालू करो",
    "अभी",
    "ज़रा",
    "यार",
)

_PUNCTUATION = re.compile(r"[^\w\sऀ-ॿ]")


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'")
    text = text.replace("let's", "lets")
    text = _PUNCTUATION.sub(" ", text)
    return " ".join(text.split())


def _strip(text: str, words: tuple[str, ...]) -> str:
    """Takes the given words off both ends, longest first, until none is left there."""
    ordered = sorted((_normalise(w) for w in words), key=len, reverse=True)
    changed = True
    while changed and text:
        changed = False
        for word in ordered:
            if text == word:
                continue
            if text.startswith(word + " "):
                text, changed = text[len(word) + 1 :], True
            elif text.endswith(" " + word):
                text, changed = text[: -len(word) - 1], True
    return text


def switch_request(
    text: str, names: tuple[str, ...] = ("ira", "hey ira", "इरा", "हे इरा")
) -> Mode | None:
    """The mode this message asks for, or None when it asks for something else."""
    words = _normalise(text)
    if not words or len(words) > 60:
        return None
    words = _strip(words, names + _FILLER)
    for mode, phrases in PHRASES.items():
        if words in {_normalise(p) for p in phrases}:
            return mode
    return None


# Each mode's lines for the system prompt, after the language rule. Sukoon is Ira's
# own voice, so it adds nothing.
PROMPT_LINES: dict[Mode, str] = {
    Mode.MARKET: (
        "- Market mode: the person is trading and every second counts. Answer in one line, "
        "numbers first, no greeting and no filler. Write prices with Indian digit grouping "
        "and changes with their sign. Give detail only when asked. Anything that needs "
        "their yes still needs it: ask in a few words."
    ),
    Mode.KAAM: (
        "- Kaam mode: the person is working. Be brief and structured: what is running, "
        "what needs them, what is done. Prefer short lists to prose. Put anything that "
        "needs their yes as one clear yes-or-no question."
    ),
    Mode.SUKOON: "",
}


def prompt_lines(mode: Mode) -> str:
    return PROMPT_LINES[mode]


# How an alert reaches the person in each mode.
NOW = "now"  # pushed and, where a client can, spoken
BATCH = "batch"  # held for the next digest
QUIET = "quiet"  # kept in the feed, not pushed

URGENCIES = ("urgent", "normal", "info")


def delivery(mode: Mode, urgency: str) -> str:
    """Urgent alerts reach the person in every mode; the rest follow the mode."""
    if urgency == "urgent":
        return NOW
    if mode is Mode.MARKET:
        return NOW
    if mode is Mode.KAAM:
        return BATCH
    return NOW if urgency == "normal" else QUIET


@dataclass(frozen=True)
class ModeState:
    mode: Mode = DEFAULT_MODE
    source: str = "default"
    since: float = 0.0
    until: float | None = None  # a context mode's end; None: until changed

    def current(self, now: float) -> ModeState:
        """A context mode whose time is up gives way to the default."""
        if self.until is not None and now >= self.until:
            return ModeState(DEFAULT_MODE, "default", self.until, None)
        return self

    def allows_context(self) -> bool:
        """Context may only change a mode the person did not choose themselves."""
        return self.source not in PERSONAL_SOURCES


def frame(state: ModeState) -> dict[str, Any]:
    """What every device and the web app are sent when the mode changes."""
    return {
        "type": "mode",
        "mode": state.mode.value,
        "source": state.source,
        "since": state.since,
        "until": state.until,
    }


def confirmation(mode: Mode) -> str:
    """What Ira says after a switch: short, in any of its languages."""
    return f"{mode.label} mode on."


class _Settings(Protocol):
    def value(self, user_id: int, key: str) -> Any: ...

    def set(self, user_id: int, key: str, value: Any) -> None: ...


class ModeKeeper:
    """Each person's current mode, kept with their other settings."""

    KEY = "mode"
    DAILY_KEY = "mode_daily"  # "Roz khud karo": Market mode at every open, by itself

    def __init__(self, settings: _Settings, clock: Callable[[], float] = time.time) -> None:
        self.settings = settings
        self.clock = clock

    def _raw(self, user_id: int) -> dict[str, Any]:
        raw = self.settings.value(user_id, self.KEY)
        return raw if isinstance(raw, dict) else {}

    def get(self, user_id: int | None) -> ModeState:
        if user_id is None:
            return ModeState()
        raw = self._raw(user_id)
        try:
            state = ModeState(
                Mode(raw["mode"]),
                raw["source"] if raw.get("source") in SOURCES else "default",
                float(raw.get("since") or 0.0),
                float(raw["until"]) if raw.get("until") is not None else None,
            )
        except (KeyError, TypeError, ValueError):
            return ModeState()
        return state.current(self.clock())

    def before(self, user_id: int) -> Mode:
        """The mode the person was in before this one: where Market steps back to."""
        try:
            return Mode(self._raw(user_id).get("before"))
        except ValueError:
            return DEFAULT_MODE

    def set(self, user_id: int, mode: Mode, source: str, until: float | None = None) -> ModeState:
        if source not in SOURCES:
            raise ValueError(f"unknown mode source {source!r}")
        now = self.get(user_id)
        before = now.mode.value if now.mode is not mode else self._raw(user_id).get("before")
        state = ModeState(mode, source, self.clock(), until if source == "context" else None)
        self.settings.set(
            user_id,
            self.KEY,
            {
                "mode": mode.value,
                "source": source,
                "since": state.since,
                "until": state.until,
                "before": before,
            },
        )
        return state

    def suggest(self, user_id: int, mode: Mode, until: float) -> ModeState | None:
        """A context change: made only when the person has not chosen a mode themselves."""
        if not self.get(user_id).allows_context():
            return None
        return self.set(user_id, mode, "context", until)

    def daily(self, user_id: int) -> bool:
        return self.settings.value(user_id, self.DAILY_KEY) is True

    def set_daily(self, user_id: int, on: bool) -> None:
        self.settings.set(user_id, self.DAILY_KEY, on)
