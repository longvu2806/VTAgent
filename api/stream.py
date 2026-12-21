"""The answer stream: the stages of the agents as they start, then the answer with its citations, as chunks of the
AI SDK UI Message Stream (v1), which the web UI reads.

The answer is sent whole once the agents are done: the critic may still change the draft, so a draft is never
shown as if it were the answer."""

from __future__ import annotations

import json
import uuid

from core.generation.prompting import NOT_FOUND

HEADERS = {"x-vercel-ai-ui-message-stream": "v1", "cache-control": "no-cache", "x-accel-buffering": "no"}
DONE = "data: [DONE]\n\n"

# The graph nodes the UI names. Others pass silently, such as the Analyst's "detail". Plain RAG is no graph and
# streams no stage.
STAGES = {"search", "gather_evidence", "sort", "choose", "read", "sweep", "catalogue",
          "write_draft", "criticise", "narrow", "plan_searches", "run_plan", "rewrite_answer", "finish"}


def sse(chunk: dict) -> str:
    return f"data: {json.dumps(chunk, ensure_ascii=False, default=str)}\n\n"


def start() -> list[dict]:
    """A new assistant message. Its id must be new for every answer: the UI updates a message that has the id of
    one it already shows, so an id shared by the answers of one conversation overwrote the previous answer."""
    return [{"type": "start", "messageId": uuid.uuid4().hex}]


def stage(node: str) -> list[dict]:
    return [{"type": "data-stage", "id": "stage", "data": {"node": node}}] if node in STAGES else []


def status(answer_text: str) -> str:
    return "not_found" if answer_text.strip().startswith(NOT_FOUND) else "answered"


def finish(turn: dict, citations: list[dict]) -> list[dict]:
    """``turn``: id, status, outcome, latency_ms; ``citations``: as the API returns them."""
    return [
        {"type": "text-start", "id": "answer"},
        {"type": "text-delta", "id": "answer", "delta": turn.pop("answer")},
        {"type": "text-end", "id": "answer"},
        {"type": "data-citations", "id": "citations", "data": citations},
        {"type": "data-turn", "id": "turn", "data": turn},
        {"type": "finish"},
    ]


def error(text: str) -> list[dict]:
    return [{"type": "error", "errorText": text}]
