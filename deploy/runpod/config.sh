# Shared by setup.sh, start.sh, serve.sh and bench.sh (sourced, not run).
# It sets three things:
#   - where everything lives on the pod;
#   - which answer model fits the GPU;
#   - the settings of the full system.
# Every value can be overridden from the environment, e.g. LLM_MODEL=Qwen/Qwen3.5-9B bash deploy/runpod/serve.sh

W="${WORKSPACE:-/workspace}"  # a network volume: environments, models and data survive the pod
PY="$W/venv-app/bin/python"
export HF_HOME="$W/hf"
mkdir -p "$W/logs" "$W/run"

# The answer model, chosen by GPU memory.
#   48 GB cards (RTX A6000, L40S): Qwen3.6-27B, as measured.
#   24 GB cards (RTX A5000, RTX 4090): Qwen3.5-9B.
# Weights are quantized to FP8 as they load. The rest of the card holds the cache of running requests and bge-m3,
# and leaves about 4 GB for the reranker.
GPU_MB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2> /dev/null | head -n 1 || true)"
# QUESTIONS: questions the service answers at once; more are refused as "overloaded". On a 48 GB card with the 27B, a
# question was as fast with 8 running as with 4, and about 3× slower with 16. The 24 GB figure is a cautious guess.
if [ "${GPU_MB:-0}" -ge 40000 ]; then
  : "${LLM_MODEL:=Qwen/Qwen3.6-27B}" "${LLM_MEMORY:=0.76}" "${EMBED_MEMORY:=0.05}" "${QUESTIONS:=8}"
else
  : "${LLM_MODEL:=Qwen/Qwen3.5-9B}" "${LLM_MEMORY:=0.70}" "${EMBED_MEMORY:=0.10}" "${QUESTIONS:=4}"
fi
: "${MAX_LEN:=40960}"  # the critic's rewrite reads up to ~26k tokens of passages and writes up to 2k
: "${MAX_SEQS:=16}"    # requests decoded at once
export LLM_MODEL LLM_MEMORY EMBED_MEMORY MAX_LEN MAX_SEQS

# The full system: structured chunks with contextual headers, hybrid search (dense + BM25, RRF), reranking on the
# GPU, 10 passages, the critic over the Analyst's evidence. Models are served by the vLLM servers of start.sh.
export VTAGENT_MODEL_SERVER=openai
export VTAGENT_LLM_BASE_URL=http://127.0.0.1:8000/v1
export VTAGENT_EMBEDDING_BASE_URL=http://127.0.0.1:8002/v1
export VTAGENT_LLM_MODEL="$LLM_MODEL"
export VTAGENT_LLM_THINKING=false
export VTAGENT_EMBEDDING_MODEL=BAAI/bge-m3
export VTAGENT_QDRANT_URL=http://127.0.0.1:6333
export VTAGENT_CHUNKING=structured
export VTAGENT_CONTEXTUAL_HEADERS=true
export VTAGENT_SPARSE=bm25
export VTAGENT_RERANK=true
export VTAGENT_RERANK_DEVICE=cuda
export VTAGENT_RERANKER_FILE=onnx/model_fp16.onnx
export VTAGENT_PROMPT=v2
export VTAGENT_TOP_K=10
export VTAGENT_CONTEXT_BUDGET_TOKENS=5000
export VTAGENT_CRITIC=true
export VTAGENT_ANALYST=true
export VTAGENT_MAX_QUESTIONS_RUNNING="$QUESTIONS"
# Indexing: pods have many cores. A long PDF is read by PARSE_WORKERS processes, and the worker takes WORKER_THREADS
# files at once, so one long file does not hold up the others.
export VTAGENT_PARSE_WORKERS="${PARSE_WORKERS:-16}"
export VTAGENT_WORKER_THREADS="${WORKER_THREADS:-4}"

# models_up: true when both vLLM servers and Qdrant answer
models_up() {
  curl -sf http://127.0.0.1:6333/readyz > /dev/null && curl -sf http://127.0.0.1:8000/health > /dev/null &&
    curl -sf http://127.0.0.1:8002/health > /dev/null
}
