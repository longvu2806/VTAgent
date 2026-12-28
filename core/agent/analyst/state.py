from __future__ import annotations

from typing import TypedDict

from core.models import RetrievedChunk  # LangGraph reads these hints at run time
from core.retrieval.retriever import Retrieval


class AnalystState(TypedDict, total=False):
    """One question on its way through the Analyst. No reducers: every node sets what it computes."""

    question: str
    timings: dict[str, float]  # the caller's, filled in place
    pool: list[RetrievedChunk]  # the archive search, best first
    found: list[RetrievedChunk]  # the passages plain RAG would read
    enough: list[RetrievedChunk]  # the same, assembled into its context
    ranked: list[list[RetrievedChunk]]  # the pool by document
    scope: str  # where the answer lies: detail | documents | archive | catalogue
    named: list[str]  # the documents the model chose to read closely
    evidence: Retrieval  # what the answer is written from
