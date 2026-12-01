"""Notes: longer text a person asks Ira to keep word for word, and to read back when asked.

A plan, a work list, a packing list: more than a remembered sentence or a business
profile holds. The prompt carries only each note's title and when it changed; Ira
reads the note itself with ``note_read`` when the person asks about it. Saving one
is memory, so it happens only on the person's own words (the assistant refuses it
in a turn that read text others wrote). Notes are kept apart per person.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ira.store import Store
from ira.tools.personal import PersonalTool
from ira.tools.registry import ToolError
from ira.usersettings import UserSettings, now_for

TITLE_CHARS = 80
BODY_CHARS = 8000
MAX_NOTES = 30
MAX_PROMPT_CHARS = 1200


class NoteError(ValueError):
    pass


@dataclass
class Note:
    id: str
    title: str
    body: str
    created_at: float
    updated_at: float


def clean_title(value: Any) -> str:
    title = " ".join(str(value or "").split())
    if not title:
        raise NoteError("give the note a title")
    if len(title) > TITLE_CHARS:
        raise NoteError(f"a title is {TITLE_CHARS} characters at most")
    return title


def clean_body(value: Any) -> str:
    """The text as given, line breaks kept; only trailing spaces and blank ends go."""
    lines = str(value or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body = "\n".join(line.rstrip() for line in lines).strip("\n")
    if not body.strip():
        raise NoteError("the note is empty")
    if len(body) > BODY_CHARS:
        raise NoteError(
            f"a note holds {BODY_CHARS:,} characters at most and this one has {len(body):,}: "
            "split it into two notes"
        )
    return body


def _note(row: Any) -> Note:
    return Note(
        id=row["id"],
        title=row["title"],
        body=row["body"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class Notes:
    def __init__(
        self,
        store: Store,
        user_settings: UserSettings | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.user_settings = user_settings or UserSettings(store)
        self.clock = clock

    def list(self, user_id: int) -> list[Note]:
        """The latest changed first; rowid breaks ties on a coarse clock."""
        rows = self.store.query(
            "SELECT * FROM notes WHERE user_id = ? ORDER BY updated_at DESC, rowid DESC",
            (user_id,),
        )
        return [_note(r) for r in rows]

    def get(self, user_id: int, title: str) -> Note | None:
        row = self.store.one(
            "SELECT * FROM notes WHERE user_id = ? AND title = ? COLLATE NOCASE",
            (user_id, " ".join(str(title or "").split())),
        )
        return _note(row) if row else None

    def save(self, user_id: int, title: Any, body: Any) -> tuple[Note, bool]:
        """Keep a note, or replace the one with that title. Returns it, and whether it is new."""
        title, body = clean_title(title), clean_body(body)
        now = self.clock()
        with self.store.transaction():
            old = self.get(user_id, title)
            if old is not None:
                self.store.execute(
                    "UPDATE notes SET title = ?, body = ?, updated_at = ? WHERE id = ?",
                    (title, body, now, old.id),
                )
                note_id = old.id
            else:
                count = self.store.one(
                    "SELECT COUNT(*) AS n FROM notes WHERE user_id = ?", (user_id,)
                )
                if count["n"] >= MAX_NOTES:
                    raise NoteError(f"{MAX_NOTES} notes at most: save over one you no longer need")
                note_id = "note_" + secrets.token_hex(6)
                self.store.execute(
                    "INSERT INTO notes (id, user_id, title, body, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (note_id, user_id, title, body, now, now),
                )
        note = self.get(user_id, title)
        assert note is not None and note.id == note_id
        return note, old is None

    def delete_user(self, user_id: int) -> int:
        return self.store.execute("DELETE FROM notes WHERE user_id = ?", (user_id,)).rowcount

    def export(self, user_id: int) -> list[dict[str, Any]]:
        return [vars(n) for n in self.list(user_id)]

    def days(self, user_id: int) -> Callable[[Note], str]:
        """The day a note last changed, in the person's own time zone: "2 Dec 2026"."""
        prefs = self.user_settings.get(user_id)

        def day(note: Note) -> str:
            changed = now_for(prefs, note.updated_at)
            return f"{changed.day} {changed:%b %Y}"

        return day

    def lines(self, user_id: int | None) -> list[str]:
        """The person's note titles for their prompt, the latest changed first, within budget."""
        if user_id is None:
            return []
        notes, day = self.list(user_id), self.days(user_id)
        lines: list[str] = []
        used = 0
        for note in notes:
            line = f'"{note.title}" (updated {day(note)})'
            if used + len(line) > MAX_PROMPT_CHARS:
                lines.append(f"and {len(notes) - len(lines)} older: notes_list shows them all")
                break
            lines.append(line)
            used += len(line)
        return lines

    def tools(self, user_id: int) -> list[PersonalTool]:
        """``note_save`` is memory, Tier 1 like ``remember_business``; reading is Tier 0."""

        def missing(title: str) -> ToolError:
            titles = [f'"{n.title}"' for n in self.list(user_id)]
            have = f"; the notes are: {', '.join(titles)}" if titles else "; there are no notes"
            return ToolError(f'no note called "{title}"{have}')

        async def save(arguments: dict[str, Any]) -> Any:
            try:
                note, new = self.save(user_id, arguments.get("title"), arguments.get("body"))
            except NoteError as exc:
                raise ToolError(str(exc)) from None
            done = "Saved" if new else "Replaced"
            return {"summary": f'{done} the note "{note.title}" ({len(note.body):,} characters).'}

        async def read(arguments: dict[str, Any]) -> Any:
            title = " ".join(str(arguments.get("title") or "").split())
            note = self.get(user_id, title)
            if note is None:
                raise missing(title)
            return {"title": note.title, "updated": self.days(user_id)(note), "body": note.body}

        async def listed(arguments: dict[str, Any]) -> Any:
            day = self.days(user_id)
            return [
                {"title": n.title, "updated": day(n), "characters": len(n.body)}
                for n in self.list(user_id)
            ]

        title = {"type": "string", "description": "The note's title, as listed."}
        return [
            PersonalTool(
                name="note_save",
                description="Keep a note the person asks you to keep word for word (a work "
                "list, a plan, a list of steps), or replace the note with that title. Give the "
                "whole text as they gave it, with its line breaks; to change a note, read it "
                f"first and give the whole new text. Up to {BODY_CHARS:,} characters.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": f"A short title, up to {TITLE_CHARS} characters.",
                        },
                        "body": {"type": "string", "description": "The note's full text."},
                    },
                    "required": ["title", "body"],
                },
                tier=1,
                source="ira",
                label="notes",
                run=save,
                skill="memory",
            ),
            PersonalTool(
                name="note_read",
                description="Read one of the person's notes in full, by its title.",
                parameters={
                    "type": "object",
                    "properties": {"title": title},
                    "required": ["title"],
                },
                tier=0,
                source="ira",
                label="notes",
                run=read,
                skill="notes",
            ),
            PersonalTool(
                name="notes_list",
                description="List the person's notes: each title, when it changed, and its size.",
                parameters={"type": "object", "properties": {}},
                tier=0,
                source="ira",
                label="notes",
                run=listed,
                skill="notes",
            ),
        ]
