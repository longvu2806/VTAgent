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

The same code runs in two places. Only the model server and a few settings differ:

| | [Personal computer](#1-on-a-personal-computer-ollama) | [Server](#2-on-a-server-vllm--nvidia-gpu) |
|---|---|---|
| For | One person or a small team, development, demos | A company: many users at once, kept running |
| Machine | A laptop or desktop, 32 GB RAM recommended, no GPU needed | Linux with an NVIDIA GPU of 24 GB or more |
| Models served by | Ollama (`qwen3.5:9b`, `bge-m3`) | vLLM (`Qwen3.6-27B` FP8 on 48 GB, `Qwen3.5-9B` on 24 GB; `bge-m3`) |
| How to run | Python, or Docker Compose with Ollama on the host | Docker Compose with the GPU file, or the RunPod scripts |

---

## Quickstart (personal computer, CLI)

```bash
ollama pull qwen3.5:9b && ollama pull bge-m3      # Ollama app running
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
python main.py ingest contract.docx appendix.pdf
python main.py ask "Mức phạt chậm giao hàng là bao nhiêu?"
```

This runs the simplest setup: fixed-size chunks, dense search and the top 5 passages. Qdrant runs embedded under
`data/qdrant`. For the full system, see [Retrieval configurations](#retrieval-configurations) and
[Agents](#agents). To serve several users, see [the service](#the-service-with-its-web-ui).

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
    chunkers/             base.py · fixed.py · structured.py · headers.py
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
- **One change, one measurement.** Each retrieval step is a setting that can be switched on alone. Each
  combination is reproducible from settings alone, and gets its own Qdrant collection.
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

Each retrieval step is switched on in `.env`, one on top of the other:

| Step | What it does | Settings |
|---|---|---|
| Baseline | Fixed 400-token chunks, dense search, top 5 | `VTAGENT_CHUNKING=fixed` |
| Structured chunks | Parent–child chunks along the document's outline | `VTAGENT_CHUNKING=structured` |
| Contextual headers | Document title + heading path, embedded with each chunk | `VTAGENT_CONTEXTUAL_HEADERS=true` |
| Hybrid search | BM25 sparse vectors, fused with dense by RRF (40 + 40 candidates) | `VTAGENT_SPARSE=bm25` (or `bge-m3` sparse weights) |
| Reranking | Cross-encoder reranking, 40 → top-k | `VTAGENT_RERANK=true` |
| Answer checking | The critic checks the draft and may search again | `VTAGENT_CRITIC=true` (see [Agents](#agents)) |

- **Collections:** chunking, headers and the sparse type change the index. Give each combination its own
  `VTAGENT_COLLECTION`, for example `vtagent_docs_hybrid_headers`, and ingest again. A collection built for
  another configuration is refused with an error, instead of returning wrong results. Reranking and the
  agents work at question time, so they reuse the collection.
- **First use downloads models:**
  - Reranking downloads the reranker `onnx-community/bge-reranker-v2-m3-ONNX` int8 (571 MB).
  - `VTAGENT_SPARSE=bge-m3` downloads the bge-m3 sparse model (about 600 MB).

  Both run on the CPU with onnxruntime. Afterwards, set `HF_HUB_OFFLINE=1` and `BGE_M3_LITE_OFFLINE=1`.
- **Answer prompt:** `VTAGENT_PROMPT=v2` is the default (`core/generation/prompting.py`).

### Chunkers

| Function | File | Method |
|---|---|---|
| `Piece` | `core/ingestion/chunkers/base.py` | What every chunker returns: text, page, section path, parent |
| `split_pages_fixed` | `core/ingestion/chunkers/fixed.py` | Fixed token windows |
| `split_structured` | `core/ingestion/chunkers/structured.py` | Parents and children along the document's outline. Recognises legal articles, clauses and points, and numbered and markdown headings. Falls back to 300-token windows when no structure is found |
| `context_header` | `core/ingestion/chunkers/headers.py` | The contextual header `[document › Chương … › Điều … › Khoản …]`, trimmed to a token limit while keeping every number |

---

## Agents

`VTAGENT_CRITIC` and `VTAGENT_ANALYST` choose what answers: `build_agent` in `core/agent_factory.py` builds it,
and every entry point calls its `ask`.

| Settings | What answers |
|---|---|
| neither | Plain RAG: the top-k passages, one answer |
| `VTAGENT_ANALYST=true` | The Analyst sorts the question into one of three kinds. A **detail** is answered from the top-k passages. A question about **a few documents** gets those documents read closely, whole when they fit. A question about **the whole archive** gets a sweep over many documents, with the relevant passages of each |
| `VTAGENT_CRITIC=true` | The critic writes a draft and checks it against the sources. It then passes the draft, **narrows** the passages to the ones that matter, or **plans new searches** for missing parts. After a repair it rewrites the answer once. If the rewrite times out, the first draft is kept |
| both | The critic works over the evidence the Analyst gathered. This is the configuration chosen for the thesis |

---

## 1. On a personal computer (Ollama)

A laptop or desktop on Windows, macOS or Linux. Ollama serves the models on the CPU or a built-in GPU; it was
developed on a Ryzen 7 8845HS with a Radeon 780M iGPU and 32 GB RAM. All commands run from the repository root,
with the virtual environment active (on macOS and Linux: `source .venv/bin/activate`).

### Prerequisites

1. **Ollama:** install the app, then pull the models. On Windows with an AMD iGPU, enable it and an 8k
   context, then restart Ollama.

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

To run the full system (structured chunks, contextual headers, hybrid search, reranking, critic + Analyst,
10 passages), put this in `.env`:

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

### The service, with its web UI

The service needs a **Qdrant server**, because the API and the worker share it. It also needs a
**PostgreSQL** database. Ollama keeps serving the models.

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

Instead of steps 1, 2, 4 and 5 above, Docker can run Qdrant, PostgreSQL, the API (with the web UI) and the worker. The
models still come from Ollama on the computer itself (Docker Desktop reaches it through `host.docker.internal`).

```bash
# .env: POSTGRES_PASSWORD (letters and digits), plus the VTAGENT_* configuration above
docker compose up -d --build
docker compose run --rm api python main_api.py create-tenant vinh-tam "Vĩnh Tâm" admin@vinhtam.vn
docker compose logs -f worker
```

---

## 2. On a server (vLLM + NVIDIA GPU)

On a server, vLLM serves the models on the GPU instead of Ollama, and the reranker runs on the GPU too.
`docker-compose.gpu.yml` adds these to the services of `docker-compose.yml`. It also sets the configuration that
was measured: every retrieval step, critic + Analyst, 10 passages.

| Needs | |
|---|---|
| OS | Linux (Ubuntu 22.04 or 24.04) |
| GPU | NVIDIA, 48 GB for Qwen3.6-27B FP8 (RTX A6000, L40S), or 24 GB for Qwen3.5-9B (RTX A5000, RTX 4090) |
| Software | NVIDIA driver for CUDA 12.8+, Docker Engine with the Compose plugin, NVIDIA Container Toolkit |
| Disk | About 100 GB: 55 GB of models for the 27B, plus the documents and the index |
| Network | Internet only for the first start, to download the images and the models |

### Steps

1. **Check that Docker sees the GPU:**

   ```bash
   docker run --rm --gpus all ubuntu nvidia-smi
   ```

2. **Get the code:**

   ```bash
   git clone https://github.com/longvu2806/VTAgent.git && cd VTAgent
   ```

3. **Write `.env`.** Start from `.env.example`. The model settings are fixed by the compose file; what is left
   is the server's own:

   ```bash
   POSTGRES_PASSWORD=<random letters and digits>
   VTAGENT_PUBLIC_BASE_URL=https://vtagent.example.vn   # the address users open; https turns on Secure cookies
   VTAGENT_ALLOW_SIGNUP=false                           # a company lets in only the people it adds
   # VTAGENT_GOOGLE_CLIENT_ID=… / VTAGENT_GOOGLE_CLIENT_SECRET=…   # optional Google sign-in
   ```

   On a 24 GB card, add the smaller model and its memory shares:

   ```bash
   LLM_MODEL=Qwen/Qwen3.5-9B
   LLM_MEMORY=0.70
   MAX_LEN=16384
   MAX_SEQS=32
   ```

4. **Start.** The first start downloads the images and the models, which takes a while. The vLLM servers start
   one after the other, and the API waits for them.

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml ps        # wait until all are healthy
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs -f vllm-llm
   ```

5. **Check:**
   - `curl http://127.0.0.1:8080/api/v1/auth/providers` answers.
   - `nvidia-smi` shows the two vLLM processes.

6. **Create the first organisation and its administrator:**

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm api \
     python main_api.py create-tenant vinh-tam "Vĩnh Tâm" admin@vinhtam.vn
   ```

7. **Let users in over HTTPS.** The API listens on 127.0.0.1:8080 only. Put a reverse proxy with a TLS
   certificate in front of it (Caddy, or nginx), on the address of `VTAGENT_PUBLIC_BASE_URL`. Qdrant and
   PostgreSQL hold confidential data and stay inside the compose network: never publish them.

8. **Go offline.** Once the models are downloaded, set `HF_HUB_OFFLINE=1` in `.env` and run step 4's `up -d`
   again. From then on, nothing leaves the server.

To shorten the commands, put `COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml` in `.env`. Plain
`docker compose …` then uses both files.

### Running it

| Task | Command (with `COMPOSE_FILE` set) |
|---|---|
| Update to a new version | `git pull && docker compose up -d --build` (the database schema is migrated at start) |
| Follow the indexing | `docker compose logs -f worker` |
| Back up | `docker compose exec postgres pg_dump -U vtagent vtagent > vtagent.sql`, plus the volumes `blobs` (original files) and `qdrant_storage` (the index, which can also be rebuilt from the files) |
| Stop / start | `docker compose stop` / `docker compose start` (the data stays in the volumes) |

### On RunPod (no Docker)

A RunPod pod is itself a container, so it cannot run Docker. The scripts in `deploy/runpod/` run the same servers
as processes instead. They share one configuration, `config.sh`:
- the full system's settings;
- the answer model, picked by GPU memory.

1. **Create the pod:**
   - A 48 GB GPU (RTX A6000, L40S) for Qwen3.6-27B, or a 24 GB one (RTX A5000, RTX 4090) for Qwen3.5-9B.
   - A PyTorch template with Python 3.11+ and a CUDA 12.8+ driver.
   - A network volume at `/workspace`: about 120 GB for the 27B, or 60 GB for the 9B.
   - Add **8080** to *Expose HTTP Ports*.
2. **On the pod:**

   ```bash
   cd /workspace && git clone https://github.com/longvu2806/VTAgent.git && cd VTAgent
   bash deploy/runpod/setup.sh                                                   # once, ~20–40 min
   ADMIN_EMAIL=you@example.vn ORG_NAME="Vĩnh Tâm" bash deploy/runpod/serve.sh    # asks for the admin's password
   ```

3. **Open** `https://<pod id>-8080.proxy.runpod.net`; `serve.sh` prints the address. Sign in, upload documents and ask.

What `serve.sh` does:
- Installs and starts PostgreSQL, with its data and a generated password on the volume.
- Starts Qdrant and the two vLLM servers.
- Builds the web UI.
- Starts the API and the worker.

Running it again restarts the API and the worker on the current code. `serve.sh stop` stops them. Logs are in
`/workspace/logs/`.

The address is public, and anyone can sign up and use it; `ALLOW_SIGNUP=false` closes signing up. Upload only
documents that may leave the company.

### Abuse limits

These apply wherever the service runs. Each is a setting in `.env.example`:

| Against | What the service does | Default |
|---|---|---|
| Guessing passwords | Wrong passwords for one email lock it for a while; more of them from one client address lock that address. A locked sign-in gets HTTP 429 with `Retry-After` | 5 per email, 20 per address, 7 minutes |
| Too many questions at once | Each person may have a few questions running at once, and the server a fixed number in all. Beyond that a question is refused at once with "Hệ thống đang quá tải…" (429), instead of waiting. On one 48 GB GPU with the 27B, a question was as fast with 8 running as with 4, and about 3× slower with 16 | 2 per person, 8 in all (RunPod: 8 on 48 GB, 4 on 24 GB) |
| Filling the disk | Each organisation's original files (every kept version) have a ceiling, and so does the whole server, as anyone can sign up. Deleting documents frees room. The index takes about as much again | 500 MB per organisation, 10 GB in all |
| Harmful files | An upload must be under the size limit and really be what its name says: a PDF header, or a Word zip whose contents unpack to at most ten times the limit | 50 MB |
| Scripts and framing in the browser | Every response carries a Content-Security-Policy (everything from this origin, nothing may frame the app), `nosniff`, `X-Frame-Options: DENY` and a same-origin referrer | always on |
| A flaw in a file parser | On RunPod, the API and the worker run as the unprivileged user `vtagent`. PostgreSQL, Qdrant and vLLM listen on 127.0.0.1 only | always on |

The counts live in the API's memory, so a restart clears them. Behind a reverse proxy, pass
`--forwarded-allow-ips <proxy address>` to `main_api.py serve`, so the API sees each client's address and not
the proxy's. A flood of traffic (DDoS) has to be stopped in front of the server, by a firewall, a CDN, or access
through a VPN only. Nothing inside the application can absorb it.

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
python -m tests.eval.generate benchmark/final_150.csv --name trial --limit 10

# Phase 2: score and write report_<time>.md and scores_<time>.csv
python -m tests.eval.score data/eval_runs/trial --skip ragas            # code metrics: free, offline
python -m tests.eval.score data/eval_runs/trial                          # + RAGAS with an LLM judge
```

- **Datasets:** the benchmark is `benchmark/final_150.csv` (see [Benchmark](#benchmark)). A dataset is a CSV
  whose columns are documented in `tests/eval/dataset.py`; the documents named in its `doc` column are ingested
  before the first question.
- **Run output:** `data/eval_runs/<name>/` holds the answers, citations, the passages as the model read them
  (`S1`…), the retrieved chunks (`hit_1`…), latency per stage and token counts. Each run records its
  effective settings, so one run never mixes two configurations.
- **The judge:** the RAGAS metrics use a judge behind an OpenAI-compatible API (DeepSeek or OpenRouter),
  plus bge-m3 on Ollama.
  - Set `VTAGENT_JUDGE_BASE_URL` and `VTAGENT_JUDGE_API_KEY` in `.env`, which is git-ignored.
  - Choose the judge model in `tests/eval/score.toml`.
  - Verdicts are cached in the run directory, so scoring again is free.

## Benchmark

`benchmark/` holds the benchmark: 150 questions from easy to hard, and the 60 public and synthetic documents they
are asked against. See [benchmark/README.md](benchmark/README.md).

On a GPU pod set up as in [On RunPod](#on-runpod-no-docker), one command runs it:

```bash
bash deploy/runpod/bench.sh --limit 3     # trial: 3 questions per arm
bash deploy/runpod/bench.sh               # all 150
```

The command runs an ablation. Each arm adds one thing to the one before:

| Arm | Adds |
|---|---|
| `baseline` | Fixed 400-token chunks, dense search, top 5 |
| `structured` | Parent–child chunks along the outline |
| `headers` | Contextual headers |
| `hybrid` | BM25 sparse vectors fused by RRF |
| `rerank` | Cross-encoder reranking, 40 → 5 |
| `rag` | 10 passages instead of 5 |
| `final` | The critic over the Analyst's evidence |

It indexes the 60 documents once into each collection the arms need. It runs the first five arms three at a time,
since only their accuracy is compared, then `rag` and `final` alone on the GPU, so their latencies compare. Last, it
writes `/workspace/results.tgz`. Budget about four hours on a 48 GB GPU, most of it for `final`.

A run resumes where it stopped.

Then, on your own computer:
1. Unpack `results.tgz` into `data/`.
2. **Stop the pod.**
3. Score each run: `python -m tests.eval.score data/eval_runs/final_150_<model>_<arm>`. The judge key goes in
   `.env`.

The same evaluation runs on a personal computer with Ollama:

```bash
python main.py ingest (Get-ChildItem benchmark\docs\*\*).FullName
python -m tests.eval.generate benchmark/final_150.csv --name final_150_local
```
