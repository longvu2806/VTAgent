"""Hybrid search in Qdrant: dense + sparse vectors fused by RRF, and collection layout checks."""

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from qdrant_client import QdrantClient

from core.models import Chunk
from core.retrieval.sparse import BM25Encoder
from core.storage.vector_store import CollectionMismatchError, VectorStore

TEXTS = [f"Điều {i}. Quy định chung về nội dung thứ {i}." for i in range(1, 20)] + [
    "Phạt tiền từ 160.000.000 đồng đến 200.000.000 đồng."]
BM25 = BM25Encoder(k1=1.2, b=0.75, avg_len=10)
EMBEDDER = DeterministicFakeEmbedding(size=16)  # random vectors: dense search cannot find the number


@pytest.fixture
def client():
    return QdrantClient(":memory:")


def _store(client, sparse_idf, collection="c", sparse=True):
    store = VectorStore(client, collection, sparse_idf=sparse_idf)
    chunks = [Chunk(f"00000000-0000-0000-0000-{i:012d}", "d", "law.pdf", 1, i, t) for i, t in enumerate(TEXTS)]
    store.upsert(chunks, EMBEDDER.embed_documents(TEXTS), BM25.documents(TEXTS) if sparse else None)
    return store


def test_hybrid_search_finds_the_exact_number(client):
    question = "số tiền 160.000.000"
    vector = EMBEDDER.embed_query(question)
    dense = [h.chunk.text for h in _store(client, None, "dense", sparse=False).search(vector, len(TEXTS))]
    assert "160.000.000" not in " ".join(dense[:10])  # random vectors rank it low

    [hit] = _store(client, sparse_idf=True).search(vector, 1, sparse=BM25.query(question), candidates=40)

    assert "160.000.000" in hit.chunk.text


def test_without_a_sparse_query_the_search_is_dense_only(client):
    hybrid, dense = _store(client, sparse_idf=True, collection="hybrid"), _store(client, None, "dense", sparse=False)
    vector = EMBEDDER.embed_query("phạt tiền")

    assert [h.chunk.chunk_id for h in hybrid.search(vector, 5)] == [h.chunk.chunk_id for h in dense.search(vector, 5)]


@pytest.mark.parametrize(("built", "configured"), [(None, True), (True, None), (True, False), (False, True)])
def test_a_collection_built_for_another_configuration_is_refused(client, built, configured):
    _store(client, built, sparse=built is not None)

    with pytest.raises(CollectionMismatchError, match="VTAGENT_COLLECTION"):
        VectorStore(client, "c", sparse_idf=configured).search(EMBEDDER.embed_query("q"), 5)


@pytest.mark.parametrize("headers", [True, False])
def test_a_collection_built_with_other_contextual_headers_is_refused(client, headers):
    chunk = Chunk("00000000-0000-0000-0000-000000000001", "v", "law.pdf", 1, 0, "Điều 1. X",
                  header="[Luật X › Điều 1. X]" if headers else "")
    VectorStore(client, "c", contextual_headers=headers).upsert([chunk], EMBEDDER.embed_documents(["Điều 1. X"]))

    assert VectorStore(client, "c", contextual_headers=headers).search(EMBEDDER.embed_query("q"), 1)
    with pytest.raises(CollectionMismatchError, match="contextual headers"):
        VectorStore(client, "c", contextual_headers=not headers).search(EMBEDDER.embed_query("q"), 1)


def _two_documents(client, sparse):
    store = VectorStore(client, "two", sparse_idf=True if sparse else None)
    chunks = [Chunk(f"00000000-0000-0000-000{d}-{i:012d}", f"v{d}", f"{d}.pdf", 1, i, f"Khoản {i} của văn bản {d}. Bảo lãnh.",
                    document_id=f"v{d}") for d in (1, 2) for i in (2, 0, 1)]
    store.upsert(chunks, EMBEDDER.embed_documents([c.text for c in chunks]),
                 BM25.documents([c.text for c in chunks]) if sparse else None)
    return store


