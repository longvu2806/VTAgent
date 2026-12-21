"""The Analyst's tools that need no model (SDD 6.4): the archive's catalogue, and reading documents."""

from __future__ import annotations

from dataclasses import replace

from core.ingestion.metadata import document_label
from core.models import Chunk, RetrievedChunk


def catalogue(first_chunks: list[Chunk]) -> str:
    """The archive's documents, numbered from 1: "3. Luật đầu tư (143/2025/QH15)"."""
    return "\n".join(f"{n}. {document_label(c.title, c.doc_number) or c.source}" for n, c in enumerate(first_chunks, 1))


def sections(chunks: list[Chunk]) -> list[RetrievedChunk]:
    """A whole document as sources in reading order: chunks of one parent become that section."""
    sources, seen = [], set()
    for chunk in chunks:
        if chunk.parent_id is None:
            sources.append(RetrievedChunk(chunk, 1.0))
        elif chunk.parent_id not in seen:
            seen.add(chunk.parent_id)
            whole = replace(chunk, text=chunk.parent_text, section=chunk.parent_section or chunk.section)
            sources.append(RetrievedChunk(whole, 1.0))
    return sources


def in_turn(ranked: list[list[RetrievedChunk]], limit: int) -> list[RetrievedChunk]:
    """``limit`` hits taken from each list in turn, so that no document crowds out the others."""
    longest = max(map(len, ranked), default=0)
    return [hits[rank] for rank in range(longest) for hits in ranked if rank < len(hits)][:limit]
