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
    collection: str = "vtagent_docs"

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
    llm_thinking: bool = False  # the model reasons before it answers: slower, aimed at accuracy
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

    # Chunking: "fixed" = windows of chunk_size tokens per page; "structured" = parent–child chunks
    # along the document's outline: Chương / Điều / Khoản / Điểm, numbered or markdown headings
    chunking: Literal["fixed", "structured"] = "fixed"
    contextual_headers: bool = False  # chunks embedded with document title and section (needs its own collection)
    chunk_size: int = 400  # tokens (fixed)
    chunk_overlap: int = 50  # tokens (fixed)
    child_min_tokens: int = 80  # structured: smaller children merge with the next
    child_max_tokens: int = 400  # structured: larger children are split
    parent_max_tokens: int = 1200  # structured: longer articles are split into several parents
    context_budget_tokens: int = 2500  # structured: evidence in the answer prompt

    # Retrieval. A sparse type needs its own collection (VTAGENT_COLLECTION).
    top_k: int = 5
    sparse: Literal["none", "bm25", "bge-m3"] = "none"  # hybrid search: BM25 or bge-m3 sparse weights
    normalize_numbers: bool = False  # bm25 only: "160 triệu" and "160.000.000" become one token
    bge_m3_precision: Literal["int8", "fp32"] = "int8"  # bge-m3 sparse model; int8 fits the RAM budget
    rerank: bool = False  # cross-encoder reranks the candidates down to top_k
    reranker_repo: str = "onnx-community/bge-reranker-v2-m3-ONNX"
    reranker_file: str = "onnx/model_int8.onnx"  # ONNX int8 on the CPU; onnx/model_fp16.onnx on a GPU
    rerank_device: Literal["cpu", "cuda"] = "cpu"  # cuda needs onnxruntime-gpu in place of onnxruntime
    rerank_threshold: float | None = None  # None: keep top_k; set after calibrating on the eval sets

    # Critic agent: checks the answer against its passages and repairs it once (core/agent/critic/). Numbers as in Tessera.
    critic: bool = False
    critic_keep: int = 8  # passages a rewrite without new searches reads, besides those the critic asks for
    critic_step_top_k: int = 5  # passages each search of a plan keeps
    critic_max_steps: int = 6  # of a plan
    critic_store: int = 30  # passages an answer is rewritten from after a plan, at most

    # Analyst agent: reads whole documents or sweeps the archive when the question needs it. With the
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
    # Disk for original files (each kept version counts; the index takes about as much again). Signing up is open, so
    # the whole server has a ceiling too.
    max_storage_mb_per_organisation: int = 500
    max_storage_mb_total: int = 10240
    # Abuse limits. Failed sign-ins lock an email for a while, and a client address after more of them (many people
    # can share one address). Questions take the GPU for minutes, so each person has a few running at once at most.
    signin_max_failures: int = 5
    signin_max_failures_per_address: int = 20
    signin_lock_minutes: int = 7
    max_questions_per_user: int = 2  # running at once
    # All users together; more are refused at once instead of queueing. Measured on one 48 GB GPU with the 27B: a
    # question is as fast with 8 running as with 4, and about 3× slower with 16.
    max_questions_running: int = 8
    # A conversation not used for this long goes to the trash (pinned ones never do), and one in the trash this long
    # is deleted for good.
    conversation_trash_after_days: int = 30
    conversation_purge_after_days: int = 30
    worker_poll_s: float = 2.0  # how often an idle worker looks for a queued file
    worker_threads: int = 3  # files indexed at once by the one worker process
    # Sign-in with Google (OpenID Connect). Unset: only accounts with a password. The client is created in
    # Google Cloud Console with the redirect URI {public_base_url}/api/v1/auth/google/callback.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None


JUDGE_SETTINGS = {"judge_base_url", "judge_api_key"}  # do not affect generated answers
SERVICE_SETTINGS = {"database_url", "blob_root", "public_base_url", "session_ttl_hours", "allow_signup", "max_upload_mb",
                    "max_storage_mb_per_organisation", "max_storage_mb_total", "signin_max_failures", "signin_max_failures_per_address", "signin_lock_minutes",
                    "max_questions_per_user", "max_questions_running", "conversation_trash_after_days",
                    "conversation_purge_after_days", "worker_poll_s", "worker_threads", "google_client_id",
                    "google_client_secret"}  # nor do these

settings = Settings()
