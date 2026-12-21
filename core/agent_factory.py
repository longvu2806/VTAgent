"""Builds pipeline components from settings — the only config-aware module in core/."""

from __future__ import annotations

import atexit
from collections.abc import Callable
from functools import cache, partial
from typing import TYPE_CHECKING, TypeVar

from config import Settings
from config import settings as default_settings
from core.agent.query.graph import QueryGraph
from core.generation.pipeline import RAGPipeline
from core.generation.prompting import SYSTEM_PROMPTS
from core.ingestion.chunkers.fixed import split_pages_fixed
from core.ingestion.chunkers.headers import context_header
from core.ingestion.chunkers.structured import split_structured
from core.ingestion.ingestor import Ingestor
from core.retrieval.context import assemble
from core.retrieval.rerank import Reranker, onnx_cross_encoder
from core.retrieval.retriever import Retriever
from core.retrieval.sparse import BgeM3SparseEncoder, BM25Encoder
from core.storage.registry import DocumentRegistry
from core.storage.vector_store import VectorStore
from observability import log

if TYPE_CHECKING:
    from langchain_core.embeddings import Embeddings
    from langchain_core.language_models import BaseChatModel
    from qdrant_client import QdrantClient
    from tokenizers import Tokenizer

    from core.agent.analyst.graph import Analyst
    from core.agent.critic.graph import Critic
    from core.retrieval.rerank import Score
    from core.retrieval.sparse import SparseEncoder

Reply = TypeVar("Reply")  # the schema a model must fill

FALLBACK_CHUNK_TOKENS = 300  # documents without recognised structure (SAD 6.2)
CANDIDATES = 40  # hits from each of the dense and sparse searches, and reranked (SAD Table 9.1)
ANALYST_POOL = 100  # passages reranked to find a question's documents: the right ones are among the first 10 for 96%
ANALYST_INSIDE = 20  # passages reranked inside one document
ANALYST_EXCERPTS, ANALYST_EXCERPT_CHARS = 2, 300  # what the model sees of each listed document
ANALYST_SWEEP_KEEP = 40  # passages of a sweep the answer is written from: 16k tokens at most, as children have 400
CRITIC_ROOM = 10  # passages a plan may add to evidence the Analyst already filled
CRITIC_MAX_TOKENS = 2048  # of a verdict or a plan: stops a reply that never closes its JSON
BM25_K1, BM25_B = 1.2, 0.75  # standard BM25 parameters
BM25_AVG_LEN = 279  # mean BM25 tokens per child chunk, measured on the 9-document test corpus
RERANK_MAX_TOKENS = 512  # question + child chunk (children are at most 400 tokens)
RERANK_BATCH = 8
MAX_ROUNDS = 2  # drafts per question: the first and one retry (SAD Table 9.1)
CONTEXT_HEADER_TOKENS = 40  # R2 header limit (SAD Table 6.3)
ANSWER_ROOM = 4096  # tokens of an Ollama context kept for the prompt's rules, the question and the answer
NO_KEY = "EMPTY"  # a local OpenAI-compatible server (vLLM) takes any API key


def build_ingestor(s: Settings = default_settings) -> Ingestor:
    tokenizer = _tokenizer(s.tokenizer_name)
    if s.chunking == "fixed":
        chunker = partial(split_pages_fixed, tokenizer=tokenizer, chunk_size=s.chunk_size, overlap=s.chunk_overlap)
    else:
        chunker = partial(split_structured, tokenizer=tokenizer, child_min=s.child_min_tokens,
                          child_max=s.child_max_tokens, parent_max=s.parent_max_tokens,
                          fallback_max=FALLBACK_CHUNK_TOKENS)
    header = None
    if s.contextual_headers:
        header = partial(context_header, max_tokens=CONTEXT_HEADER_TOKENS,
                         count_tokens=lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids))
    return Ingestor(
        files_dir=s.data_dir / "files",
        chunker=chunker,
        embedder=_embedder(s),
        store=_vector_store(s),
        registry=build_registry(s),
        sparse_encoder=sparse_encoder(s),
        context_header=header,
        parse_workers=s.parse_workers,
        embed_batch_size=s.embed_batch_size,
    )


def build_registry(s: Settings = default_settings) -> DocumentRegistry:
    """The documents indexed in the configured collection."""
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return DocumentRegistry(s.data_dir / "vtagent.db", s.collection)


def build_pipeline(s: Settings = default_settings, tenant_id: str | None = None) -> RAGPipeline:
    assembler = None
    if s.chunking == "structured":
        assembler = partial(assemble, budget=s.context_budget_tokens, count_tokens=_token_counter(s))
    return RAGPipeline(_retriever(s, s.top_k, assembler, CANDIDATES, tenant_id), _llm(s), timeout_s=s.llm_timeout_s,
                       system_prompt=SYSTEM_PROMPTS[s.prompt])


