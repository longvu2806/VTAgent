"""The agents. Each answers a question with ``ask``; core/agent_factory.py builds the one the settings choose."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from core.models import Answer


class Agent(Protocol):
    def ask(self, question: str) -> Answer: ...
