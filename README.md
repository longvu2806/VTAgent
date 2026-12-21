# VTAgent

VTAgent answers questions about **confidential Vietnamese documents**, mainly contracts and legal texts,
**without sending a word of them outside the machine** it runs on. Each answer cites the passages it rests on
(`[S1]`, `[S2]`, …), so every sentence can be checked against the source.

It is a multi-agent system built on Advanced RAG:

- Retrieval uses outline-aware chunking, contextual headers, hybrid dense + BM25 search and cross-encoder
  reranking.
- An **Analyst** agent decides how much of the archive a question needs.
- A **critic** agent checks the draft answer and repairs it once.

VTAgent comes in two forms:

- **CLI**: for one user, with no database. The evaluations run through it.
- **Service**: an HTTP API with a web UI that serves several organisations from one machine. It handles
  sign-in, document versions and an ingest queue.

Both run on a laptop with Ollama, and on a GPU server with vLLM.

The design is in `doc/VTAgent_SAD_v1_0.docx`, and the diagrams are in `doc/design/`.

---

## Quickstart (laptop, CLI)

```bash
ollama pull qwen3.5:9b && ollama pull bge-m3      # Ollama app running
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
python main.py ingest contract.docx appendix.pdf
python main.py ask "Mức phạt chậm giao hàng là bao nhiêu?"
```

