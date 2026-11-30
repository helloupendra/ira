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

# What a person says to switch. Read word by word: every word must be a mode's name, a
# word that asks for a switch, or one of the small words people wrap a request in ("mein",
# "ho jao", "karte hain", "please"). Any other word ("kya", "kaisa", "ka") makes it a
# sentence about something else, and the model hears it instead, with mode_switch to call.
#
# The names people use: Market is also "trading" and "aggressive"; Kaam is "work"; Sukoon
# is "calm" and "normal". A name that means something else as well ("market", "kaam",
# "work", "kam") switches only with a word that asks for it: "Ira, market?" is a question
# about the market, "Ira, market mode" a switch. "bas" is never a mode: it means stop talking.
# fmt: off
ALIASES: dict[Mode, tuple[str, ...]] = {
    Mode.MARKET: (
        "market", "trading", "trade", "aggressive", "agressive", "aggresive", "halo",
        "मार्केट", "मार्किट", "ट्रेडिंग", "ट्रेड", "एग्रेसिव", "अग्रेसिव", "ऐग्रेसिव",
    ),
    Mode.KAAM: (
        "kaam", "kam", "work", "office", "console",
        "काम", "वर्क", "ऑफिस", "ऑफ़िस", "आफिस",
    ),
    Mode.SUKOON: (
        "sukoon", "sukun", "sukkun", "sakoon", "calm", "normal", "shant", "shaant",
        "whisper", "relax",
        "सुकून", "सुकुन", "सुक्कून", "शांत", "नॉर्मल", "नार्मल", "कॉम", "काल्म",
    ),
}
# Names that can only mean a mode, so they switch on their own ("Ira, calm").
ON_THEIR_OWN = frozenset({
    "sukoon", "sukun", "sukkun", "sakoon", "calm", "normal", "shant", "shaant", "whisper",
    "aggressive", "agressive", "aggresive", "halo",
    "सुकून", "सुकुन", "सुक्कून", "शांत", "नॉर्मल", "नार्मल", "एग्रेसिव", "अग्रेसिव", "ऐग्रेसिव",
})
# Words that ask for a switch, with the spellings speech-to-text gives them ("मोडे").
CUES = frozenset({
    "mode", "mod", "mood", "shuru", "chalu", "start", "on", "switch", "activate", "enable",
    "badlo", "lagao",
    "मोड", "मोडे", "मॉड", "मूड", "शुरू", "चालू", "ऑन", "ओन", "स्टार्ट", "स्विच", "बदलो", "लगाओ",
})
# How speech-to-text writes "Ira" (heard on 29 Nov 2026: "ऐरा", "ईरा", "Era").
NAME_SOUNDS = frozenset({
    "ira", "iraa", "eera", "era", "aira", "ayra", "irah",
    "इरा", "ईरा", "ऐरा", "आइरा", "इरह",
})
# The small words around a request.
_FILLER = frozenset("""
    hey ok okay please pls plz now abhi ab zara jara yaar bhai ji the a an in into to me
    mein main mai pe par se ho ja jao jaao chalo chalein chale chaliye karo kar kardo karde
    karna karte karein karenge kariye kijiye do de dena hai hain he hi tum tu aap
    mere mera meri liye lets let us go get back wapas waapas turn set put i want need
    chahiye mujhe aa aaja aajao wala wale waala waali phir fir ek baar again
    kro krdo kdo kr krte kre krna krein
    हे ओके प्लीज़ प्लीज अब अभी ज़रा जरा यार भाई जी में मे मैं पे पर से हो जा जाओ चलो
    चलें चलिए करो कर करदो करते करें करेंगे करिए कीजिए दो दे देना है हैं तुम तू आप
    मेरे मेरा मेरी लिए वापस मुझे चाहिए आ आजा आजाओ वाला वाले फिर एक बार इन द
""".split())  # noqa: SIM905
# fmt: on
_ALIAS_OF = {word: mode for mode, words in ALIASES.items() for word in words}

_PUNCTUATION = re.compile(r"[^\w\sऀ-ॿ]")


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'")
    text = text.replace("let's", "lets")
    text = _PUNCTUATION.sub(" ", text.replace("।", " ").replace("॥", " "))  # Hindi stops
    return " ".join(text.split())


def switch_request(
    text: str, names: tuple[str, ...] = ("ira", "hey ira", "इरा", "हे इरा")
) -> Mode | None:
    """The mode this message asks for, or None when it is about something else."""
    words = _normalise(text).split()
    if not words or len(words) > 14:
        return None
    named = {word for name in names for word in _normalise(name).split()} | NAME_SOUNDS
    found: set[Mode] = set()
    cue = alone = False
    for word in words:
        if word in named or word in _FILLER:
            continue
        if word in CUES:
            cue = True
            continue
        mode = _ALIAS_OF.get(word)
        if mode is None:
            return None  # a word that is not about switching: a sentence about something else
        found.add(mode)
        alone = alone or word in ON_THEIR_OWN
    if len(found) != 1 or not (cue or alone):
        return None
    return found.pop()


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


def mode_rule(mode: Mode) -> str:
    """The line every prompt carries: the modes, the one on now, and how to change it."""
    return (
        "Ira has three modes: Sukoon (calm, normal), Kaam (work) and Market (trading, "
        f"aggressive). {mode.label} is on now. When the person asks for another, call "
        "mode_switch; never say the mode changed without calling it."
    )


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


# How a feed item arrives (the categories contract, B4), decided here once for every client:
# the category each mode keeps live comes at once, the rest by count only; Kaam batches
# Market. A high item comes now in every mode, and a category no mode keeps is quiet.
FEED_DELIVERY: dict[Mode, dict[str, str]] = {
    Mode.SUKOON: {"Market": QUIET, "GitHub": QUIET},
    Mode.KAAM: {"Market": BATCH, "GitHub": NOW},
    Mode.MARKET: {"Market": NOW, "GitHub": QUIET},
}


def feed_delivery(mode: Mode, category: str, severity: str) -> str:
    """now, batch or quiet, for one feed item in this mode."""
    if severity == "high":
        return NOW
    kept = {name.lower(): how for name, how in FEED_DELIVERY[mode].items()}
    return kept.get(category.lower(), QUIET)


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