def build_analyst(s: Settings = default_settings, tenant_id: str | None = None) -> Analyst:
    from core.agent.analyst.graph import Analyst, AnalystConfig
    from core.agent.analyst.prompts import CHOICE_PROMPT, PICK_PROMPT, SCOPE_PROMPT, Choice, Picked, Scope

    _check_context(s, s.analyst_whole_tokens + s.analyst_budget_tokens, "VTAGENT_ANALYST_WHOLE_TOKENS")
    llm = _llm(s)
    sorter = llm.with_structured_output(Scope, method="json_schema")
    chooser = llm.with_structured_output(Choice, method="json_schema")
    picker = llm.with_structured_output(Picked, method="json_schema")

    def sort(question: str) -> Scope:
        return sorter.invoke([("system", SCOPE_PROMPT), ("human", question)])

    def choose(question: str, passages: str, documents: str) -> Choice:
        return chooser.invoke([("system", CHOICE_PROMPT),
                               ("human", f"Passages:\n\n{passages}\n\nDocuments:\n\n{documents}\n\nQuestion: {question}")])

    def pick(question: str, passages: str) -> Picked:
        return picker.invoke([("system", PICK_PROMPT), ("human", f"{passages}\n\nQuestion: {question}")])

    return Analyst(
        rag=build_pipeline(s, tenant_id),
        search=_retriever(s, ANALYST_POOL, None, ANALYST_POOL, tenant_id),
        inside=_retriever(s, s.analyst_passages, None, ANALYST_INSIDE, tenant_id),
        skim=_retriever(s.model_copy(update={"rerank": False}), s.analyst_sweep_passages, None,
                        s.analyst_sweep_passages, tenant_id),
        store=_vector_store(s, tenant_id),
        sort=sort,
        choose=choose,
        pick=pick,
        count_tokens=_token_counter(s),
        config=AnalystConfig(
            top_k=s.top_k, top_k_budget_tokens=s.context_budget_tokens, documents=s.analyst_documents,
            excerpts=ANALYST_EXCERPTS, excerpt_chars=ANALYST_EXCERPT_CHARS, whole_tokens=s.analyst_whole_tokens,
            passages=s.analyst_passages, budget_tokens=s.analyst_budget_tokens,
            sweep_documents=s.analyst_sweep_documents, sweep_keep=ANALYST_SWEEP_KEEP, parallel=s.analyst_parallel),
    )


def build_critic(s: Settings = default_settings, tenant_id: str | None = None) -> Critic:
    """The critic over plain RAG's passages or, with the Analyst on, over the evidence that gathers."""
    from core.agent.critic.graph import Critic, CriticConfig
    from core.agent.critic.prompts import CRITIC_PROMPT, EXTRACT_PROMPT, PLANNER_PROMPT, Plan, Verdict

    passage_tokens = s.context_budget_tokens // s.top_k  # a passage found later gets the room one of the first has
    _check_context(s, s.critic_store * passage_tokens, "VTAGENT_CRITIC_STORE")
    rag = build_pipeline(s, tenant_id)
    judge = _llm(s, max_tokens=CRITIC_MAX_TOKENS)
    return Critic(
        rag=rag,
        gather=build_analyst(s, tenant_id).gather if s.analyst else rag.retriever.retrieve,
        search=_retriever(s, s.critic_step_top_k, None, CANDIDATES, tenant_id),
        rerank=_reranker(s, s.critic_keep),
        check=_structured(judge, Verdict, CRITIC_PROMPT),
        plan=_structured(judge, Plan, PLANNER_PROMPT),
        extract=lambda passages: judge.invoke([("system", EXTRACT_PROMPT), ("human", passages)]).text,
        count_tokens=_token_counter(s),
        config=CriticConfig(max_steps=s.critic_max_steps, store=s.critic_store,
                            room=CRITIC_ROOM, passage_tokens=passage_tokens),
    )


def build_query_graph(s: Settings = default_settings, tenant_id: str | None = None) -> QueryGraph:
    """The multi-agent graph; its stub coordinator and validator keep the answers of the agent it runs:
    the critic, the Analyst or the RAG pipeline. With ``tenant_id``, every search sees that tenant's documents only."""
    agent = (build_critic(s, tenant_id) if s.critic else build_analyst(s, tenant_id) if s.analyst
             else build_pipeline(s, tenant_id))
    return QueryGraph(agent, max_rounds=MAX_ROUNDS)


def _check_context(s: Settings, evidence: int, setting: str) -> None:
    """Ollama cuts longer prompts silently."""
    if s.model_server == "ollama" and s.llm_num_ctx < evidence + ANSWER_ROOM:
        raise ValueError(f"the agent reads up to {evidence} tokens: set VTAGENT_LLM_NUM_CTX to at least "
                         f"{evidence + ANSWER_ROOM}, or lower {setting}")


def _structured(llm: BaseChatModel, schema: type[Reply], prompt: str) -> Callable[[str], Reply | None]:
    """Asks for ``schema``; None when the reply is cut off at its length limit or does not follow it."""
    from openai import LengthFinishReasonError

    model = llm.with_structured_output(schema, method="json_schema")

    def ask(text: str) -> Reply | None:
        try:
            return model.invoke([("system", prompt), ("human", text)])
        except (ValueError, LengthFinishReasonError) as e:  # ValueError: pydantic's and LangChain's parsing errors
            log.warning("unreadable %s: %s", schema.__name__, str(e)[:200])
            return None

    return ask


