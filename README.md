# VTAgent

Offline question answering over confidential Vietnamese documents, running on
one laptop with Ollama. This repo currently implements a single-pass RAG
pipeline (retrieve, then answer with `[S#]` citations) and the retrieval
configurations R0, R1, R3, R3′ and R4 of the ablation plan (see
[Retrieval configurations](#retrieval-configurations)). Design: `doc/VTAgent_SAD_v1_0.docx`.

## Setup (Windows)

1. Install [Ollama](https://ollama.com) and pull the models:

   ```bash
   ollama pull qwen3.5:9b
   ollama pull bge-m3
   ```

   Enable the iGPU and a large enough context (SAD 8.4), then restart Ollama:

   ```bash
   setx OLLAMA_IGPU_ENABLE 1
   setx OLLAMA_CONTEXT_LENGTH 8192
   ```

2. Create the environment:

   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Optional: copy `.env.example` to `.env` to override settings.

The first run downloads the bge-m3 tokenizer from Hugging Face. After that, set
`HF_HUB_OFFLINE=1` so processing makes no outbound connections (NFR-01).

## Usage

Run every command from the repository root with the virtual environment
activated (`.venv\Scripts\activate`). Make sure Ollama is running first.
Settings come from `.env` (see `.env.example`); the effective settings are
logged at the start of every run.

### 1. Ingest documents

```bash
python main.py ingest contract.docx appendix.pdf
```

Pass one or more files. Each file is parsed, split into 400-token chunks,
embedded with bge-m3 and indexed in Qdrant. One line is printed per file:

```
indexed contract.docx → 648899d2d11bab78 (12 chunks)
rejected: notes.txt: unsupported format '.txt' (PDF and DOCX only)
rejected: scan.pdf: no text layer found (scanned document?)
not found: missing.pdf
```

- **Formats:** PDF and DOCX with a text layer. Scanned PDFs and other formats
  are rejected with the reason; the remaining files are still ingested.
- **Re-ingesting is safe:** a file already indexed (same content) is skipped,
  so you can re-run the same command after adding new files.
- **Whole folder:** PowerShell does not expand `*` for Python, so pass the files
  explicitly:

  ```powershell
  python main.py ingest (Get-ChildItem docs\*.pdf, docs\*.docx).FullName
  ```

- **Where data goes:** `data/files/` keeps a copy of each original (for checking
  citations), `data/qdrant/` holds the index, `data/vtagent.db` lists the
  indexed documents.
- **Start over:** delete the `data/` folder and ingest again.
- **Changed chunking settings?** Also change `VTAGENT_COLLECTION` (e.g.
  `vtagent_docs_r0_300`). Documents are tracked per collection, so files already
  indexed with the old settings would otherwise be skipped.

### Retrieval configurations

Set in `.env` (SAD Table 6.5); every line of a preset is needed:

| Config | Settings |
|---|---|
| R0: fixed 400-token chunks, dense search | `VTAGENT_CHUNKING=fixed`, `VTAGENT_COLLECTION=vtagent_docs_r0` |
| R1: parent–child chunks (Điều / Khoản / Điểm) | `VTAGENT_CHUNKING=structured`, `VTAGENT_COLLECTION=vtagent_docs_r1` |
| R3: R1 + BM25, fused with dense by RRF (40 + 40 candidates) | R1 chunking, `VTAGENT_SPARSE=bm25`, `VTAGENT_COLLECTION=vtagent_docs_r3` |
| R3′: R1 + bge-m3 sparse weights instead of BM25 | R1 chunking, `VTAGENT_SPARSE=bge-m3`, `VTAGENT_COLLECTION=vtagent_docs_r3b` |
| R4: R3 + cross-encoder reranking, 40 → 5 | R3 settings and `VTAGENT_RERANK=true` |

- **Collections:** each sparse type has its own index, so switching type means switching
  collection and ingesting again. A collection built for another configuration is refused
  with an error instead of returning wrong results. R4 reranks at question time, so it reuses
  the R3 collection.
- **Variants:** `VTAGENT_NORMALIZE_NUMBERS=true` (BM25 only, needs its own collection) writes
  each amount and date one way, so "160 triệu" matches "160.000.000".
  `VTAGENT_RERANK_THRESHOLD` (0–1) drops chunks the reranker scores lower; if none is left, the
  answer is "not found" without calling the LLM. Unset, the 5 best are always kept.
- **First use downloads models:** R4 the reranker `onnx-community/bge-reranker-v2-m3-ONNX`
  int8 (571 MB, Hugging Face cache); R3′ the bge-m3 int8 ONNX model through `bge-m3-lite`
  (about 600 MB, under `~/.cache/bge-m3-lite`). Both run on the CPU with onnxruntime. Once
  downloaded, set `HF_HUB_OFFLINE=1` and `BGE_M3_LITE_OFFLINE=1` for offline processing.
- R3′ and R4 together keep two ONNX models in RAM next to Ollama's; check the memory headroom
  before combining them.

### 2. Ask questions

```bash
python main.py ask "Mức phạt chậm giao hàng là bao nhiêu?"
```

Quote the question. The system retrieves the 5 most similar chunks, and
qwen3.5:9b answers from them only. Each sentence ends with a source label, and
a table maps every label to its file, page and text so you can check it:

```
Mức phạt là 0,05% giá trị phần nghĩa vụ bị vi phạm cho mỗi ngày chậm,
tối đa 8% [S1].

┌───────┬───────────────┬──────┬──────────────────────────────────┐
│ Label │ Source        │ Page │ Text                             │
├───────┼───────────────┼──────┼──────────────────────────────────┤
│ S1    │ contract.docx │ –    │ Điều 5. Phạt vi phạm. Trường hợp…│
└───────┴───────────────┴──────┴──────────────────────────────────┘
```

- Page shows `–` for DOCX files, which have no pages.
- If the documents do not contain the answer, the reply is exactly
  *"Không tìm thấy thông tin này trong tài liệu đã nạp."* and no table is shown.
- Expect about 10–30 s per question on the reference laptop; the first question
  after starting Ollama is slower because the model has to load.
- Each `ask` is independent: the R0 baseline has no conversation memory, so a
  follow-up must repeat its context ("phạt *chậm giao hàng* tối đa bao nhiêu?",
  not "tối đa bao nhiêu?").
- **Answer prompt:** `VTAGENT_PROMPT=v2` (default) or `v1` (the original); v2 adds rules
  against the answer errors found in the R4 run: items listed for a range they only partly
  match, answers longer than asked, documents named by their file name, whole questions
  refused when the sources answer part of them. `v3` is v2 with the conclusion stated after the
  source words it rests on, instead of first. All are in `core/prompting.py`.
- **Agent graphs:** every agent is a LangGraph graph under `core/agent/`. `query/graph.py`
  routes a question to the agent chosen by `VTAGENT_CRITIC` / `VTAGENT_ANALYST`:
  `critic/` (draft → check → pass, or one repair by narrowing the passages or by a plan of new
  searches) over the evidence `analyst/` gathers (one detail, a few documents read closely, or a
  sweep of the archive), or over plain RAG's passages. Each agent folder holds `graph.py` (nodes
  and edges), `state.py`, `steps.py` (what the nodes compute, no model calls) and `prompts.py`.

### 3. Run the tests

```bash
python -m pytest
```

The unit tests run offline with fake models; Ollama is not needed. The tests of the service
(`tests/unit/test_service_*.py`, `test_api.py`) also need a local PostgreSQL where they may create
and drop databases; without `TEST_DATABASE_URL` they are skipped:

```bash
TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/postgres python -m pytest
```

### 4. Evaluate

Evaluation runs in two phases, so answers are generated once and scored as often as
needed.

```bash
# Phase 1: ask every question; needs Ollama and Qdrant (about 35 s per question)
python -m tests.eval.generate data/test/luat_gtdb_2008_eval100.csv --name r0
python -m tests.eval.generate data/test/luat_gtdb_2008_eval100.csv --name r0_dev --limit 10

# Phase 2: compute metrics and write a report
python -m tests.eval.score data/eval_runs/r0                    # all metrics, RAGAS included
python -m tests.eval.score data/eval_runs/r0 --skip ragas       # code metrics only: free, offline
python -m tests.eval.score data/eval_runs/r0 --skip latency,mrr
python -m tests.eval.score data/eval_runs/r0 --only faithfulness,factual_correctness
```

The metrics, how each is computed and which are primary are specified in
[tests/eval/METRICS.md](tests/eval/METRICS.md).

- **Datasets:** `data/test/luat_gtdb_2008_eval100.csv` (one law; chunking and generation) and
  `data/test/multidoc_retrieval_eval100.csv` (9 documents; numbers, document numbers, dates and
  near-duplicate provisions that dense search misses — its `target` column names the configuration
  expected to fix each question: `r3`, `r4`, `normalization`, `structure`, `control`, `trap`).
- **Dataset format:** a CSV with the columns documented in `tests/eval/dataset.py`.
  Only `id` and `question` are required; metrics that need a missing column are
  skipped and the report says why. Documents named in the `doc` column (next to the
  CSV) are ingested before the first question.
- **Phase 1 output** in `data/eval_runs/<name>/`: `results_<time>.csv` (open in Excel:
  answers, citations, retrieved pages, total latency and latency per stage, token
  counts) and `records_<time>.jsonl` (full chunk texts, read by phase 2). `<time>` is
  when the run was created (`YYYYMMDD-HHMMSS`); resuming keeps the same files.
- **Chunk texts in the CSV:** columns `S1`…`S5` hold the sources exactly as the LLM read them
  (R1+: after children were swapped for their article), matching the `[S#]` labels of the
  answer; `hit_1`…`hit_5` hold the retrieved chunks by rank with their score. Each cell starts
  with the file, page and section. Comparing the two shows whether a wrong answer came from
  retrieval or from text the article expansion added. Runs generated before these columns
  existed get them with `python -m tests.eval.runs data/eval_runs/<name>`, which rewrites the
  CSV from the records without any model.
- **Interrupted?** Rerun the same command: answered questions are skipped and failed
  ones retried. Changing settings in `.env` requires a new `--name`, so one run never
  mixes two configurations. Runs from before the `prompt` setting existed cannot be resumed
  for the same reason; they used prompt v1.
- **Time limit:** an answer still generating after `VTAGENT_LLM_TIMEOUT_S` (300 s) is
  stopped (the model sometimes loops). It is kept as far as it got, marked `timed_out`,
  scored like any answer and listed in the report; it is not retried.
- **Phase 2 output:** `report_<time>.md`, a new one per scoring, with the summary,
  latency per stage, scores per category and difficulty, and the failing questions.
  Next to it, `scores_<time>.csv` has one row per question and one column per metric
  (an empty cell: the metric does not apply to that question), for checking scores by hand.
  Turn metrics on and off in `tests/eval/score.toml` or with `--only` / `--skip`. The
  dataset is re-read, so a corrected dataset is scored without regenerating answers.
- **RAGAS metrics** (`context_precision`, `context_recall`, `faithfulness`,
  `answer_relevancy`, `factual_correctness` with `factual_precision` / `factual_recall`,
  `semantic_similarity`) use an LLM judge
  through any OpenAI-compatible API (DeepSeek directly, or OpenRouter) and bge-m3 on
  the local Ollama:
  1. In `.env`, set `VTAGENT_JUDGE_BASE_URL` (`https://api.deepseek.com` or
     `https://openrouter.ai/api/v1`) and `VTAGENT_JUDGE_API_KEY` (`.env` is git-ignored;
     never commit the key).
  2. Choose the judge model in `[judge]` of `tests/eval/score.toml` (`deepseek-v4-flash`
     on DeepSeek, `deepseek/deepseek-v4-flash` on OpenRouter).
  3. Start Ollama, then score. Without a key, the judge metrics are reported as skipped.

  One scoring of 80 answerable questions costs about $0.3–0.6. Verdicts are cached in
  the run directory (`judge_cache.jsonl`), so rescoring is free. The eval dataset is
  public law text; the judge is used only for evaluation, never in the running system.

### 5. Run the service (organisations, sign-in, document versions)

The CLI above is for one user. The service serves several organisations (tenants) from one
machine: each signs in, uploads files and asks questions about its own documents only.

- **Three stores:** original files on disk (`VTAGENT_BLOB_ROOT`, `{tenant}/source/{sha256}.pdf`),
  chunks in Qdrant (each tagged with its tenant; every search is filtered by it), and PostgreSQL
  for tenants, users, sessions, documents and their versions, the ingest queue and the
  conversations (`services/migrations/`).
- **Sign-in:** email and password (argon2id), or Google when `VTAGENT_GOOGLE_CLIENT_ID` and
  `VTAGENT_GOOGLE_CLIENT_SECRET` are set. Nobody signs up: an administrator adds people by email.
  Sessions are HttpOnly cookies, or `Authorization: Bearer <token>` for scripts.
- **Versions:** uploading a file to an existing document adds a version; once indexed it replaces
  the old one in search, while the old file and its record stay.

```bash
# .env: VTAGENT_DATABASE_URL, VTAGENT_QDRANT_URL (a Qdrant server: the API and the worker share it)
python main_api.py create-tenant vinh-tam "Vĩnh Tâm" admin@vinhtam.vn   # asks for the admin's password
python main_api.py serve --port 8080
python main_worker.py
```

API (all under `/api/v1`): `auth/login`, `auth/logout`, `auth/me`, `auth/tenant`, `auth/password`,
`auth/google/start`, `admin/members`, `documents` (upload with `file`, and `document_id` for a
new version), `documents/{id}`, `versions/{id}/file`, `jobs`, `ask`, `conversations`. The schema
is at `/openapi.json`.

#### With Docker

`docker-compose.yml` runs Qdrant, PostgreSQL, the API and the worker; `docker-compose.gpu.yml`
adds vLLM (the answer model and bge-m3) and runs the reranker on the GPU, with the agent settings
of the measured configuration (critic + Analyst, Qwen3.6-27B FP8, 10 passages). Only the API is
published, on 127.0.0.1 unless `API_BIND` says otherwise; Qdrant and PostgreSQL stay inside the
compose network (Qdrant also on 127.0.0.1 for the CLI).

```bash
# .env: POSTGRES_PASSWORD (letters and digits), and optionally VTAGENT_GOOGLE_CLIENT_ID / _SECRET
docker compose up -d --build                                  # laptop: models from Ollama on the host
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build   # GPU server (NVIDIA Container Toolkit)
docker compose run --rm api python main_api.py create-tenant vinh-tam "Vĩnh Tâm" admin@vinhtam.vn
docker compose logs -f worker
```

The first start downloads the models into the `hf-cache` volume (55 GB for the 27B); set
`HF_HUB_OFFLINE=1` afterwards. A RunPod pod is itself a container and usually cannot run Docker:
there, `deploy/runpod/` starts the same servers as processes.

### 6. Benchmark on a GPU server (RunPod)

Benchmarks run on a rented GPU (RunPod RTX A5000, 24 GB), standing in for a company's own
server; development stays on the laptop. The models are served by vLLM (`VTAGENT_MODEL_SERVER=openai`)
and the reranker runs on the GPU. Only public evaluation documents go to the pod.

1. **Create a pod:** RTX A5000, a PyTorch template with Python 3.11+ and a CUDA 12.8+ driver,
   and a network volume of about 60 GB mounted at `/workspace` (it keeps the environments and
   models, so later pods skip the downloads).
2. **Code and data:** in `/workspace`, `git clone -b feat/gpu-deploy https://github.com/longvu2806/VTAgent.git`,
   then copy `data/test/` from the laptop into `VTAgent/data/test/` (it is not in git), e.g. with
   `scp -P <port> -r data/test root@<pod-ip>:/workspace/VTAgent/data/`.
3. **On the pod**, from `/workspace/VTAgent`:

   ```bash
   bash deploy/runpod/setup.sh          # once: vLLM, VTAgent, Qdrant, models (~15–20 min)
   bash deploy/runpod/start.sh          # Qdrant + vLLM (qwen3.5-9b FP8) + vLLM (bge-m3)
   bash deploy/runpod/bench.sh --limit 3   # trial: 3 questions without and with thinking
   nvidia-smi                           # all three on the GPU?
   bash deploy/runpod/bench.sh          # all 100 questions, then /workspace/results.tgz
   ```

4. **Back on the laptop:** download `results.tgz`, unpack it into `data/`, **stop the pod**, then
   score each run as usual:

   ```bash
   python -m tests.eval.score data/eval_runs/a5000_9b
   python -m tests.eval.score data/eval_runs/a5000_9b_think
   ```

- **Two runs, one difference:** `bench.sh` runs R4 with prompt v2 twice, `VTAGENT_LLM_THINKING`
  false then true; retrieval is identical, so any difference comes from the thinking.
- **Another model:** `LLM_MODEL=<hf id> bash deploy/runpod/start.sh` and
  `LLM_MODEL=<hf id> PREFIX=<run name> bash deploy/runpod/bench.sh`. A larger model needs a
  larger `LLM_MEMORY` share, and a 27B model a pre-quantized (AWQ) checkpoint to fit 24 GB.
- **Logs** are in `/workspace/logs/`; servers listen on 127.0.0.1 only.
- **Trying `VTAGENT_MODEL_SERVER=openai` on the laptop** against Ollama's OpenAI-compatible API
  (`http://127.0.0.1:11434/v1`) works, but that API ignores the thinking switch: qwen3.5 always
  thinks there, so answers are correct but slow. vLLM follows the switch.
