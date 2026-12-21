"""Conversations of one user in one tenant, with each question, its answer and the passages it cites. A deleted
conversation stays in a trash, from which it can be restored, until it is deleted for good."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from psycopg.types.json import Jsonb

if TYPE_CHECKING:
    from psycopg import Connection

    from core.models import Answer


@dataclass(frozen=True)
class Conversation:
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime  # its last question, or when it was restored
    pinned: bool = False
    deleted_at: datetime | None = None  # in the trash since


@dataclass(frozen=True)
class Turn:
    id: UUID
    seq: int
    question: str
    answer: str
    outcome: str | None  # what the critic decided; None without it
    latency_ms: int
    created_at: datetime
    citations: list[dict]


TITLE_CHARS = 80
COLUMNS = "id, title, created_at, updated_at, pinned_at IS NOT NULL AS pinned, deleted_at"
LIVE = "deleted_at IS NULL"


class ChatStore:
    def __init__(self, conn: Connection, tenant_id: str, user_id: UUID):
        self.conn = conn
        self.tenant_id = tenant_id
        self.user_id = user_id

    def create(self, title: str) -> Conversation:
        row = self.conn.execute("INSERT INTO conversations (id, tenant_id, user_id, title) VALUES (%s, %s, %s, %s)"
                                f" RETURNING {COLUMNS}",
                                (uuid.uuid4(), self.tenant_id, self.user_id, _title(title))).fetchone()
        return Conversation(**row)

    def owns(self, conversation_id: UUID) -> bool:
        """The conversation is this user's and not in the trash."""
        return self.get(conversation_id) is not None

    def get(self, conversation_id: UUID) -> Conversation | None:
        row = self.conn.execute(f"SELECT {COLUMNS} FROM conversations WHERE id = %s AND {self._mine} AND {LIVE}",
                                (conversation_id, self.tenant_id, self.user_id)).fetchone()
        return Conversation(**row) if row else None

    def page(self, offset: int, limit: int) -> tuple[list[Conversation], int]:
        """Pinned conversations first, then the most recently used; and how many there are in all."""
        rows = self.conn.execute(f"SELECT {COLUMNS} FROM conversations WHERE {self._mine} AND {LIVE}"
                                 " ORDER BY pinned_at IS NULL, pinned_at DESC, updated_at DESC OFFSET %s LIMIT %s",
                                 (self.tenant_id, self.user_id, offset, limit)).fetchall()
        total = self.conn.execute(f"SELECT count(*) AS n FROM conversations WHERE {self._mine} AND {LIVE}",
                                  (self.tenant_id, self.user_id)).fetchone()["n"]
        return [Conversation(**r) for r in rows], total

    def rename(self, conversation_id: UUID, title: str) -> bool:
        return self._update(conversation_id, "title = %s", _title(title))

    def pin(self, conversation_id: UUID, pinned: bool) -> bool:
        return self._update(conversation_id, "pinned_at = CASE WHEN %s THEN coalesce(pinned_at, now()) END", pinned)

    def trash(self, conversation_id: UUID) -> bool:
        return self._update(conversation_id, "deleted_at = now()")

    def trashed(self) -> list[Conversation]:
        rows = self.conn.execute(f"SELECT {COLUMNS} FROM conversations WHERE {self._mine} AND deleted_at IS NOT NULL"
                                 " ORDER BY deleted_at DESC", (self.tenant_id, self.user_id)).fetchall()
        return [Conversation(**r) for r in rows]

    def restore(self, conversation_id: UUID) -> bool:
        """Back to the list, as just used: it would otherwise go straight back to the trash once untouched too long."""
        return self.conn.execute(f"UPDATE conversations SET deleted_at = NULL, updated_at = now() WHERE id = %s AND"
                                 f" {self._mine} AND deleted_at IS NOT NULL",
                                 (conversation_id, self.tenant_id, self.user_id)).rowcount > 0

    def purge(self, conversation_id: UUID | None = None) -> int:
        """Deletes for good one conversation of the trash, or, without one, the whole trash. Returns how many."""
        one, params = ("", ()) if conversation_id is None else (" AND id = %s", (conversation_id,))
        return self.conn.execute(f"DELETE FROM conversations WHERE {self._mine} AND deleted_at IS NOT NULL{one}",
                                 (self.tenant_id, self.user_id, *params)).rowcount

    @property
    def _mine(self) -> str:
        return "tenant_id = %s AND user_id = %s"

    def _update(self, conversation_id: UUID, assignment: str, *values) -> bool:
        return self.conn.execute(f"UPDATE conversations SET {assignment} WHERE id = %s AND {self._mine} AND {LIVE}",
                                 (*values, conversation_id, self.tenant_id, self.user_id)).rowcount > 0

    def add_turn(self, conversation_id: UUID, question: str, answer: Answer, latency_ms: int) -> UUID:
        turn_id = uuid.uuid4()
        self.conn.execute("SELECT id FROM conversations WHERE id = %s FOR UPDATE", (conversation_id,))
        seq = self.conn.execute("SELECT coalesce(max(seq), 0) + 1 AS n FROM turns WHERE conversation_id = %s",
                                (conversation_id,)).fetchone()["n"]
        self.conn.execute("INSERT INTO turns (id, conversation_id, seq, question, answer, trace, timings, latency_ms)"
                          " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                          (turn_id, conversation_id, seq, question, answer.text, Jsonb(answer.trace),
                           Jsonb(answer.timings), latency_ms))
        for c in answer.citations:
            self.conn.execute("INSERT INTO citations (turn_id, label, chunk_id, document_id, document_title, version_id,"
                              " source, section, page, text) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                              " ON CONFLICT DO NOTHING",
                              (turn_id, c.label, c.chunk.chunk_id, c.chunk.document_id, c.chunk.title or c.chunk.source,
                               c.chunk.version_id, c.chunk.source, c.chunk.section, c.chunk.page, c.chunk.text))
        self.conn.execute("UPDATE conversations SET updated_at = now() WHERE id = %s", (conversation_id,))
        return turn_id

    def turns(self, conversation_id: UUID) -> list[Turn]:
        if not self.owns(conversation_id):
            return []
        rows = self.conn.execute("SELECT id, seq, question, answer, trace->>'outcome' AS outcome, latency_ms, created_at"
                                 " FROM turns"
                                 " WHERE conversation_id = %s ORDER BY seq", (conversation_id,)).fetchall()
        cited = self.conn.execute(
            "SELECT c.turn_id, c.label, c.chunk_id, c.document_id, c.document_title, c.version_id, c.source, c.section,"
            " c.page, c.text FROM citations c"
            " JOIN turns t ON t.id = c.turn_id WHERE t.conversation_id = %s ORDER BY length(c.label), c.label",
            (conversation_id,)).fetchall()
        by_turn: dict[UUID, list[dict]] = {}
        for c in cited:
            by_turn.setdefault(c.pop("turn_id"), []).append(c)
        return [Turn(**r, citations=by_turn.get(r["id"], [])) for r in rows]


def tidy(conn: Connection, trash_after: timedelta, purge_after: timedelta) -> tuple[int, int]:
    """For every user: conversations not used for ``trash_after`` go to the trash (pinned ones never do), and those in
    the trash longer than ``purge_after`` are deleted for good. Returns how many of each."""
    trashed = conn.execute("UPDATE conversations SET deleted_at = now() WHERE deleted_at IS NULL AND pinned_at IS NULL"
                           " AND updated_at < now() - %s", (trash_after,)).rowcount
    purged = conn.execute("DELETE FROM conversations WHERE deleted_at < now() - %s", (purge_after,)).rowcount
    return trashed, purged


def _title(title: str) -> str:
    return " ".join(title.split())[:TITLE_CHARS]
