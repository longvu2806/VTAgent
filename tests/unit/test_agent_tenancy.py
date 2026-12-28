"""Every agent built for a tenant searches that tenant's documents only.

The agents are built by the real factory, with fakes only for the models and Qdrant. Two tenants share one collection,
as they do in the service. A test that answers with a fake agent cannot show this: the fake picks its own passages."""

import functools
from types import FunctionType, MethodType

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from qdrant_client import QdrantClient

from config import Settings
from core import agent_factory
from core.models import Chunk
from core.retrieval.retriever import Retriever
from core.storage.vector_store import VectorStore

EMBEDDER = DeterministicFakeEmbedding(size=16)
TEXTS = ["Điều 1. Phạt chậm giao hàng 8% giá trị.", "Điều 2. Thời hạn bảo hành 24 tháng.", "Điều 3. Bên mua thanh toán."]
CONFIGS = {"rag": {}, "analyst": {"analyst": True}, "critic": {"critic": True}, "both": {"critic": True, "analyst": True}}


class WordTokenizer:
    """Counts words, like the tokenizer counts tokens."""

    class Encoding:
        def __init__(self, text):
            self.ids = text.split()

    def encode(self, text, add_special_tokens=False):
        return self.Encoding(text)


@pytest.fixture
def factory(monkeypatch):
    """The factory with offline fakes, over one collection holding the same contract for tenants a and b."""
    client = QdrantClient(":memory:")
    monkeypatch.setattr(agent_factory, "_embedder", lambda s: EMBEDDER)
    monkeypatch.setattr(agent_factory, "_qdrant", lambda url, path: client)
    monkeypatch.setattr(agent_factory, "_tokenizer", lambda name: WordTokenizer())
    shared = VectorStore(client, "shared")
    for tenant in ("a", "b"):
        chunks = [Chunk(f"00000000-0000-0000-000{1 if tenant == 'a' else 2}-00000000000{i}", f"v{tenant}", f"{tenant}.docx", 1, i, text,
                        document_id=f"d{tenant}", tenant_id=tenant, title=f"Hợp đồng {tenant}") for i, text in enumerate(TEXTS)]
        shared.upsert(chunks, EMBEDDER.embed_documents(TEXTS))
    return client


def _settings(**values) -> Settings:
    return Settings(_env_file=None, collection="shared", chunking="structured", llm_num_ctx=65536, **values)


def _reachable(root, kind) -> list:
    """Every object of ``kind`` the agent can reach: attributes, containers, partials, bound methods and closures,
    followed through VTAgent's own objects (not into libraries)."""
    found, seen, todo = [], set(), [root]
    while todo:
        o = todo.pop()
        if id(o) in seen or isinstance(o, (str, bytes, int, float, bool, type(None), type)):
            continue
        seen.add(id(o))
        if isinstance(o, kind):
            found.append(o)
        if isinstance(o, dict):
            todo += o.values()
        elif isinstance(o, (list, tuple, set, frozenset)):
            todo += o
        elif isinstance(o, functools.partial):
            todo += [o.func, *o.args, *o.keywords.values()]
        elif isinstance(o, MethodType):
            todo.append(o.__self__)
        elif isinstance(o, FunctionType):
            todo += [c.cell_contents for c in o.__closure__ or ()]
        elif type(o).__module__.startswith(("core.", "services.")) and hasattr(o, "__dict__"):
            todo += vars(o).values()
    return found


@pytest.mark.parametrize("config", CONFIGS)
def test_every_store_an_agent_can_reach_is_its_tenants(factory, config):
    agent = agent_factory.build_agent(_settings(**CONFIGS[config]), tenant_id="a")
    stores = _reachable(agent, VectorStore)

    assert stores and {s.tenant_id for s in stores} == {"a"}


@pytest.mark.parametrize("config", CONFIGS)
def test_every_search_of_an_agent_finds_only_its_tenants_passages(factory, config):
    agent = agent_factory.build_agent(_settings(**CONFIGS[config]), tenant_id="a")
    retrievers = _reachable(agent, Retriever)

    assert retrievers
    for retriever in retrievers:
        found = retriever.retrieve("Phạt chậm giao hàng?", {})
        assert found.hits and {h.chunk.tenant_id for h in found.hits + found.sources} == {"a"}
    for store in _reachable(agent, VectorStore):  # the catalogue and whole documents the Analyst reads
        assert {c.tenant_id for c in store.first_chunks()} == {"a"} and store.document_chunks("db") == []


def test_an_agent_built_without_a_tenant_sees_both(factory):
    """The check above can fail: unscoped, the same searches reach the other tenant."""
    agent = agent_factory.build_agent(_settings(**CONFIGS["both"]))
    [hits] = {frozenset(h.chunk.tenant_id for h in r.retrieve("Phạt chậm giao hàng?", {}).hits)
              for r in _reachable(agent, Retriever)[:1]}

    assert hits == {"a", "b"}