@pytest.mark.parametrize("sparse", [True, False])
def test_a_search_within_one_document_returns_only_its_chunks(client, sparse):
    query = BM25.query("bảo lãnh") if sparse else None
    hits = _two_documents(client, sparse).search(EMBEDDER.embed_query("bảo lãnh"), 10, sparse=query, document_ids=["v2"])

    assert sorted(h.chunk.document_id for h in hits) == ["v2"] * 3


def test_a_document_is_read_in_order_and_the_first_chunks_name_the_documents(client):
    store = _two_documents(client, sparse=False)

    assert [c.index for c in store.document_chunks("v1")] == [0, 1, 2]
    assert [(c.document_id, c.index) for c in store.first_chunks()] == [("v1", 0), ("v2", 0)]


def _two_tenants(client):
    """The same law indexed by tenant a and by tenant b, as different versions."""
    store = VectorStore(client, "shared", sparse_idf=True)
    for n, tenant in enumerate(("a", "b")):
        chunks = [Chunk(f"00000000-0000-0000-000{n}-{i:012d}", f"v{tenant}", "law.pdf", 1, i, t, document_id=f"d{tenant}",
                        tenant_id=tenant) for i, t in enumerate(TEXTS)]
        store.upsert(chunks, EMBEDDER.embed_documents(TEXTS), BM25.documents(TEXTS))
    return store


@pytest.mark.parametrize("sparse", [True, False])
def test_a_tenant_finds_only_its_own_chunks(client, sparse):
    store = _two_tenants(client).for_tenant("a")
    question = "số tiền 160.000.000"

    hits = store.search(EMBEDDER.embed_query(question), 40, sparse=BM25.query(question) if sparse else None, candidates=40)

    assert hits and {h.chunk.tenant_id for h in hits} == {"a"}


def test_a_tenant_reads_and_lists_only_its_own_documents(client):
    store = _two_tenants(client).for_tenant("b")

    assert store.document_chunks("da") == []  # another tenant's document cannot be named into view
    assert {c.tenant_id for c in store.first_chunks()} == {"b"}


def test_deleting_a_version_leaves_other_tenants_alone(client):
    shared = _two_tenants(client)
    shared.for_tenant("a").delete_version("va")
    shared.for_tenant("a").delete_version("vb")  # b's version, named by a: nothing happens

    assert shared.for_tenant("a").first_chunks() == []
    assert len(shared.for_tenant("b").document_chunks("db")) == len(TEXTS)


def test_a_chunk_is_read_by_id_only_by_its_tenant(client):
    shared = _two_tenants(client)
    chunk_id = "00000000-0000-0000-0000-000000000003"  # tenant a's

    assert shared.for_tenant("a").get(chunk_id).text == TEXTS[3]
    assert shared.for_tenant("b").get(chunk_id) is None
    assert shared.for_tenant("a").get("00000000-0000-0000-0009-000000000000") is None  # no such chunk


def test_many_chunks_are_written_in_batches(client, monkeypatch):
    """Qdrant refuses a request over 32 MB: a long book's chunks in one request were 118 MB."""
    from core.storage import vector_store

    store, sizes = VectorStore(client, "batches"), []
    upsert = client.upsert
    monkeypatch.setattr(client, "upsert", lambda collection, points: (sizes.append(len(points)), upsert(collection, points)))
    texts = [f"Điều {i}. Nội dung {i}." for i in range(2 * vector_store.UPSERT_BATCH + 5)]
    store.upsert([Chunk(f"00000000-0000-0000-0000-{i:012d}", "v", "s.pdf", 1, i, t) for i, t in enumerate(texts)],
                 EMBEDDER.embed_documents(texts))

    assert sizes == [vector_store.UPSERT_BATCH, vector_store.UPSERT_BATCH, 5]
    assert client.count("batches").count == len(texts)