def _retriever(s: Settings, top_k: int, assembler, candidates: int, tenant_id: str | None = None) -> Retriever:
    return Retriever(_embedder(s), _vector_store(s, tenant_id), top_k, assemble=assembler, sparse_encoder=sparse_encoder(s),
                     rerank=_reranker(s, top_k) if s.rerank else None, candidates=candidates)


def _token_counter(s: Settings):
    tokenizer = _tokenizer(s.tokenizer_name)  # bge-m3's, close enough to the LLM's for a budget
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)


def sparse_encoder(s: Settings) -> SparseEncoder | None:
    """The configured sparse encoder for hybrid search, or None for dense search only."""
    if s.sparse == "bm25":
        return BM25Encoder(BM25_K1, BM25_B, BM25_AVG_LEN, normalize=s.normalize_numbers)
    if s.sparse == "bge-m3":
        return BgeM3SparseEncoder.load(s.bge_m3_precision)
    return None


def _reranker(s: Settings, keep: int) -> Reranker:
    return Reranker(_cross_encoder(s.reranker_repo, s.reranker_file, s.rerank_device), keep=keep,
                    threshold=s.rerank_threshold)


@cache
def _cross_encoder(repo: str, file: str, device: str) -> Score:
    """One copy of the model in memory, shared by the retrievers of every agent."""
    from huggingface_hub import hf_hub_download

    model = hf_hub_download(repo, file)  # downloaded once, then cached
    tokenizer = hf_hub_download(repo, "tokenizer.json")
    return onnx_cross_encoder(model, tokenizer, max_length=RERANK_MAX_TOKENS, batch_size=RERANK_BATCH, device=device)


def _tokenizer(name: str) -> Tokenizer:
    from tokenizers import Tokenizer

    return Tokenizer.from_pretrained(name)


def _llm(s: Settings, max_tokens: int | None = None) -> BaseChatModel:
    """The answer model; thinking is switched per request, so one server serves both settings.
    Without thinking it decodes greedily; with thinking it samples as the model's authors advise."""
    sampling = ({"temperature": s.llm_thinking_temperature, "top_p": s.llm_thinking_top_p}
                if s.llm_thinking else {"temperature": s.llm_temperature})
    top_k = {"top_k": s.llm_thinking_top_k} if s.llm_thinking else {}
    if s.model_server == "openai":
        budget = ({"thinking_token_budget": s.llm_thinking_budget}
                  if s.llm_thinking and s.llm_thinking_budget is not None else {})
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=s.llm_model,
            base_url=s.llm_base_url,
            api_key=NO_KEY,
            **sampling,
            max_tokens=max_tokens,
            presence_penalty=s.llm_thinking_presence_penalty if s.llm_thinking else None,
            stream_usage=True,  # token counts arrive in the last streamed chunk
            # Qwen's chat template switch; vLLM's reasoning parser keeps the thinking out of the answer
            extra_body={"chat_template_kwargs": {"enable_thinking": s.llm_thinking}, **top_k, **budget},
        )
    from langchain.chat_models import init_chat_model

    return init_chat_model(
        s.llm_model,
        model_provider="ollama",
        base_url=s.ollama_base_url,
        **sampling,
        **top_k,
        num_ctx=s.llm_num_ctx,
        num_predict=max_tokens,
        reasoning=s.llm_thinking,  # Ollama keeps the thinking out of the answer text
    )


def _embedder(s: Settings) -> Embeddings:
    if s.model_server == "openai":
        from langchain_openai import OpenAIEmbeddings

        # check_embedding_ctx_length=False sends text, not OpenAI tiktoken ids the server cannot read
        return OpenAIEmbeddings(model=s.embedding_model, base_url=s.embedding_base_url, api_key=NO_KEY,
                                check_embedding_ctx_length=False)
    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(model=s.embedding_model, base_url=s.ollama_base_url)


def vector_store(s: Settings = default_settings) -> VectorStore:
    """The configured collection, every tenant's chunks: for the services, which write and delete them by tenant."""
    return _vector_store(s)


def _vector_store(s: Settings, tenant_id: str | None = None) -> VectorStore:
    s.data_dir.mkdir(parents=True, exist_ok=True)
    sparse_idf = {"none": None, "bm25": True, "bge-m3": False}[s.sparse]  # bge-m3 weights are learned
    return VectorStore(_qdrant(s.qdrant_url, str(s.data_dir / "qdrant")), s.collection, sparse_idf=sparse_idf,
                       contextual_headers=s.contextual_headers, tenant_id=tenant_id)


@cache
def _qdrant(url: str | None, path: str) -> QdrantClient:
    """One client per location: embedded Qdrant locks its folder to a single client."""
    from qdrant_client import QdrantClient

    client = QdrantClient(url=url) if url else QdrantClient(path=path)
    atexit.register(client.close)  # closing during interpreter teardown raises
    return client
