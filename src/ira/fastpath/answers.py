"""Answers made from one read-only tool's result, in the person's language, without a model.

An answer says what the tool returned and nothing more: a price with the time the feed gives
for it, a note word for word, a tool's own words. When a result cannot be put that way (no
price, no time for it, a note too long to be heard, a script the person does not read), the
answer is left to the model (``Render.text`` is None). ``Render.failed`` says the result shows
the route itself was wrong, and a learned route is then demoted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from ira.language import detect
from ira.market import parse_time
from ira.usersettings import ENGLISH_OR_HINGLISH, Prefs, now_for

# Older than this, a quote that does not say whether it is live is the last price, not the price.
FRESH_SECONDS = 120
# A note longer than this is not read out on a call: the model says what is in it.
SPOKEN_CHARS = 600
# Ira's own tools with an answer here. An instance's own read tools are read back in their
# own words (``worded``).
TEMPLATED = frozenset({"market_quote", "note_read", "notes_list"})
_DEVANAGARI = re.compile("[\u0900-\u097f]")

PRICE = {
    "en": "{name} is at {price}{change}, as of {time}.",
    "hinglish": "{name} abhi {price} par hai{change}, {time} tak.",
    "hi": "{name} अभी {price} पर है{change}, {time} तक।",
}
LAST_PRICE = {
    "en": "No live price for {name} now. The last one was {price}{change}, at {time}.",
    "hinglish": "{name} ka abhi live price nahi hai. Last price {price} tha{change}, {time} par.",
    "hi": "{name} का अभी लाइव भाव नहीं है। आख़िरी भाव {price} था{change}, {time} पर।",
}
NOTE = {
    "en": 'Your note "{title}", updated {updated}:\n\n{body}',
    "hinglish": 'Aapka note "{title}" ({updated} ko update hua):\n\n{body}',
    "hi": 'आपका नोट "{title}" ({updated} को बदला गया):\n\n{body}',
}
NOTES = {
    "en": "Your notes: {titles}.",
    "hinglish": "Aapke notes: {titles}.",
    "hi": "आपके नोट: {titles}।",
}
NO_NOTES = {
    "en": "You have no notes yet.",
    "hinglish": "Abhi aapka koi note nahi hai.",
    "hi": "अभी आपका कोई नोट नहीं है।",
}


@dataclass(frozen=True)
class Render:
    text: str | None = None  # the answer; None: the model answers instead
    failed: str | None = None  # the result shows the route was wrong


def answer_language(asked: str, reply_language: str) -> str:
    """en, hinglish or hi, as the person's reply setting says for what they just asked."""
    if reply_language in ("en", "hinglish", "hi"):
        return reply_language
    said = detect(asked)
    if reply_language == ENGLISH_OR_HINGLISH and said == "hi":
        return "hinglish"
    return said


def render(
    tool: str,
    content: str,
    *,
    language: str,
    prefs: Prefs,
    now: float,
    spoken: bool = False,
    worded: bool = False,
) -> Render:
    """The answer for one tool's result. ``worded``: a tool that answers in words of its own (a
    trading desk's assistant), read back as it said them."""
    try:
        value: Any = json.loads(content)
    except ValueError:
        value = content
    if tool == "market_quote":
        made = _price(value, language, prefs, now)
    elif tool == "note_read":
        made = _note(value, language, spoken)
    elif tool == "notes_list":
        made = _notes(value, language)
    elif worded:
        made = _worded(tool, content, spoken)
    else:
        return Render()
    if made.text is not None and language != "hi" and _DEVANAGARI.search(made.text):
        return Render()  # their own words in Devanagari, for someone who does not get it
    return made


def _when(at: float, language: str, prefs: Prefs, now: float) -> str:
    """The data's own time, in the person's time zone: "14:05 IST", or with its day when it is
    not today's ("15:29 IST on Fri 27 Nov")."""
    moment, today = now_for(prefs, at), now_for(prefs, now)
    clock = f"{moment:%H:%M} {moment.tzname() or ''}".strip()
    if moment.date() == today.date():
        return clock
    day = f"{moment:%a} {moment.day} {moment:%b}"
    return f"{clock} on {day}" if language == "en" else f"{day}, {clock}"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _price(quote: Any, language: str, prefs: Prefs, now: float) -> Render:
    if not isinstance(quote, dict):
        return Render(failed="the market feed sent no quote")
    price = _number(quote.get("price"))
    moment = parse_time(quote.get("updated"))
    if price is None or moment is None:
        return Render()  # no price, or no time for it: never a number without its time
    at = moment.timestamp()
    percent = _number(quote.get("change_percent"))
    live = quote.get("live")
    fresh = live is True or (live is None and 0 <= now - at <= FRESH_SECONDS)
    words = PRICE if fresh else LAST_PRICE
    return Render(
        words[language].format(
            name=str(quote.get("name") or quote.get("symbol") or "").strip() or "It",
            price=f"{price:,.2f}",
            change="" if percent is None else f", {percent:+.2f}%",
            time=_when(at, language, prefs, now),
        )
    )


def _note(note: Any, language: str, spoken: bool) -> Render:
    if not isinstance(note, dict) or not isinstance(note.get("body"), str):
        return Render(failed="the note did not come back")
    body = note["body"].strip()
    if spoken and len(body) > SPOKEN_CHARS:
        return Render()  # too long to hear: the model says what is in it
    return Render(
        NOTE[language].format(
            title=note.get("title") or "", updated=note.get("updated") or "", body=body
        )
    )


def _notes(notes: Any, language: str) -> Render:
    if not isinstance(notes, list):
        return Render(failed="the notes did not come back")
    if not notes:
        return Render(NO_NOTES[language])
    titles = ", ".join(
        f'"{n.get("title")}" ({n.get("updated")})' for n in notes if isinstance(n, dict)
    )
    return Render(NOTES[language].format(titles=titles))


def worded_text(content: str, spoken: bool = False) -> str:
    """What a tool that answers in words said: {"answer": ..., "short": ...} (the short one for a
    call), {"text": ...}, or the words themselves. Empty when its result is data, not words."""
    try:
        value: Any = json.loads(content)
    except ValueError:
        value = content
    if isinstance(value, dict):
        order = ("short", "spoken", "answer", "text") if spoken else ("answer", "text", "short")
        text = next((value[k] for k in order if isinstance(value.get(k), str) and value[k]), "")
    else:
        text = value if isinstance(value, str) else ""
    return text.strip()


def _worded(tool: str, content: str, spoken: bool) -> Render:
    text = worded_text(content, spoken)
    if not text:
        return Render(failed=f"{tool} answered nothing")
    label = tool.replace("_", " ")
    return Render(f"{label[:1].upper()}{label[1:]}: {text}")
