"""Asking: the question goes through the agent graph of the asker's tenant, and the turn is kept."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from services.chat.progress import stages
from services.chat.store import ChatStore, Conversation, Turn, tidy

if TYPE_CHECKING:
    from core.agent import Agent
    from core.models import Answer, Chunk
    from core.storage.vector_store import VectorStore
    from services.auth.store import Identity
    from services.chat.limits import QuestionLimits
    from services.db import Database


TIDY_EVERY_S = 3600  # how often unused conversations go to the trash and old ones leave it


class ChatError(Exception):
    """The request was refused; the message is safe to show."""


class NotFound(ChatError):
    """No such conversation of the asker's (or none in the trash)."""


class ChatService:
    def __init__(self, db: Database, agent_for: Callable[[str], Agent], vectors: VectorStore, limits: QuestionLimits,
                 trash_after: timedelta, purge_after: timedelta):
        self.db = db
        self.trash_after = trash_after  # unused this long, a conversation goes to the trash (unless pinned)
        self.purge_after = purge_after  # in the trash this long, it is deleted for good
        self._tidied_at = float("-inf")
        self.limits = limits  # questions running at once, per person and in all
        self.agent_for = agent_for  # tenant -> its agent, whose every search sees that tenant only
        self.vectors = vectors  # the shared collection; passages are read through a view of one tenant
        self._agents: dict[str, Agent] = {}
        self._lock = threading.Lock()

    def create(self, who: Identity, title: str) -> Conversation:
        with self.db.transaction() as conn:
            return ChatStore(conn, who.tenant_id, who.user_id).create(title or "Hội thoại mới")

    def ask(self, who: Identity, question: str, conversation_id: UUID | None = None,
            on_stage: Callable[[str], None] | None = None) -> tuple[UUID, UUID, Answer, int]:
        """Returns the conversation, the turn, the answer and the time it took in ms. ``on_stage(node)`` is told each
        stage of the agents as it starts. Raises ``Busy`` when the asker or the server has too many running."""
        question = question.strip()
        if not question:
            raise ChatError("the question is empty")
        if conversation_id is not None:
            with self.db.transaction() as conn:
                if not ChatStore(conn, who.tenant_id, who.user_id).owns(conversation_id):
                    raise ChatError("no such conversation")
        with self.limits.admit(str(who.user_id)):
            started = time.perf_counter()
            agent = self._agent(who.tenant_id)
            if on_stage is None:
                answer = agent.ask(question)  # outside any transaction: it can take minutes
            else:
                with stages(on_stage):
                    answer = agent.ask(question)
        latency_ms = round((time.perf_counter() - started) * 1000)
        with self.db.transaction() as conn:
            chats = ChatStore(conn, who.tenant_id, who.user_id)
            conversation_id = conversation_id or chats.create(question).id
            turn_id = chats.add_turn(conversation_id, question, answer, latency_ms)
        return conversation_id, turn_id, answer, latency_ms

    def passage(self, who: Identity, chunk_id: str) -> Chunk | None:
        """A passage of the asker's tenant, to show a citation; None for anyone else's."""
        return self.vectors.for_tenant(who.tenant_id).get(chunk_id)

    def conversations(self, who: Identity, offset: int, limit: int) -> tuple[list[Conversation], int]:
        """A page of the asker's conversations, pinned first, and how many there are."""
        self._tidy_if_due()
        with self.db.transaction() as conn:
            return ChatStore(conn, who.tenant_id, who.user_id).page(offset, limit)

    def turns(self, who: Identity, conversation_id: UUID) -> tuple[Conversation, list[Turn]]:
        with self.db.transaction() as conn:
            chats = ChatStore(conn, who.tenant_id, who.user_id)
            conversation = chats.get(conversation_id)
            if conversation is None:
                raise NotFound("no such conversation")
            return conversation, chats.turns(conversation_id)

    def rename(self, who: Identity, conversation_id: UUID, title: str) -> Conversation:
        if not title.strip():
            raise ChatError("the title is empty")
        return self._change(who, conversation_id, lambda chats: chats.rename(conversation_id, title))

    def pin(self, who: Identity, conversation_id: UUID, pinned: bool) -> Conversation:
        return self._change(who, conversation_id, lambda chats: chats.pin(conversation_id, pinned))

    def trash(self, who: Identity, conversation_id: UUID) -> None:
        with self.db.transaction() as conn:
            if not ChatStore(conn, who.tenant_id, who.user_id).trash(conversation_id):
                raise NotFound("no such conversation")

    def trashed(self, who: Identity) -> list[Conversation]:
        self._tidy_if_due()
        with self.db.transaction() as conn:
            return ChatStore(conn, who.tenant_id, who.user_id).trashed()

    def restore(self, who: Identity, conversation_id: UUID) -> Conversation:
        with self.db.transaction() as conn:
            chats = ChatStore(conn, who.tenant_id, who.user_id)
            if not chats.restore(conversation_id):
                raise NotFound("no such conversation in the trash")
            return chats.get(conversation_id)

    def purge(self, who: Identity, conversation_id: UUID | None = None) -> int:
        """Deletes for good one conversation of the trash, or the whole trash."""
        with self.db.transaction() as conn:
            n = ChatStore(conn, who.tenant_id, who.user_id).purge(conversation_id)
        if conversation_id is not None and n == 0:
            raise NotFound("no such conversation in the trash")
        return n

    def tidy(self) -> tuple[int, int]:
        """Every user's unused conversations to the trash, and old ones out of it, now."""
        with self.db.transaction() as conn:
            done = tidy(conn, self.trash_after, self.purge_after)
        self._tidied_at = time.monotonic()
        return done

    def _tidy_if_due(self) -> None:
        if time.monotonic() - self._tidied_at >= TIDY_EVERY_S:
            self.tidy()

    def _change(self, who: Identity, conversation_id: UUID, change) -> Conversation:
        with self.db.transaction() as conn:
            chats = ChatStore(conn, who.tenant_id, who.user_id)
            if not change(chats):
                raise NotFound("no such conversation")
            return chats.get(conversation_id)

    def _agent(self, tenant_id: str) -> Agent:
        """One agent per tenant, built at its first question. The models and the reranker inside are shared."""
        with self._lock:
            if tenant_id not in self._agents:
                self._agents[tenant_id] = self.agent_for(tenant_id)
            return self._agents[tenant_id]
