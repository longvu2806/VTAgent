"""Asking questions, the conversations they belong to, and the passages answers cite."""

from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from api import stream
from api.deps import identity, services
from api.schemas import (AnswerOut, CitationOut, ConversationDetail, ConversationOut, NewConversation, PassageOut,
                         Question, TurnIn, TurnOut)
from core.models import Answer
from observability import log
from services.auth.store import Identity
from services.chat.limits import Busy
from services.chat.service import ChatError
from services.container import Services

router = APIRouter()
FAILED = "Đã có lỗi khi xử lý câu hỏi. Chi tiết nằm trong log của máy chủ."


def _citations(answer: Answer) -> list[CitationOut]:
    return [CitationOut(label=c.label, chunk_id=c.chunk.chunk_id, document_id=c.chunk.document_id,
                        document_title=c.chunk.title or c.chunk.source, version_id=c.chunk.version_id,
                        source=c.chunk.source, section=c.chunk.section, page=c.chunk.page, text=c.chunk.text)
            for c in answer.citations]


@router.post("/ask", response_model=AnswerOut)
def ask(body: Question, who: Identity = Depends(identity), svc: Services = Depends(services)) -> AnswerOut:
    """Answers from the documents of the asker's organisation only, in one reply. Can take minutes."""
    try:
        conversation_id, turn_id, answer, _ = svc.chat.ask(who, body.question, body.conversation_id)
    except Busy as e:
        raise HTTPException(429, str(e)) from e
    except ChatError as e:
        raise HTTPException(400, str(e)) from e
    return AnswerOut(conversation_id=conversation_id, turn_id=turn_id, answer=answer.text, citations=_citations(answer),
                     outcome=answer.trace.get("outcome"), timings=answer.timings)


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create(body: NewConversation, who: Identity = Depends(identity), svc: Services = Depends(services)) -> ConversationOut:
    c = svc.chat.create(who, body.title)
    return ConversationOut(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at)


@router.post("/conversations/{conversation_id}/turns")
async def ask_streaming(conversation_id: UUID, body: TurnIn, who: Identity = Depends(identity),
                        svc: Services = Depends(services)) -> StreamingResponse:
    """Answers a question as an AI SDK UI Message Stream: the agents' stages as they start, then the answer."""
    loop = asyncio.get_running_loop()
    chunks: asyncio.Queue[list[dict] | None] = asyncio.Queue()

    def put(items: list[dict] | None) -> None:
        loop.call_soon_threadsafe(chunks.put_nowait, items)

    def run() -> None:
        try:
            put(stream.start(str(conversation_id)))
            _, turn_id, answer, latency_ms = svc.chat.ask(who, body.question, conversation_id,
                                                          on_stage=lambda node: put(stream.stage(node)))
            turn = {"id": str(turn_id), "answer": answer.text, "status": stream.status(answer.text),
                    "outcome": answer.trace.get("outcome"), "latency_ms": latency_ms}
            put(stream.finish(turn, [c.model_dump() for c in _citations(answer)]))
        except ChatError as e:
            put(stream.error(str(e)))
        except Exception:
            log.exception("question failed")
            put(stream.error(FAILED))
        finally:
            put(None)

    async def events():
        task = loop.run_in_executor(None, run)  # the agents block; the stream stays responsive
        while (items := await chunks.get()) is not None:
            for chunk in items:
                yield stream.sse(chunk)
        yield stream.DONE
        await task

    return StreamingResponse(events(), media_type="text/event-stream", headers=stream.HEADERS)


@router.get("/passages/{chunk_id}", response_model=PassageOut)
async def passage(chunk_id: str, who: Identity = Depends(identity), svc: Services = Depends(services)) -> PassageOut:
    chunk = await run_in_threadpool(svc.chat.passage, who, chunk_id)
    if chunk is None:
        raise HTTPException(404, "no such passage")
    return PassageOut(chunk_id=chunk.chunk_id, document_id=chunk.document_id, document_title=chunk.title or chunk.source,
                      version_id=chunk.version_id, source=chunk.source, section=chunk.section, page=chunk.page,
                      text=chunk.text, context=chunk.parent_text or chunk.text)


@router.get("/conversations", response_model=list[ConversationOut])
def conversations(who: Identity = Depends(identity), svc: Services = Depends(services)) -> list[ConversationOut]:
    return [ConversationOut(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at)
            for c in svc.chat.conversations(who)]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def conversation(conversation_id: UUID, who: Identity = Depends(identity),
                 svc: Services = Depends(services)) -> ConversationDetail:
    try:
        c, turns = svc.chat.turns(who, conversation_id)
    except ChatError as e:
        raise HTTPException(404, str(e)) from e
    return ConversationDetail(
        id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at,
        turns=[TurnOut(id=t.id, seq=t.seq, question=t.question, answer=t.answer, status=stream.status(t.answer),
                       outcome=t.outcome, latency_ms=t.latency_ms, created_at=t.created_at,
                       citations=[CitationOut(**c) for c in t.citations]) for t in turns])


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete(conversation_id: UUID, who: Identity = Depends(identity), svc: Services = Depends(services)) -> None:
    try:
        svc.chat.delete(who, conversation_id)
    except ChatError as e:
        raise HTTPException(404, str(e)) from e
