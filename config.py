"""Application settings, overridable via VTAGENT_* environment variables or .env."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE = Path(__file__).parent / ".env"  # found regardless of the working directory


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VTAGENT_", env_file=ENV_FILE, extra="ignore")

    # Storage
    data_dir: Path = Path("data")
    qdrant_url: str | None = None  # unset: embedded Qdrant under data_dir/qdrant
    collection: str = "vtagent_docs_r0"

    # Models. model_server "ollama": Ollama's own API (the laptop). "openai": any OpenAI-compatible
    # server such as vLLM (the GPU server, deploy/runpod/), the LLM and the embedding model at
    # their own URLs; llm_model and embedding_model are then the names those servers expose.
    # Use 127.0.0.1, not localhost: on Windows, localhost tries IPv6 first and adds ~2 s
    # to every request to a server that listens on IPv4 only (Ollama, Qdrant in Docker).
    model_server: Literal["ollama", "openai"] = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_base_url: str = "http://127.0.0.1:8000/v1"  # model_server = openai
    embedding_base_url: str = "http://127.0.0.1:8002/v1"  # model_server = openai
    llm_model: str = "qwen3.5:9b"
    llm_num_ctx: int = 8192  # Ollama only: its default context silently truncates prompts; vLLM sets it at start
    llm_temperature: float = 0.0  # without thinking
    llm_thinking: bool = False  # the model reasons before it answers: slower, aimed at accuracy (SDD AD-10)
    # Sampling with thinking, as the Qwen3.5 model card recommends for general tasks: greedy
    # decoding makes the thinking repeat until the timeout. presence_penalty: model server only.
    llm_thinking_temperature: float = 1.0
    llm_thinking_top_p: float = 0.95
    llm_thinking_top_k: int = 20
    llm_thinking_presence_penalty: float = 1.5
    llm_thinking_budget: int | None = None  # model server only: thinking tokens before vLLM makes the model answer
    llm_timeout_s: float = 300  # stops an answer stuck in a repetition loop
    prompt: Literal["v1", "v2", "v3"] = "v2"  # answer prompt, core/generation/prompting.py SYSTEM_PROMPTS
    embedding_model: str = "bge-m3"
    tokenizer_name: str = "BAAI/bge-m3"  # must match embedding_model

    # Ingest
    parse_workers: int = 4  # files parsed in parallel processes ahead of embedding (parsing is CPU-bound)
    embed_batch_size: int = 64  # chunks per embedding request (one request for a whole long law timed out)

    # Chunking (SAD Table 6.5): "fixed" = R0, windows of chunk_size tokens per page;
    # "structured" = R1, parent–child chunks along the document's outline: Chương / Điều /
    # Khoản / Điểm, numbered or markdown headings (SAD 6.2)
    chunking: Literal["fixed", "structured"] = "fixed"
    contextual_headers: bool = False  # R2: chunks embedded with document title and section (needs its own collection)
    chunk_size: int = 400  # tokens (fixed)
    chunk_overlap: int = 50  # tokens (fixed)
    child_min_tokens: int = 80  # structured: smaller children merge with the next (SAD Table 6.3)
    child_max_tokens: int = 400  # structured: larger children are split
    parent_max_tokens: int = 1200  # structured: longer articles are split into several parents
    context_budget_tokens: int = 2500  # structured: evidence in the answer prompt (SAD Table 6.4)

    # Retrieval (SAD 6.4–6.6). A sparse type needs its own collection (VTAGENT_COLLECTION).
    top_k: int = 5
    sparse: Literal["none", "bm25", "bge-m3"] = "none"  # hybrid search: R3 = bm25, R3′ = bge-m3
    normalize_numbers: bool = False  # bm25 only: "160 triệu" and "160.000.000" become one token
    bge_m3_precision: Literal["int8", "fp32"] = "int8"  # bge-m3 sparse model; int8 fits the RAM budget
    rerank: bool = False  # R4: cross-encoder reranks the candidates down to top_k
    reranker_repo: str = "onnx-community/bge-reranker-v2-m3-ONNX"
    reranker_file: str = "onnx/model_int8.onnx"  # ONNX int8 on the CPU (SAD 6.6); onnx/model_fp16.onnx on a GPU
    rerank_device: Literal["cpu", "cuda"] = "cpu"  # cuda needs onnxruntime-gpu in place of onnxruntime
    rerank_threshold: float | None = None  # None: keep top_k; set after calibrating on the eval sets

    # Critic agent: checks the answer against its passages and repairs it once (core/agent/critic/). Numbers as in Tessera.
    critic: bool = False
    critic_keep: int = 8  # passages a rewrite without new searches reads, besides those the critic asks for
    critic_step_top_k: int = 5  # passages each search of a plan keeps
    critic_max_steps: int = 6  # of a plan
    critic_store: int = 30  # passages an answer is rewritten from after a plan, at most

    # Analyst agent (SDD 6.4): reads whole documents or sweeps the archive when the question needs it. With the
    # critic on, it gathers what the first draft is written from.
    analyst: bool = False
    analyst_documents: int = 10  # listed for the model, which names those to read closely
    analyst_whole_tokens: int = 16000  # documents are read whole, best first, while they fit in this
    analyst_passages: int = 15  # passages read of the documents that do not
    analyst_budget_tokens: int = 5000  # context size for those passages
    analyst_sweep_documents: int = 20  # asked one by one when the answer may lie anywhere in the archive
    analyst_sweep_passages: int = 8  # shown of each of them, besides its opening
    analyst_parallel: int = 8  # model calls at once in a sweep: what the server runs together

    # LLM judge of the eval's RAGAS metrics (any OpenAI-compatible API). Used only by
    # tests/eval/score.py; the judge model is chosen in tests/eval/score.toml.
    judge_base_url: str = "https://openrouter.ai/api/v1"
    judge_api_key: SecretStr | None = None  # secret: set it in .env, which is git-ignored

    # Service: the API (main_api.py) and the ingest worker (main_worker.py). The CLI and the evals do not use them.
    database_url: SecretStr | None = None  # postgresql://user:password@host:5432/db; secret, as it holds a password
    blob_root: Path = Path("data/blobs")  # original files, {tenant}/source/{sha256}
    public_base_url: str = "http://127.0.0.1:8080"  # where users open the service; Google sends them back here
    session_ttl_hours: int = 12
    allow_signup: bool = True  # anyone may create an account with an organisation of its own; false: invitations only
    max_upload_mb: int = 50
    worker_poll_s: float = 2.0  # how often an idle worker looks for a queued file
    # Sign-in with Google (OpenID Connect). Unset: only accounts with a password. The client is created in
    # Google Cloud Console with the redirect URI {public_base_url}/api/v1/auth/google/callback.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None


JUDGE_SETTINGS = {"judge_base_url", "judge_api_key"}  # do not affect generated answers
SERVICE_SETTINGS = {"database_url", "blob_root", "public_base_url", "session_ttl_hours", "allow_signup", "max_upload_mb",
                    "worker_poll_s", "google_client_id", "google_client_secret"}  # nor do these

settings = Settings()
