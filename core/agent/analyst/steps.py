"""What the Analyst's nodes compute: grouping, labels and listings of passages. No model calls here."""

from __future__ import annotations

import re
from collections import defaultdict

from core.agent.analyst.tools import catalogue
from core.ingestion.metadata import document_label
from core.models import Chunk, RetrievedChunk


def by_document(pool: list[RetrievedChunk]) -> list[list[RetrievedChunk]]:
    """The passages found, grouped by document; documents by the scores of their three best."""
    groups = defaultdict(list)
    for hit in pool:
        groups[hit.chunk.document_id].append(hit)
    return sorted(groups.values(), key=lambda hits: sum(h.score for h in hits[:3]), reverse=True)


def unique(hits: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """The hits without repeats; the first of each stays."""
    first: dict[str, RetrievedChunk] = {}
    for hit in hits:
        first.setdefault(hit.chunk.chunk_id, hit)
    return list(first.values())


def numbered(passages: list[RetrievedChunk]) -> str:
    return "\n\n".join(f"[{n}] {' · '.join(filter(None, (label(p.chunk), p.chunk.section)))}\n{p.chunk.text}"
                       for n, p in enumerate(passages, 1))


def label(chunk: Chunk) -> str:
    return document_label(chunk.title, chunk.doc_number) or chunk.source


def listing(documents: list[list[RetrievedChunk]], excerpts: int, excerpt_chars: int) -> str:
    entries = []
    for n, hits in enumerate(documents, 1):
        lines = [f"   - {h.chunk.section.split(' › ')[-1]}: {one_line(h.chunk.text)[:excerpt_chars]}"
                 for h in hits[:excerpts]]
        entries.append("\n".join([f"{n}. {label(hits[0].chunk)}", *lines]))
    return "\n\n".join(entries)


def catalogue_source(first_chunks: list[Chunk]) -> RetrievedChunk:
    """The list of documents as a source of its own, cited like any other."""
    name = "Danh mục tài liệu"
    return RetrievedChunk(Chunk(chunk_id=name, version_id="", source=name, page=None, index=0,
                                text=catalogue(first_chunks)), 1.0)


def one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
