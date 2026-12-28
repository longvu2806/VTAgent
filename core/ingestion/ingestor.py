"""Ingestion: parse → chunks → embed → Qdrant; originals kept in a file store."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from core.ingestion.metadata import extract_metadata
from core.ingestion.parsing import UnsupportedDocumentError, parse
from core.models import Chunk, DocumentRecord, PageText
from observability import log, timed

if TYPE_CHECKING:
    from langchain_core.embeddings import Embeddings

    from core.ingestion.chunkers.base import Piece
    from core.retrieval.sparse import SparseEncoder
    from core.storage.registry import DocumentRegistry
    from core.storage.vector_store import VectorStore


class Ingestor:
    def __init__(
        self,
        files_dir: Path,
        chunker: Callable[[list[PageText]], list[Piece]],
        embedder: Embeddings,
        store: VectorStore,
        registry: DocumentRegistry,
        sparse_encoder: SparseEncoder | None = None,
        context_header: Callable[[str, str, str], str] | None = None,
        parse_workers: int = 1,
        embed_batch_size: int = 64,
    ):
        self.files_dir = files_dir
        self.chunker = chunker  # split_pages_fixed or split_structured, configured
        self.embedder = embedder
        self.store = store
        self.registry = registry
        self.sparse_encoder = sparse_encoder  # hybrid search: BM25 or bge-m3 term weights
        self.context_header = context_header  # contextual headers: (title, number, section) -> header; None: no header
        self.parse_workers = parse_workers  # processes parsing files ahead (ingest_many), or one long PDF (index_file)
        self.embed_batch_size = embed_batch_size  # chunks per embedding request
        files_dir.mkdir(parents=True, exist_ok=True)

    def ingest(self, path: Path) -> DocumentRecord:
        """Index one file. A file already indexed into this collection is skipped."""
        [(_, result)] = self.ingest_many([path])
        if isinstance(result, UnsupportedDocumentError):
            raise result
        return result

    def ingest_many(self, paths: list[Path]) -> Iterator[tuple[Path, DocumentRecord | UnsupportedDocumentError]]:
        """Index files in order, yielding each one's record, or the error if it cannot be read.
        Parsing, the slow CPU-bound step, runs ahead in ``parse_workers`` processes; embedding
        and storing stay here, one file at a time. A file already indexed is skipped."""
        ids = {path: hashlib.sha256(path.read_bytes()).hexdigest()[:32] for path in paths}
        pool = ProcessPoolExecutor(self.parse_workers) if self.parse_workers > 1 else ThreadPoolExecutor(1)
        with pool:
            parsed = {}
            for path in paths:
                if ids[path] not in parsed and self.registry.get(ids[path]) is None:
                    parsed[ids[path]] = pool.submit(parse, path)
            for path in paths:
                version_id = ids[path]
                if (record := self.registry.get(version_id)) is not None:
                    log.info("%s already indexed as %s, skipping", path.name, version_id)
                    yield path, record
                    continue
                try:
                    pages = parsed[version_id].result()
                except UnsupportedDocumentError as e:
                    yield path, e
                    continue
                yield path, self._index(path, version_id, pages)

    def index_file(self, path: Path, version_id: str, document_id: str, tenant_id: str, source: str) -> int:
        """Indexes one file as a version of a document the caller keeps track of: no copy in the file store
        and no registry entry, both of which the caller owns. Returns the number of chunks."""
        return self._store(self._chunk(version_id, source, parse(path, self.parse_workers), document_id, tenant_id))

    def _index(self, path: Path, version_id: str, pages: list[PageText]) -> DocumentRecord:
        chunks = self._chunk(version_id, path.name, pages)
        self._store(chunks)

        stored = self.files_dir / f"{version_id}{path.suffix.lower()}"
        shutil.copyfile(path, stored)
        record = DocumentRecord(
            version_id=version_id,
            source=path.name,
            stored_path=str(stored),
            n_chunks=len(chunks),
            ingested_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        self.registry.add(record)
        return record

    def _store(self, chunks: list[Chunk]) -> int:
        texts = [f"{c.header}\n{c.text}" if c.header else c.text for c in chunks]  # the contextual header is searched too
        with timed(f"embed {len(chunks)} chunks"):
            # In batches: Ollama dropped a single request of 503 chunks (a 168-page law) after ~30 s.
            vectors = [v for i in range(0, len(texts), self.embed_batch_size)
                       for v in self.embedder.embed_documents(texts[i : i + self.embed_batch_size])]
        sparse = None
        if self.sparse_encoder is not None:
            with timed(f"sparse vectors for {len(chunks)} chunks"):
                sparse = self.sparse_encoder.documents(texts)
        self.store.upsert(chunks, vectors, sparse)
        return len(chunks)

    def _chunk(self, version_id: str, source: str, pages: list[PageText], document_id: str = "",
               tenant_id: str = "") -> list[Chunk]:
        title, number = extract_metadata(pages) if self.context_header is not None else ("", "")
        chunks = []
        for index, piece in enumerate(self.chunker(pages)):
            chunk_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"vtagent:{version_id}:{index}"))
            parent_id = None if piece.parent_key is None else str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"vtagent:{version_id}:parent:{piece.parent_key}"))
            header = "" if self.context_header is None else self.context_header(title, number, piece.section)
            chunks.append(Chunk(chunk_id, version_id, source, piece.page, index, piece.text,
                                piece.section, parent_id, piece.parent_text, document_id=document_id or version_id,
                                title=title, doc_number=number, header=header, parent_section=piece.parent_section,
                                tenant_id=tenant_id))
        return chunks
