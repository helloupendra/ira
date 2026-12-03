"""The fast path: a question Ira knows is answered by one read-only tool before any model.

A route maps a question's tokens (``words.read``) to one tool call, with slots for what changes
from one asking to the next: a symbol, a note's title, the question itself. Built-in routes
need nothing learned. The others are learned from the person's own conversations, only while
they let Ira learn from what they say (learning on, and its ``conversation`` source), and are
used only once confirmed:

* **recorded** (a candidate) when a model turn ends with an answer made from exactly one
  successful read-only call whose arguments the question explains;
* **promoted** (live) once two differently worded questions came to the same tokens and the
  model made the same call for both: two separate decisions that agree, which one alone is
  not. A thumbs up on such an answer promotes it at once;
* **demoted** when it later fails or gives an empty result, gets a thumbs down, or the model
  answers its question another way. It is then learned afresh, from two new wordings; after a
  thumbs down, only from a thumbs up.

Nothing is cached: a route says which tool to call, never what the tool returned.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ira.fastpath.answers import TEMPLATED
from ira.fastpath.words import SYMBOL, TITLE, Question, read, similarity, symbol_words
from ira.fastpath.words import title_tokens as _title_tokens
from ira.language import detect
from ira.market import ALIASES, squash
from ira.notes import Notes
from ira.security import new_id
from ira.store import Store
from ira.usersettings import UserSettings

log = logging.getLogger("ira.fastpath")

# A route answers a question this alike to one of its patterns (tokens shared over all held):
# a pattern of two tokens must match exactly; one of three or more may carry one word more.
THRESHOLD = 0.75
# Two routes making different calls this close to the best: unsure, so the model answers.
MARGIN = 0.1
# Differently worded questions that must agree before a learned route is used.
CONFIRMATIONS = 2
MAX_WORDINGS = 8
MAX_ROUTES = 100
# A tool's text argument this alike to the question is the question itself (the slot "said").
SAID = 0.5
# Which answer came from which route is kept this long, for a thumb given later.
ANSWERS_DAYS = 30
SEED = "seed:"
SEEDS_OFF = "fast_path_seeds_off"
SWITCH = "fast_path"
# The notes a built-in route reads: the one whose title is about this, if exactly one is.
NOTE_TOPICS = {"work": frozenset({"work", "pending"}), "schedule": frozenset({"schedule"})}


@dataclass(frozen=True)
class Offered:
    """A tool the fast path may call for this person: one that only reads, and whose result is
    Ira's own or the instance's, never a device's or the web's."""

    name: str
    parameters: frozenset[str]
    worded: bool = False  # an instance's own read tool: its answer is read back in its words

    @property
    def readable(self) -> bool:
        return self.worded or self.name in TEMPLATED


@dataclass(frozen=True)
class Seed:
    """A built-in route: it works from the first day and learns nothing."""

    id: str
    title: str
    example: str
    tool: str
    arguments: dict[str, Any]
    patterns: tuple[str, ...]
    worded: bool = False  # its tool is an instance's own read tool


SEEDS = (
    Seed(
        "price",
        "The price of NIFTY, BANK NIFTY, SENSEX, or another symbol the market feed has",
        "nifty kitna hai?",
        "market_quote",
        {"symbol": {"slot": "symbol"}},
        (f"{SYMBOL} price", f"{SYMBOL} amount", f"{SYMBOL} amount price", f"{SYMBOL} status"),
    ),
    Seed(
        "work",
        "Your pending work, from your work-list note",
        "kya kaam baaki hai?",
        "note_read",
        {"title": {"slot": "note", "about": "work"}},
        ("work pending", "pending", "amount work pending", "work list", "work notes", "work"),
    ),
    Seed(
        "schedule",
        "Your schedule, from your schedule note",
        "my schedule",
        "note_read",
        {"title": {"slot": "note", "about": "schedule"}},
        ("schedule", "schedule list", "schedule notes"),
    ),
    Seed(
        "desk",
        "Whether the trading desk is all right, from its own tool",
        "desk theek hai?",
        "trading_desk",
        {"question": {"slot": "said"}},
        (
            "desk ok",
            "morning ok",
            "desk morning ok",
            "desk status",
            "desk ok status",
            "desk morning status",
        ),
        worded=True,
    ),
)


@dataclass(frozen=True)
class Route:
    id: str  # "seed:price", or a learned route's own
    tool: str
    arguments: dict[str, Any]  # each value a literal or {"slot": ...}
    patterns: tuple[frozenset[str], ...]

    @property
    def slots(self) -> set[str]:
        return {v["slot"] for v in self.arguments.values() if isinstance(v, dict) and "slot" in v}

    @property
    def call(self) -> tuple[str, str]:
        return self.tool, json.dumps(self.arguments, sort_keys=True, ensure_ascii=False)


@dataclass(frozen=True)
class Plan:
    """The one call that answers a question, its arguments filled in."""

    route: str
    tool: str
    arguments: dict[str, Any]
    worded: bool
    score: float

    @property
    def seed(self) -> bool:
        return self.route.startswith(SEED)


def _tokens(pattern: str) -> frozenset[str]:
    return frozenset(pattern.split())


def _symbol(value: Any) -> str:
    name = squash(value)
    return ALIASES.get(name, name)


class FastPath:
    def __init__(
        self,
        store: Store,
        user_settings: UserSettings,
        *,
        allowed: Callable[[int, str], bool],
        notes: Notes | None = None,
        symbols: Callable[[], Iterable[str]] = list,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.user_settings = user_settings
        # The person's consent, as learning keeps it: allowed(user_id, "conversation").
        self.allowed = allowed
        self.notes = notes
        self.symbols = symbols  # what the market feed has prices for, by key
        self.clock = clock

    # Switches.

    def on_for(self, user_id: int) -> bool:
        return self.user_settings.get(user_id).fast_path

    def seeds_off(self, user_id: int) -> set[str]:
        value = self.user_settings.value(user_id, SEEDS_OFF)
        return {s for s in value if isinstance(s, str)} if isinstance(value, list) else set()

    def set_seed(self, user_id: int, seed_id: str, on: bool) -> None:
        if seed_id not in {s.id for s in SEEDS}:
            raise KeyError(seed_id)
        off = self.seeds_off(user_id)
        off = off - {seed_id} if on else off | {seed_id}
        self.user_settings.set(user_id, SEEDS_OFF, sorted(off) or None)

    def learns(self, user_id: int) -> bool:
        """Learned routes are made and used only while the person lets Ira learn from what they
        say: the same switches as everything else learned from a conversation."""
        return self.allowed(user_id, "conversation")

    # Answering.

    def plan(self, user_id: int, text: str, offered: Mapping[str, Offered]) -> Plan | None:
        """The call that answers this question, or None when none is sure to."""
        question = self._read(text)
        if question is None or question.acts or not question.tokens:
            return None
        return self._choose(user_id, question, offered, self._routes(user_id, offered))

    def _read(self, text: str) -> Question | None:
        try:
            keys = list(self.symbols())
        except Exception:  # what the feed has is a help, never a reason to fail
            keys = []
        return read(text, symbol_words(keys))

    def _routes(
        self, user_id: int, offered: Mapping[str, Offered], *, learned: bool = True
    ) -> list[Route]:
        """The routes that may answer now: the built-in ones switched on whose tool is offered,
        and the live learned ones, while learning from what they say is on. Without
        ``learned``, every built-in one, on or off."""
        off = self.seeds_off(user_id) if learned else set()
        routes = [
            Route(SEED + s.id, s.tool, s.arguments, tuple(_tokens(p) for p in s.patterns))
            for s in SEEDS
            if s.id not in off and s.tool in offered and offered[s.tool].worded == s.worded
        ]
        if learned and self.learns(user_id):
            for row in self.store.query(
                "SELECT id, tool, pattern, arguments FROM fast_routes "
                "WHERE user_id = ? AND status = 'live'",
                (user_id,),
            ):
                tool = offered.get(row["tool"])
                if tool is not None and tool.readable:
                    arguments, pattern = json.loads(row["arguments"]), _tokens(row["pattern"])
                    routes.append(Route(row["id"], tool.name, arguments, (pattern,)))
        return routes

    def _choose(
        self,
        user_id: int,
        question: Question,
        offered: Mapping[str, Offered],
        routes: list[Route],
    ) -> Plan | None:
        titled: tuple[frozenset[str], str] | None = None
        if any("title" in route.slots for route in routes):
            titled = self._titled(user_id, question)
        scored: list[tuple[float, Route]] = []
        for route in routes:
            score = self._score(route, question, titled)
            if score >= THRESHOLD:
                scored.append((score, route))
        if not scored:
            return None
        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best = scored[0]
        if any(s >= best_score - MARGIN and r.call != best.call for s, r in scored[1:]):
            log.info("fast path: unsure between routes for this question; the model answers")
            return None
        arguments = self._fill(user_id, best, question, titled)
        tool = offered[best.tool]
        if arguments is None or not set(arguments) <= tool.parameters:
            return None
        return Plan(best.id, best.tool, arguments, tool.worded, best_score)

    @staticmethod
    def _score(
        route: Route, question: Question, titled: tuple[frozenset[str], str] | None
    ) -> float:
        tokens = question.tokens
        if "title" in route.slots:
            if titled is None:
                return 0.0
            tokens = titled[0]
        if "symbol" in route.slots and len(question.symbols) != 1:
            return 0.0  # none named, or two: which one is not for the fast path to guess
        return max((similarity(tokens, pattern) for pattern in route.patterns), default=0.0)

    def _fill(
        self,
        user_id: int,
        route: Route,
        question: Question,
        titled: tuple[frozenset[str], str] | None,
    ) -> dict[str, Any] | None:
        arguments: dict[str, Any] = {}
        for name, value in route.arguments.items():
            kind = value.get("slot") if isinstance(value, dict) else None
            if kind is None:
                arguments[name] = value
            elif kind == "symbol":
                arguments[name] = question.symbols[0]
            elif kind == "said":
                arguments[name] = question.text
            elif kind == "title" and titled is not None:
                arguments[name] = titled[1]
            elif kind == "note":
                title = self._note_about(user_id, value.get("about"))
                if title is None:
                    return None
                arguments[name] = title
            else:
                return None
        return arguments

    def _titles(self, user_id: int) -> list[str]:
        return [note.title for note in self.notes.list(user_id)] if self.notes else []

    def _titled(self, user_id: int, question: Question) -> tuple[frozenset[str], str] | None:
        """The question with the note it names as <title> ("office wala note padho"): the note
        whose title's words are all in it, the longest if several; None if two tie."""
        best: tuple[frozenset[str], str] | None = None
        tie = False
        for title in self._titles(user_id):
            tokens = _title_tokens(title)
            if not tokens or not tokens <= question.tokens:
                continue
            if best is None or len(tokens) > len(best[0]):
                best, tie = (tokens, title), False
            elif len(tokens) == len(best[0]):
                tie = True
        if best is None or tie:
            return None
        return frozenset((question.tokens - best[0]) | {TITLE}), best[1]

    def _note_about(self, user_id: int, topic: Any) -> str | None:
        wanted = NOTE_TOPICS.get(str(topic), frozenset())
        found = [title for title in self._titles(user_id) if _title_tokens(title) & wanted]
        return found[0] if len(found) == 1 else None

    def answered(self, user_id: int, plan: Plan, message_id: int) -> None:
        """An answer went out from this route: counted, and kept for a thumb on it."""
        now = self.clock()
        if not plan.seed:
            self.store.execute(
                "UPDATE fast_routes SET hits = hits + 1, used_at = ? WHERE id = ? AND user_id = ?",
                (now, plan.route, user_id),
            )
        self._link(user_id, message_id, plan.route)

    def failed(self, user_id: int, plan: Plan, why: str) -> None:
        """The route's call failed or gave an empty result: a learned one is demoted. ``why``
        is the reason, or the failed tool's result ({"error": ...})."""
        try:
            error = json.loads(why)
        except ValueError:
            error = None
        if isinstance(error, dict) and isinstance(error.get("error"), str):
            why = error["error"]
        log.info("fast path: %s failed (%s); the model answers", plan.route, why[:120])
        if not plan.seed:
            self._demote(user_id, plan.route, why, failure=True)

    # Learning.

    def learn(
        self,
        user_id: int,
        asked: str,
        tool: Offered,
        arguments: dict[str, Any],
        message_id: int | None = None,
    ) -> str | None:
        """A model turn answered ``asked`` from this one read-only call: record the route, or
        count one more wording for it. Returns its id, or None when nothing was learned."""
        if not self.on_for(user_id) or not self.learns(user_id) or not tool.readable:
            return None
        question = self._read(asked)
        if question is None or question.acts or not question.tokens:
            return None
        made = self._template(user_id, question, tool, arguments)
        if made is None:
            return None
        template, tokens, wording = made
        if not tokens - {SYMBOL, TITLE}:
            return None  # a symbol or a title alone says too little to be sure what is asked
        if self._seeded(user_id, question, tool, arguments, template):
            return None  # a built-in route already answers it so
        pattern = " ".join(sorted(tokens))
        call = json.dumps(template, sort_keys=True, ensure_ascii=False)
        now = self.clock()
        language = detect(asked)
        example = question.text[:120]
        with self.store.transaction():
            # The model made another call for the same question: a route that answers it is not
            # sure any more.
            self.store.execute(
                "UPDATE fast_routes SET status = 'demoted', wordings = '[]', why = ?, "
                "updated_at = ? WHERE user_id = ? AND pattern = ? AND status = 'live' "
                "AND NOT (tool = ? AND arguments = ?)",
                ("the model answered it another way", now, user_id, pattern, tool.name, call),
            )
            row = self.store.one(
                "SELECT * FROM fast_routes WHERE user_id = ? AND pattern = ? AND tool = ? "
                "AND arguments = ?",
                (user_id, pattern, tool.name, call),
            )
            if row is None:
                if not self._make_room(user_id):
                    return None
                route_id = new_id("fp_")
                self.store.execute(
                    "INSERT INTO fast_routes (id, user_id, pattern, tool, arguments, language, "
                    "status, wordings, example, seen, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'candidate', ?, ?, 1, ?, ?)",
                    (
                        route_id, user_id, pattern, tool.name, call, language,
                        json.dumps([wording], ensure_ascii=False), example, now, now,
                    ),
                )  # fmt: skip
            else:
                route_id = row["id"]
                wordings = [w for w in json.loads(row["wordings"]) if isinstance(w, str)]
                if wording not in wordings:
                    wordings = [*wordings, wording][-MAX_WORDINGS:]
                status, why = row["status"], row["why"]
                if status != "live" and len(wordings) >= CONFIRMATIONS and not row["said_no"]:
                    status, why = "live", None
                    log.info("fast path: %s is live, from %d wordings", route_id, len(wordings))
                self.store.execute(
                    "UPDATE fast_routes SET status = ?, wordings = ?, why = ?, language = ?, "
                    "example = ?, seen = seen + 1, updated_at = ? WHERE id = ?",
                    (
                        status, json.dumps(wordings, ensure_ascii=False), why, language,
                        example, now, route_id,
                    ),
                )  # fmt: skip
            if message_id is not None:
                self._link(user_id, message_id, route_id)
        return route_id

    def _template(
        self, user_id: int, question: Question, tool: Offered, arguments: dict[str, Any]
    ) -> tuple[dict[str, Any], frozenset[str], str] | None:
        """The call as a template, with the question's tokens and wording to match it by; None
        when the arguments do not follow from the question."""
        template: dict[str, Any] = {}
        tokens, wording = question.tokens, question.wording
        for name, value in sorted(arguments.items()):
            if isinstance(value, (list, dict)):
                return None  # a route's arguments are words and numbers
            if not isinstance(value, str):
                template[name] = value
            elif tool.name == "market_quote":
                symbol = _symbol(value)
                if question.symbols == (symbol,):
                    template[name] = {"slot": "symbol"}
                elif question.symbols:
                    return None  # it named another symbol: this call does not follow from it
                else:
                    template[name] = symbol  # "market kaisa hai": the symbol they always mean
            elif tool.name == "note_read":
                titled = self._titled(user_id, question)
                if titled is not None and _same(titled[1], value):
                    template[name] = {"slot": "title"}
                    tokens, wording = titled[0], _with_title(wording, titled[1])
                elif any(_same(title, value) for title in self._titles(user_id)):
                    template[name] = value
                else:
                    return None  # not one of their notes
            elif tool.worded and question.symbols == (_symbol(value),):
                template[name] = {"slot": "symbol"}
            elif tool.worded and _similar(value, question):
                template[name] = {"slot": "said"}  # the question, in their own words
            else:
                template[name] = value
        return template, tokens, wording

    def _seeded(
        self,
        user_id: int,
        question: Question,
        tool: Offered,
        arguments: dict[str, Any],
        template: dict[str, Any],
    ) -> bool:
        """A built-in route answers this question with this very call: nothing to learn,
        whether it is on (it answers already) or off (the person switched it off)."""
        offered = {tool.name: tool}
        routes = self._routes(user_id, offered, learned=False)
        plan = self._choose(user_id, question, offered, routes) if routes else None
        if plan is None or plan.tool != tool.name:
            return False
        seed = next(s for s in SEEDS if SEED + s.id == plan.route)
        if seed.arguments == template:
            return True
        given = {k: _symbol(v) if tool.name == "market_quote" else v for k, v in arguments.items()}
        return plan.arguments.keys() == given.keys() and all(
            _same(plan.arguments[k], given[k]) for k in given
        )

    def _make_room(self, user_id: int) -> bool:
        """At most MAX_ROUTES a person: the stalest one not in use goes for a new one."""
        count = self.store.one(
            "SELECT COUNT(*) AS n FROM fast_routes WHERE user_id = ?", (user_id,)
        )["n"]
        if count < MAX_ROUTES:
            return True
        stale = self.store.one(
            "SELECT id FROM fast_routes WHERE user_id = ? AND status != 'live' "
            "ORDER BY updated_at LIMIT 1",
            (user_id,),
        )
        if stale is None:
            return False
        self._delete(user_id, stale["id"])
        return True

    def _link(self, user_id: int, message_id: int, route_id: str) -> None:
        now = self.clock()
        self.store.execute(
            "DELETE FROM fast_answers WHERE user_id = ? AND at < ?",
            (user_id, now - ANSWERS_DAYS * 86400),
        )
        self.store.execute(
            "INSERT OR REPLACE INTO fast_answers (message_id, user_id, route, at) "
            "VALUES (?, ?, ?, ?)",
            (message_id, user_id, route_id, now),
        )

    def _demote(
        self, user_id: int, route_id: str, why: str, *, failure: bool = False, said_no: bool = False
    ) -> bool:
        """Off, and learned afresh: from two new wordings, or, after the person said no, only
        from their thumbs up."""
        cursor = self.store.execute(
            "UPDATE fast_routes SET status = 'demoted', wordings = '[]', why = ?, updated_at = ?, "
            "failures = failures + ?, said_no = MAX(said_no, ?) WHERE id = ? AND user_id = ?",
            (why[:200], self.clock(), int(failure), int(said_no), route_id, user_id),
        )
        if cursor.rowcount:
            log.info("fast path: %s demoted (%s)", route_id, why[:120])
        return cursor.rowcount == 1

    # Thumbs.

    def feedback(self, user_id: int, message_id: int, rating: str) -> str | None:
        """A thumb on an answer a route gave, or one it was learned from. Down always counts:
        a built-in route is switched off for the person, a learned one demoted. Up promotes a
        learned one, only while they let Ira learn from what they say and from their thumbs.
        Returns what changed, or None."""
        row = self.store.one(
            "SELECT route FROM fast_answers WHERE message_id = ? AND user_id = ?",
            (message_id, user_id),
        )
        if row is None:
            return None
        route = row["route"]
        if route.startswith(SEED):
            if rating == "down" and route[len(SEED) :] not in self.seeds_off(user_id):
                self.set_seed(user_id, route[len(SEED) :], False)
                return "switched off"
            return None
        if rating == "down":
            demoted = self._demote(user_id, route, "you said an answer was not good", said_no=True)
            return "demoted" if demoted else None
        if not (self.learns(user_id) and self.allowed(user_id, "feedback")):
            return None
        cursor = self.store.execute(
            "UPDATE fast_routes SET status = 'live', why = NULL, said_no = 0, updated_at = ? "
            "WHERE id = ? AND user_id = ? AND status != 'live'",
            (self.clock(), route, user_id),
        )
        return "promoted" if cursor.rowcount else None

    # What the person sees, and their data.

    def seeds(self, user_id: int, offered: Mapping[str, Offered]) -> list[dict[str, Any]]:
        off = self.seeds_off(user_id)
        return [
            {
                "id": seed.id,
                "title": seed.title,
                "example": seed.example,
                "tool": seed.tool,
                "on": seed.id not in off,
                "available": seed.tool in offered and offered[seed.tool].worded == seed.worded,
            }
            for seed in SEEDS
        ]

    def routes(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT * FROM fast_routes WHERE user_id = ? ORDER BY status = 'live' DESC, "
            "updated_at DESC",
            (user_id,),
        )
        return [
            {
                "id": r["id"],
                "pattern": r["pattern"],
                "tool": r["tool"],
                "arguments": json.loads(r["arguments"]),
                "language": r["language"],
                "status": r["status"],
                "example": r["example"],
                "wordings": len(json.loads(r["wordings"])),
                "seen": r["seen"],
                "hits": r["hits"],
                "failures": r["failures"],
                "why": r["why"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "used_at": r["used_at"],
            }
            for r in rows
        ]

    def remove(self, user_id: int, route_id: str) -> bool:
        """Forget a learned route. With learning on, it may be learned again, from two new
        wordings; switching the fast path off stops that too."""
        with self.store.transaction():
            return self._delete(user_id, route_id)

    def _delete(self, user_id: int, route_id: str) -> bool:
        """Within a transaction: the route and what links answers to it."""
        self.store.execute(
            "DELETE FROM fast_answers WHERE user_id = ? AND route = ?", (user_id, route_id)
        )
        cursor = self.store.execute(
            "DELETE FROM fast_routes WHERE id = ? AND user_id = ?", (route_id, user_id)
        )
        return cursor.rowcount == 1

    def export(self, user_id: int) -> list[dict[str, Any]]:
        return self.routes(user_id)

    def delete_user(self, user_id: int) -> int:
        self.store.execute("DELETE FROM fast_answers WHERE user_id = ?", (user_id,))
        return self.store.execute("DELETE FROM fast_routes WHERE user_id = ?", (user_id,)).rowcount


def _same(a: Any, b: Any) -> bool:
    """One value, written either way: a note's title in another case is the same note."""
    if isinstance(a, str) and isinstance(b, str):
        return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()
    return a == b


def _similar(value: str, question: Question) -> bool:
    said = read(value)
    return said is not None and similarity(said.tokens, question.tokens) >= SAID


def _with_title(wording: str, title: str) -> str:
    """The wording with the note's title as <title>: "<title> wala note padho"."""
    named = _title_tokens(title)
    words: list[str] = []
    for word in wording.split():
        one = read(word)
        shown = TITLE if one is not None and one.tokens & named else word
        if not (shown == TITLE and words and words[-1] == TITLE):
            words.append(shown)
    return " ".join(words)
