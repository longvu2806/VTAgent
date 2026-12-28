from __future__ import annotations

from typing import TypedDict

from core.agent.critic.prompts import Step, Verdict  # LangGraph reads these hints at run time
from core.models import Answer, RetrievedChunk
from core.retrieval.retriever import Retrieval


class CriticState(TypedDict, total=False):
    """One question on its way through the critic. No reducers: a repair may shrink the evidence, which an
    appending reducer cannot express, so every node sets what it computes."""

    question: str
    timings: dict[str, float]  # the stages spent so far
    first: Retrieval  # what the first draft is written from
    matched: dict[str, RetrievedChunk]  # the passage that matched, where a source is its section
    draft: Answer  # the first draft
    verdict: Verdict
    gaps: list[str]  # parts of the answer no passage covers
    outcome: str  # pass | precision | decompose, as the repair turned out
    steps: list[Step]  # the plan, as run
    evidence: list[RetrievedChunk]  # what the answer is rewritten from
    values: list[str]  # facts the plan extracted
    searches: list[str]  # searches the plan ran
    rewrite: Answer
    answer: Answer  # the answer returned
