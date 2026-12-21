"""Conversations of one user in one tenant, with each question, its answer and the passages it cites."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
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
    updated_at: datetime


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


class ChatStore:
    def __init__(self, conn: Connection, tenant_id: str, user_id: UUID):
        self.conn = conn
        self.tenant_id = tenant_id
        self.user_id = user_id

    def create(self, title: str) -> Conversation:
        row = self.conn.execute("INSERT INTO conversations (id, tenant_id, user_id, title) VALUES (%s, %s, %s, %s)"
                                " RETURNING id, title, created_at, updated_at",
                                (uuid.uuid4(), self.tenant_id, self.user_id, " ".join(title.split())[:TITLE_CHARS])).fetchone()
        return Conversation(**row)

    def owns(self, conversation_id: UUID) -> bool:
        return self.conn.execute("SELECT 1 FROM conversations WHERE id = %s AND tenant_id = %s AND user_id = %s",
                                 (conversation_id, self.tenant_id, self.user_id)).fetchone() is not None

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

    def conversations(self) -> list[Conversation]:
        rows = self.conn.execute("SELECT id, title, created_at, updated_at FROM conversations WHERE tenant_id = %s"
                                 " AND user_id = %s ORDER BY updated_at DESC", (self.tenant_id, self.user_id)).fetchall()
        return [Conversation(**r) for r in rows]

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

    def delete(self, conversation_id: UUID) -> bool:
        return self.conn.execute("DELETE FROM conversations WHERE id = %s AND tenant_id = %s AND user_id = %s",
                                 (conversation_id, self.tenant_id, self.user_id)).rowcount > 0
