"""Storage: chunk index in Qdrant, registry of indexed documents in SQLite."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

from core.models import Chunk, DocumentRecord, RetrievedChunk, SparseVector

if TYPE_CHECKING:
    from qdrant_client import QdrantClient

DENSE = "dense"  # vector names, shared by every config (SAD 7.3)
SPARSE = "sparse"
SCROLL_PAGE = 256  # points per request when reading chunks without a search


class CollectionMismatchError(ValueError):
    """The collection was built for another retrieval configuration."""


class VectorStore:
    """Chunk index in one Qdrant collection: dense vectors, plus sparse vectors for hybrid
    search (R3) fused with the dense ranking by RRF (SAD 6.5).

    ``sparse_idf``: None = dense only; True = sparse with IDF applied by Qdrant (BM25);
    False = sparse with learned weights, no IDF (bge-m3). ``contextual_headers``: the chunks were
    embedded with their R2 header."""

    def __init__(self, client: QdrantClient, collection: str, sparse_idf: bool | None = None,
                 contextual_headers: bool = False):
        self.client = client
        self.collection = collection
        self.sparse_idf = sparse_idf
        self.contextual_headers = contextual_headers
        self._layout_checked = False

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], sparse: list[SparseVector] | None = None) -> None:
        from qdrant_client import models

        if not self.client.collection_exists(self.collection):
            sparse_config = None
            if self.sparse_idf is not None:
                modifier = models.Modifier.IDF if self.sparse_idf else None
                sparse_config = {SPARSE: models.SparseVectorParams(modifier=modifier)}
            self.client.create_collection(
                self.collection,
                vectors_config={DENSE: models.VectorParams(size=len(vectors[0]), distance=models.Distance.COSINE)},
                sparse_vectors_config=sparse_config,
            )
            for field in ("document_id", "version_id"):  # filters by document or version (SDD 4.4)
                self.client.create_payload_index(self.collection, field, field_schema=models.PayloadSchemaType.KEYWORD)
        self._check_layout()
        points = []
        for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            payload = asdict(chunk)
            del payload["chunk_id"]  # stored as the point id
            named = {DENSE: vector}
            if sparse is not None:
                named[SPARSE] = models.SparseVector(indices=sparse[i].indices, values=sparse[i].values)
            points.append(models.PointStruct(id=chunk.chunk_id, vector=named, payload=payload))
        self.client.upsert(self.collection, points)

    def search(self, vector: list[float], limit: int, sparse: SparseVector | None = None,
               candidates: int | None = None, document_ids: list[str] | None = None) -> list[RetrievedChunk]:
        """Top ``limit`` chunks, of ``document_ids`` only when given. With ``sparse``: the top
        ``candidates`` of the dense and of the sparse search, fused by reciprocal rank fusion."""
        from qdrant_client import models

        if not self.client.collection_exists(self.collection):
            return []
        self._check_layout()
        scope = None if document_ids is None else _in_documents(document_ids)
        if sparse is None:
            hits = self.client.query_points(
                self.collection, query=vector, using=DENSE, limit=limit, query_filter=scope, with_payload=True
            ).points
        else:
            pool = candidates or limit
            hits = self.client.query_points(
                self.collection,
                prefetch=[
                    models.Prefetch(query=vector, using=DENSE, limit=pool, filter=scope),
                    models.Prefetch(query=models.SparseVector(indices=sparse.indices, values=sparse.values),
                                    using=SPARSE, limit=pool, filter=scope),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=limit,
                with_payload=True,
            ).points
        return [RetrievedChunk(Chunk(chunk_id=str(h.id), **h.payload), h.score) for h in hits]

    def document_chunks(self, document_id: str) -> list[Chunk]:
        """Every chunk of one document, in reading order."""
        return self._scroll(_in_documents([document_id]))

    def first_chunks(self) -> list[Chunk]:
        """The first chunk of every document: it carries the document's title and number."""
        from qdrant_client import models

        return self._scroll(models.Filter(must=[models.FieldCondition(key="index", match=models.MatchValue(value=0))]))

    def _scroll(self, condition) -> list[Chunk]:
        if not self.client.collection_exists(self.collection):
            return []
        found, offset = [], None
        while True:
            points, offset = self.client.scroll(self.collection, scroll_filter=condition, limit=SCROLL_PAGE,
                                                offset=offset, with_payload=True)
            found += [Chunk(chunk_id=str(p.id), **p.payload) for p in points]
            if offset is None:
                return sorted(found, key=lambda c: (c.source, c.document_id, c.index))

    def _check_layout(self) -> None:
        """Fail early, with a hint, when the collection was built for another configuration."""
        if self._layout_checked:
            return
        from qdrant_client import models

        params = self.client.get_collection(self.collection).config.params
        sparse = (params.sparse_vectors or {}).get(SPARSE)
        built = None if sparse is None else sparse.modifier == models.Modifier.IDF
        if built != self.sparse_idf:
            raise CollectionMismatchError(
                f"collection {self.collection!r} holds {_layout(built)}, but the configuration needs "
                f"{_layout(self.sparse_idf)}; set VTAGENT_COLLECTION to a collection built for this configuration")
        points, _ = self.client.scroll(self.collection, limit=50, with_payload=["header"])
        headers = any(p.payload.get("header") for p in points)
        if points and headers != self.contextual_headers:
            built, needed = ("with", "without") if headers else ("without", "with")
            raise CollectionMismatchError(
                f"collection {self.collection!r} holds chunks {built} contextual headers (R2), but the configuration "
                f"needs them {needed}; set VTAGENT_COLLECTION to a collection built for this configuration")
        self._layout_checked = True


def _in_documents(document_ids: list[str]):
    from qdrant_client import models

    return models.Filter(must=[models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids))])


def _layout(sparse_idf: bool | None) -> str:
    if sparse_idf is None:
        return "dense vectors only"
    return "dense and sparse vectors " + ("with IDF (BM25)" if sparse_idf else "without IDF (bge-m3)")


class DocumentRegistry:
    """Documents already indexed into one collection, so re-ingesting skips them."""

    def __init__(self, db_path: Path, collection: str):
        self.collection = collection
        self.conn = sqlite3.connect(db_path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS documents ("
            " version_id TEXT NOT NULL, collection TEXT NOT NULL, source TEXT NOT NULL,"
            " stored_path TEXT NOT NULL, n_chunks INTEGER NOT NULL, ingested_at TEXT NOT NULL,"
            " PRIMARY KEY (version_id, collection))"
        )

    def get(self, version_id: str) -> DocumentRecord | None:
        row = self.conn.execute(
            "SELECT version_id, source, stored_path, n_chunks, ingested_at FROM documents"
            " WHERE version_id = ? AND collection = ?",
            (version_id, self.collection),
        ).fetchone()
        return DocumentRecord(*row) if row else None

    def documents(self) -> list[DocumentRecord]:
        rows = self.conn.execute(
            "SELECT version_id, source, stored_path, n_chunks, ingested_at FROM documents WHERE collection = ?",
            (self.collection,),
        ).fetchall()
        return [DocumentRecord(*row) for row in rows]

    def add(self, record: DocumentRecord) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO documents VALUES (?, ?, ?, ?, ?, ?)",
                (record.version_id, self.collection, record.source, record.stored_path,
                 record.n_chunks, record.ingested_at),
            )