This runs the R0 baseline: fixed chunks, dense search and top-5 passages. Qdrant runs embedded under
`data/qdrant`. For the full system, see [Retrieval configurations](#retrieval-configurations) and
[Agents](#agents). To serve several users, see [Running the service](#running-the-service-on-a-laptop).

---

## Architecture

The layers depend inward only. The question-answering engine never imports sign-in, tenants or HTTP.

| Layer | Directory | Role |
|---|---|---|
| Engine | `core/` | Parsing, chunking, the vector index, retrieval, generation and the agents. Config-free, except `core/agent_factory.py`. |
| Application | `services/` | Tenants, sign-in, document versions, original files, the ingest queue and conversations, stored in PostgreSQL. Config-free, except `service_factory.py`. |
| Transport | `api/`, `web/` | FastAPI under `/api/v1`, with answers streamed over SSE, and the React web UI. |
| Entry points | `main.py`, `main_api.py`, `main_worker.py`, `tests/eval/` | The CLI, the API server, the ingest worker and the evaluation. |
| Cross-cutting | `config.py`, `observability.py` | One pydantic-settings `Settings` class (`VTAGENT_*`), and logging. |

```
core/
  models.py               shared data types (Chunk, Answer, …)
  agent_factory.py        settings → components; the only config-aware module in core/
  ingestion/              file → chunks → vectors
    ingestor.py           parse, chunk, embed, store; skips files already indexed
    parsing.py            PDF (pdfplumber) and DOCX → pages of text, without running headers
    metadata.py           document title, number and date
    chunkers/             base.py · fixed.py (R0) · structured.py (R1) · headers.py (R2)
  retrieval/              question → passages
    retriever.py          dense / hybrid search, reranking, parent expansion
    sparse.py             BM25 and bge-m3 sparse encoders
    rerank.py             cross-encoder (bge-reranker-v2-m3, ONNX)
    context.py            passages → the numbered sources of the prompt, within a token budget
  generation/             passages → answer
    pipeline.py           plain RAG: retrieve, then answer with [S#] citations
    prompting.py          answer prompts v1–v3, citation handling
  storage/
    vector_store.py       Qdrant collection; every search is filtered by tenant
    registry.py           documents indexed by the CLI (SQLite)
  agent/                  LangGraph agents: graph.py · state.py · steps.py · prompts.py
    query/                routes a question to the configured agent
    analyst/              detail · read a few documents closely · sweep the archive
    critic/               draft → check → pass, narrow, or plan new searches → rewrite
services/
  db.py, migrations/      PostgreSQL pool; the schema is migrated at startup
  tenancy/ auth/          organisations, members, password (argon2id) and Google sign-in, sessions
  documents/ storage/     documents and their versions; original files on disk
  jobs/                   ingest queue (FOR UPDATE SKIP LOCKED) and the worker loop
  chat/                   conversations, turns, citations; stage progress for the stream
api/                      app.py, deps.py, schemas.py, stream.py, routers/v1/
web/                      React 19 + TanStack Router/Query + Tailwind; built into web/dist
```

### Three stores

| What | Where | Key |
|---|---|---|
| Original files | a folder on disk (`VTAGENT_BLOB_ROOT`) | `{tenant}/source/{sha256}{suffix}`: deleting a tenant deletes one folder |
| Chunks and vectors | Qdrant, one collection per configuration | each point carries `tenant_id`, and every search is filtered by it |
| Everything else | PostgreSQL | tenants, users, sessions, documents and versions, the ingest queue, conversations |

Uploading a file to an existing document adds a **version**. Once the new version is indexed, it replaces
the old one in search. The old file and its record stay.

---

## Design principles

- **Nothing leaves the machine.** The models run locally (Ollama or vLLM). The only online call is the
  evaluation judge, which sees public or synthetic documents only and never runs in the system itself.
- **Accuracy first.** Latency is measured (p50/p95) but has no ceiling. One LLM call may last at most
  300 s, which stops repetition loops.
- **One change, one measurement.** Each retrieval step is a setting. Each ablation configuration (R0–R5)
  is reproducible from settings alone, and gets its own Qdrant collection.
- **Building blocks are config-free.** `core/` and `services/` take plain arguments or `*Config`
  dataclasses. Only the two factories and the entry points read `settings`.
- **Agents are graphs.** Each agent is a LangGraph `StateGraph` whose nodes are methods. What a node
  computes lives in `steps.py` and is tested without a model. Prompts live in `prompts.py`.
- **General across document types.** Chunking follows any outline: Phần / Chương / Điều / Khoản / Điểm in
  legal texts, and numbered or markdown headings elsewhere. No rule is written for one document or one
  test question.
- **Tenants are isolated at every query.** Each `services/` query filters by `tenant_id`, and each vector
  search goes through `VectorStore.for_tenant`.

---

## Retrieval configurations

These are the ablation steps of SAD Table 6.5. Each one is set in `.env`.

| Id | Change | Settings |
|---|---|---|
| R0 | Fixed 400-token chunks, dense search, top-5 | `VTAGENT_CHUNKING=fixed` |
| R1 | Parent–child chunks along the outline | `VTAGENT_CHUNKING=structured` |
| R2 | Contextual headers (document title + heading path), embedded with each chunk | `VTAGENT_CONTEXTUAL_HEADERS=true` |
| R3 | BM25 sparse vectors, fused with dense by RRF (40 + 40 candidates) | `VTAGENT_SPARSE=bm25` (R3′: `bge-m3`) |
| R4 | Cross-encoder reranking, 40 → top-k | `VTAGENT_RERANK=true` |
| R5 | Claim checking and a second retrieval round | `VTAGENT_CRITIC=true` (see [Agents](#agents)) |

- **Collections:** chunking, headers and the sparse type change the index. Give each combination its own
  `VTAGENT_COLLECTION`, for example `vtagent_docs_r3_headers`, and ingest again. A collection built for
  another configuration is refused with an error, instead of returning wrong results. Reranking and the
  agents work at question time, so they reuse the collection.
- **First use downloads models:**
  - R4 downloads the reranker `onnx-community/bge-reranker-v2-m3-ONNX` int8 (571 MB).
  - R3′ downloads the bge-m3 sparse model (about 600 MB).

  Both run on the CPU with onnxruntime. Afterwards, set `HF_HUB_OFFLINE=1` and `BGE_M3_LITE_OFFLINE=1`.
- **Answer prompt:** `VTAGENT_PROMPT=v2` is the default (`core/generation/prompting.py`).

### Chunkers

| Function | File | Method |
|---|---|---|
| `Piece` | `core/ingestion/chunkers/base.py` | What every chunker returns: text, page, section path, parent |
| `split_pages_fixed` | `core/ingestion/chunkers/fixed.py` | Fixed token windows (R0) |
| `split_structured` | `core/ingestion/chunkers/structured.py` | Parents and children along the document's outline (R1). Recognises legal articles, clauses and points, and numbered and markdown headings. Falls back to 300-token windows when no structure is found |
| `context_header` | `core/ingestion/chunkers/headers.py` | The R2 header `[document › Chương … › Điều … › Khoản …]`, trimmed to a token limit while keeping every number |

---

## Agents

`VTAGENT_CRITIC` and `VTAGENT_ANALYST` choose the graph. `core/agent/query/graph.py` routes each question
to that graph.

| Settings | What answers |
|---|---|
| neither | Plain RAG: the top-k passages, one answer |
| `VTAGENT_ANALYST=true` | The Analyst sorts the question into one of three kinds. A **detail** is answered from the top-k passages. A question about **a few documents** gets those documents read closely, whole when they fit. A question about **the whole archive** gets a sweep over many documents, with the relevant passages of each |
| `VTAGENT_CRITIC=true` | The critic writes a draft and checks it against the sources. It then passes the draft, **narrows** the passages to the ones that matter, or **plans new searches** for missing parts. After a repair it rewrites the answer once. If the rewrite times out, the first draft is kept |
| both | The critic works over the evidence the Analyst gathered. This is the configuration chosen for the thesis |

---

## Running on a laptop

Reference machine: Ryzen 7 8845HS with a Radeon 780M iGPU and 32 GB RAM. All commands run from the
repository root, with the virtual environment active.

### Prerequisites

1. **Ollama:** install the app, then pull the models. Enable the iGPU and an 8k context, and restart Ollama
   afterwards.

   ```bash
   ollama pull qwen3.5:9b
   ollama pull bge-m3
   setx OLLAMA_IGPU_ENABLE 1
   setx OLLAMA_CONTEXT_LENGTH 8192
   ```

2. **Python 3.11+:** create the environment.

   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Settings:** copy `.env.example` to `.env`. It lists every setting with its default. Each entry point
   logs the effective settings when it starts.

4. **Offline from then on:** the first run downloads the bge-m3 tokenizer. Afterwards, set
   `HF_HUB_OFFLINE=1`.

To run the full system on the laptop (R4 + R2, critic + Analyst, 10 passages), put this in `.env`:

```bash
VTAGENT_CHUNKING=structured
VTAGENT_CONTEXTUAL_HEADERS=true
VTAGENT_SPARSE=bm25
VTAGENT_RERANK=true
VTAGENT_TOP_K=10
VTAGENT_CONTEXT_BUDGET_TOKENS=5000
VTAGENT_CRITIC=true
VTAGENT_ANALYST=true
VTAGENT_COLLECTION=vtagent_docs_full
```

### The CLI

```bash
python main.py ingest contract.docx appendix.pdf
python main.py ingest (Get-ChildItem docs\*.pdf, docs\*.docx).FullName   # a folder, in PowerShell
python main.py ask "Mức phạt chậm giao hàng là bao nhiêu?"
```

- **Ingesting:**
  - Accepts PDF and DOCX files with a text layer. A scanned PDF or another format is rejected with the
    reason, and the other files are still ingested.
  - Re-ingesting a file that is already indexed skips it.
  - Data goes to `data/`: `data/files/` holds copies of the originals, `data/qdrant/` the index, and
    `data/vtagent.db` the registry.
  - To start over, delete `data/`.
- **Answers:**
  - Each sentence ends with a source label, and a table maps every label to its file, page and text.
  - When the documents do not hold the answer, the reply is exactly *"Không tìm thấy thông tin này trong
    tài liệu đã nạp."*
  - Each `ask` is independent.

### Running the service on a laptop

The service needs a **Qdrant server**, because the API and the worker share it. It also needs a
**PostgreSQL** database. Ollama stays on the host.

1. **Qdrant**, with Docker:

   ```bash
   docker run -d --name vtagent-qdrant -p 127.0.0.1:6333:6333 -v vtagent-qdrant:/qdrant/storage qdrant/qdrant:v1.19.0
   ```

2. **PostgreSQL:** use any local server (version 15 or later) with a role and an empty database. The
   schema is created when the API or the worker starts.

   ```sql
   CREATE ROLE vtagent LOGIN PASSWORD 'choose-one';
   CREATE DATABASE vtagent OWNER vtagent;
   ```

3. **Settings** in `.env`, on top of the configuration above:

   ```bash
   VTAGENT_QDRANT_URL=http://127.0.0.1:6333
   VTAGENT_DATABASE_URL=postgresql://vtagent:choose-one@127.0.0.1:5432/vtagent
   VTAGENT_COLLECTION=vtagent_service          # never the collection the CLI and the evals use
   # VTAGENT_BLOB_ROOT=data/blobs               # original files
   # VTAGENT_ALLOW_SIGNUP=false                 # only the people an administrator adds
   # VTAGENT_GOOGLE_CLIENT_ID=… / VTAGENT_GOOGLE_CLIENT_SECRET=…   # Google sign-in; redirect URI
   #   {VTAGENT_PUBLIC_BASE_URL}/api/v1/auth/google/callback
   ```

4. **Build the web UI** once, with Node 22+ and pnpm. The API serves `web/dist` at `/`.

   ```bash
   cd web && pnpm install && pnpm build && cd ..
   ```

5. **Start** the API and the worker, in two terminals:

   ```bash
   python main_api.py serve --port 8080
   python main_worker.py
   ```

6. Open **http://127.0.0.1:8080**. You can start in either of two ways:
   - Sign up at `/signup`, which creates an account with an organisation of its own.
   - Create an organisation from the command line:

     ```bash
     python main_api.py create-tenant vinh-tam "Vĩnh Tâm" admin@vinhtam.vn   # asks for the admin's password
     ```

   Then upload files under **Tài liệu**. The worker indexes them, and their status changes to "Sẵn sàng".
   Ask questions in a new chat. While the agents work, the answer streams the stage they are at, and
   each citation opens its passage beside the answer.

**Developing the UI:** run `cd web && pnpm dev`, which starts a dev server on http://127.0.0.1:5173 and
forwards `/api` to port 8080.

**API:** every route is under `/api/v1`, and the schema is at `/openapi.json`.

| Area | Routes |
|---|---|
| Sign-in | `auth/login`, `auth/signup`, `auth/logout`, `auth/me`, `auth/tenant`, `auth/password`, `auth/google/start` |
| Administration | `admin/members`, `admin/organisation` |
| Documents | `documents` (upload with `file`, and `document_id` for a new version), `documents/{id}`, `versions/{id}/file`, `jobs` |
| Questions | `ask`, `conversations`, `conversations/{id}/turns` (SSE), `passages/{chunk_id}` |

Sessions are HttpOnly cookies, or `Authorization: Bearer <token>` for scripts.

### With Docker Compose

`docker-compose.yml` runs Qdrant, PostgreSQL, the API (with the web UI) and the worker. The models come
from Ollama on the host. Only the API is published, on 127.0.0.1 unless `API_BIND` says otherwise.

```bash
# .env: POSTGRES_PASSWORD (letters and digits), plus the VTAGENT_* configuration
docker compose up -d --build
docker compose run --rm api python main_api.py create-tenant vinh-tam "Vĩnh Tâm" admin@vinhtam.vn
docker compose logs -f worker
```

**On a GPU server** (NVIDIA Container Toolkit), `docker-compose.gpu.yml` adds two things:

- vLLM, serving Qwen3.6-27B FP8 and bge-m3.
- The settings of the measured configuration, with the reranker on CUDA.

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

The first start downloads about 55 GB of models into the `hf-cache` volume. Afterwards, set
`HF_HUB_OFFLINE=1`.

---

## Tests

```bash
python -m pytest                                    # offline: fake models, in-memory Qdrant
TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/postgres python -m pytest   # with the service tests
cd web && pnpm typecheck && pnpm test               # web UI
```

The service tests (`tests/unit/test_service_*.py` and `test_api.py`) create and drop their own databases on
the server that `TEST_DATABASE_URL` names. Without that variable, they are skipped.

## Evaluation

Evaluation runs in two phases. Answers are generated once, then scored as often as needed. The metrics are
specified in [tests/eval/METRICS.md](tests/eval/METRICS.md).

```bash
# Phase 1: answer every question (needs Ollama and Qdrant). Rerun the same command to resume.
python -m tests.eval.generate data/test/luat_gtdb_2008_eval100.csv --name r4_dev --limit 10

# Phase 2: score and write report_<time>.md and scores_<time>.csv
python -m tests.eval.score data/eval_runs/r4_dev --skip ragas            # code metrics: free, offline
python -m tests.eval.score data/eval_runs/r4_dev                         # + RAGAS with an LLM judge
```

- **Datasets:** each dataset is a CSV whose columns are documented in `tests/eval/dataset.py`. The documents
  named in its `doc` column are ingested before the first question. The test sets stay unused until the
  configuration is final.
- **Run output:** `data/eval_runs/<name>/` holds the answers, citations, the passages as the model read them
  (`S1`…), the retrieved chunks (`hit_1`…), latency per stage and token counts. Each run records its
  effective settings, so one run never mixes two configurations.
- **The judge:** the RAGAS metrics use a judge behind an OpenAI-compatible API (DeepSeek or OpenRouter),
  plus bge-m3 on Ollama.
  - Set `VTAGENT_JUDGE_BASE_URL` and `VTAGENT_JUDGE_API_KEY` in `.env`, which is git-ignored.
  - Choose the judge model in `tests/eval/score.toml`.
  - Verdicts are cached in the run directory, so scoring again is free.

## Benchmark on a rented GPU (RunPod)

Benchmarks run on a rented RTX A5000 (24 GB), standing in for a company's own server, through vLLM
(`VTAGENT_MODEL_SERVER=openai`). Only public evaluation documents go to the pod. A pod is itself a
container and usually cannot run Docker, so `deploy/runpod/` starts the same servers as processes.

1. Create a pod with the RTX A5000, a PyTorch template with Python 3.11+ and a CUDA 12.8+ driver. Attach a
   network volume of about 60 GB at `/workspace`.
2. Clone the repository into `/workspace`, then copy `data/test/` from the laptop. It is not in git.
3. On the pod:

   ```bash
   bash deploy/runpod/setup.sh          # once: vLLM, VTAgent, Qdrant, models (~15–20 min)
   bash deploy/runpod/start.sh          # Qdrant + vLLM (answer model) + vLLM (bge-m3)
   bash deploy/runpod/bench.sh          # the runs, then /workspace/results.tgz
   ```

   To use another model, run `LLM_MODEL=<hf id> bash deploy/runpod/start.sh`. A 27B model needs a
   pre-quantized checkpoint to fit in 24 GB. Logs are in `/workspace/logs/`.
4. Download `results.tgz`, unpack it into `data/`, **stop the pod**, then score each run on the laptop.
