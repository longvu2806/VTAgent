"""Asking: the question goes through the agent graph of the asker's tenant, and the turn is kept."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import UUID

from services.chat.progress import stages
from services.chat.store import ChatStore, Conversation, Turn

if TYPE_CHECKING:
    from core.agent.query.graph import QueryGraph
    from core.models import Answer, Chunk
    from core.storage.vector_store import VectorStore
    from services.auth.store import Identity
    from services.db import Database


class ChatError(Exception):
    """The request was refused; the message is safe to show."""


class ChatService:
    def __init__(self, db: Database, graph_for: Callable[[str], QueryGraph], vectors: VectorStore):
        self.db = db
        self.graph_for = graph_for  # tenant -> its agent graph, whose every search sees that tenant only
        self.vectors = vectors  # the shared collection; passages are read through a view of one tenant
        self._graphs: dict[str, QueryGraph] = {}
        self._lock = threading.Lock()

    def create(self, who: Identity, title: str) -> Conversation:
        with self.db.transaction() as conn:
            return ChatStore(conn, who.tenant_id, who.user_id).create(title or "Hội thoại mới")

    def ask(self, who: Identity, question: str, conversation_id: UUID | None = None,
            on_stage: Callable[[str], None] | None = None) -> tuple[UUID, UUID, Answer, int]:
        """Returns the conversation, the turn, the answer and the time it took in ms. ``on_stage(node)`` is told each
        stage of the agents as it starts."""
        question = question.strip()
        if not question:
            raise ChatError("the question is empty")
        if conversation_id is not None:
            with self.db.transaction() as conn:
                if not ChatStore(conn, who.tenant_id, who.user_id).owns(conversation_id):
                    raise ChatError("no such conversation")
        started = time.perf_counter()
        graph = self._graph(who.tenant_id)
        if on_stage is None:
            answer = graph.ask(question)  # outside any transaction: it can take minutes
        else:
            with stages(on_stage):
                answer = graph.ask(question)
        latency_ms = round((time.perf_counter() - started) * 1000)
        with self.db.transaction() as conn:
            chats = ChatStore(conn, who.tenant_id, who.user_id)
            conversation_id = conversation_id or chats.create(question).id
            turn_id = chats.add_turn(conversation_id, question, answer, latency_ms)
        return conversation_id, turn_id, answer, latency_ms

    def passage(self, who: Identity, chunk_id: str) -> Chunk | None:
        """A passage of the asker's tenant, to show a citation; None for anyone else's."""
        return self.vectors.for_tenant(who.tenant_id).get(chunk_id)

    def conversations(self, who: Identity) -> list[Conversation]:
        with self.db.transaction() as conn:
            return ChatStore(conn, who.tenant_id, who.user_id).conversations()

    def turns(self, who: Identity, conversation_id: UUID) -> tuple[Conversation, list[Turn]]:
        with self.db.transaction() as conn:
            chats = ChatStore(conn, who.tenant_id, who.user_id)
            conversation = next((c for c in chats.conversations() if c.id == conversation_id), None)
            if conversation is None:
                raise ChatError("no such conversation")
            return conversation, chats.turns(conversation_id)

    def delete(self, who: Identity, conversation_id: UUID) -> None:
        with self.db.transaction() as conn:
            if not ChatStore(conn, who.tenant_id, who.user_id).delete(conversation_id):
                raise ChatError("no such conversation")

    def _graph(self, tenant_id: str) -> QueryGraph:
        """One graph per tenant, built at its first question. The models and the reranker inside are shared."""
        with self._lock:
            if tenant_id not in self._graphs:
                self._graphs[tenant_id] = self.graph_for(tenant_id)
            return self._graphs[tenant_id]
