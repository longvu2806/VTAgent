"""The chunk index in Qdrant."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

from core.models import Chunk, RetrievedChunk, SparseVector

if TYPE_CHECKING:
    from qdrant_client import QdrantClient

DENSE = "dense"  # vector names, shared by every configuration
SPARSE = "sparse"
SCROLL_PAGE = 256  # points per request when reading chunks without a search
UPSERT_BATCH = 128  # points per write: a point with its parent's text weighs ~40 kB, and Qdrant takes 32 MB a request


class CollectionMismatchError(ValueError):
    """The collection was built for another retrieval configuration."""


class VectorStore:
    """Chunk index in one Qdrant collection: dense vectors, plus sparse vectors for hybrid
    search fused with the dense ranking by RRF.

    ``sparse_idf``: None = dense only; True = sparse with IDF applied by Qdrant (BM25);
    False = sparse with learned weights, no IDF (bge-m3). ``contextual_headers``: the chunks were
    embedded with their contextual header. ``tenant_id``: every read sees that tenant's chunks only."""

    def __init__(self, client: QdrantClient, collection: str, sparse_idf: bool | None = None,
                 contextual_headers: bool = False, tenant_id: str | None = None):
        self.client = client
        self.collection = collection
        self.sparse_idf = sparse_idf
        self.contextual_headers = contextual_headers
        self.tenant_id = tenant_id
        self._layout_checked = False

    def for_tenant(self, tenant_id: str) -> VectorStore:
        """The same collection, seen by one tenant."""
        return VectorStore(self.client, self.collection, self.sparse_idf, self.contextual_headers, tenant_id)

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
            for field in ("document_id", "version_id", "tenant_id"):  # filters by document, version or tenant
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
        for start in range(0, len(points), UPSERT_BATCH):  # a 2000-page book is thousands of points
            self.client.upsert(self.collection, points[start:start + UPSERT_BATCH])

    def search(self, vector: list[float], limit: int, sparse: SparseVector | None = None,
               candidates: int | None = None, document_ids: list[str] | None = None) -> list[RetrievedChunk]:
        """Top ``limit`` chunks, of ``document_ids`` only when given. With ``sparse``: the top
        ``candidates`` of the dense and of the sparse search, fused by reciprocal rank fusion."""
        from qdrant_client import models

        if not self.client.collection_exists(self.collection):
            return []
        self._check_layout()
        scope = self._scoped(None if document_ids is None else _in_documents(document_ids))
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
                query_filter=scope,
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

    def get(self, chunk_id: str) -> Chunk | None:
        """One chunk by id; None when there is none, or it belongs to another tenant than this store's."""
        if not self.client.collection_exists(self.collection):
            return None
        points = self.client.retrieve(self.collection, [chunk_id], with_payload=True)
        if not points or (self.tenant_id is not None and points[0].payload.get("tenant_id") != self.tenant_id):
            return None
        return Chunk(chunk_id=str(points[0].id), **points[0].payload)

    def delete_version(self, version_id: str) -> None:
        """Removes every chunk of one indexed version (of this tenant, when the store is scoped)."""
        from qdrant_client import models

        if self.client.collection_exists(self.collection):
            condition = models.FieldCondition(key="version_id", match=models.MatchValue(value=version_id))
            self.client.delete(self.collection, points_selector=models.FilterSelector(
                filter=self._scoped(models.Filter(must=[condition]))))

    def _scoped(self, condition):
        """``condition`` limited to this store's tenant; unchanged when the store is not scoped."""
        if self.tenant_id is None:
            return condition
        from qdrant_client import models

        tenant = models.FieldCondition(key="tenant_id", match=models.MatchValue(value=self.tenant_id))
        return models.Filter(must=[tenant, *([condition] if condition is not None else [])])

    def _scroll(self, condition) -> list[Chunk]:
        if not self.client.collection_exists(self.collection):
            return []
        condition = self._scoped(condition)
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
                f"collection {self.collection!r} holds chunks {built} contextual headers, but the configuration "
                f"needs them {needed}; set VTAGENT_COLLECTION to a collection built for this configuration")
        self._layout_checked = True


def _in_documents(document_ids: list[str]):
    from qdrant_client import models

    return models.Filter(must=[models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids))])


def _layout(sparse_idf: bool | None) -> str:
    if sparse_idf is None:
        return "dense vectors only"
    return "dense and sparse vectors " + ("with IDF (BM25)" if sparse_idf else "without IDF (bge-m3)")
