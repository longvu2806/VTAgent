# VTAgent

Offline question answering over confidential Vietnamese documents (mainly
contracts): multi-agent + Advanced RAG, running entirely on one laptop.
Undergraduate thesis project.

## Source of truth

- `doc/VTAgent_SAD_v1_0.docx` — architecture, fixed parameters, ablation plan.
  Read the relevant section before designing anything.
- `doc/design/*.drawio` — diagrams; `baseline.drawio` is the R0 pipeline.

## Rules

`.claude/rules/` is loaded automatically and always applies:
`coding_principles.md`, `code_style.md`, `configuration_rules.md`.

## Hardware constraint (drives every design decision)

Ryzen 7 8845HS, Radeon 780M iGPU (Vulkan, `OLLAMA_IGPU_ENABLE=1`), 32 GB RAM with
~26 GB usable, no discrete GPU. Inference is memory-bandwidth bound.
Accuracy is the only target: latency is measured and reported (p50/p95) but has no
ceiling (decided 2026-11-22, SDD AD-10; replaces NFR-07's p95 < 3 min). The 300 s
limit per LLM call stays, to stop repetition loops. Benchmarks run on a rented GPU
server (RunPod RTX A5000, standing in for a company's own server) through vLLM; see
`deploy/runpod/`. Development stays on the laptop with Ollama.

## Stack

Ollama native (`qwen3.5:9b` answers, `qwen3.5:4b` routing/verification, `bge-m3`
embeddings), Qdrant, SQLite (CLI and evals), PostgreSQL (service), FastAPI, LangGraph (agents under `core/agent/<name>/`: `graph.py`, `state.py`,
`steps.py`, `prompts.py`; `core/agent_factory.py` wires them from settings). Engine packages: `core/ingestion/`
(ingestor, parsing, metadata, `chunkers/` base · fixed R0 · structured R1 · headers R2), `core/retrieval/`
(retriever, sparse, rerank, context), `core/generation/` (pipeline, prompting), `core/storage/` (vector_store, registry).
Qdrant runs embedded under `data/qdrant` until Docker is installed; set
`VTAGENT_QDRANT_URL` to switch to a server.

## Ablation configs (SAD Table 6.5)

| Id | Change vs previous |
|----|--------------------|
| R0 | Baseline: fixed 400-token chunks, dense only, top-5 |
| R1 | Structure-aware parent–child chunking (Điều / Khoản / Điểm) |
| R2 | Contextual headers |
| R3 | BM25 sparse vectors + RRF fusion (R3′: bge-m3 sparse) |
| R4 | Cross-encoder reranking 40 → 5 |
| R5 | Claim verification + second retrieval round |

## Commands

```bash
python -m pytest                               # offline unit tests (service tests need TEST_DATABASE_URL)
python main.py ingest doc1.pdf doc2.docx       # index documents (single user, no database)
python main.py ask "Mức phạt chậm giao hàng?"  # ask a question

# Service (tenants, sign-in, versions): needs VTAGENT_DATABASE_URL and a Qdrant server
python main_api.py create-tenant <id> "<name>" <admin email> [--google]
python main_api.py serve --port 8080           # HTTP API under /api/v1
python main_worker.py                          # indexes uploaded files
bash deploy/runpod/serve.sh                     # on a GPU pod (after setup.sh): the whole service, web on port 8080
bash deploy/runpod/bench.sh                     # on a GPU pod: benchmark/final_150.csv, plain RAG and full system

# Eval, two phases (tests/eval/, metrics specified in tests/eval/METRICS.md):
# generate needs Ollama + Qdrant; score needs nothing for code metrics, and the
# OpenRouter key (VTAGENT_JUDGE_API_KEY) + Ollama for the RAGAS metrics
python -m tests.eval.generate benchmark/final_150.csv --name final   # the benchmark: benchmark/README.md
python -m tests.eval.score data/eval_runs/r0 --skip ragas
```
