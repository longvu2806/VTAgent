#!/usr/bin/env bash
# Start Qdrant and the two vLLM servers on the pod, then wait until all three answer. A server already running is
# left alone, so serve.sh and bench.sh call this every time. All listen on 127.0.0.1 only.
#
#   bash deploy/runpod/start.sh
#
# The answer model follows the GPU (config.sh). Ports: Qdrant 6333, answer model 8000, bge-m3 8002. RunPod's own
# nginx holds 8001 (and 3001, 7270, 7861, 8081, 8888, 9091) on its images.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=deploy/runpod/config.sh
source "$REPO/deploy/runpod/config.sh"

wait_for() {  # name, url, log; the server is the last background process
  local pid=$!
  for _ in $(seq 1 360); do
    if ! kill -0 "$pid" 2> /dev/null; then break; fi
    if curl -sf "$2" > /dev/null; then echo "$1 ready"; return 0; fi
    sleep 5
  done
  echo "$1 did not start; last lines of $3:"; tail -n 30 "$3"; exit 1
}

if ! curl -sf http://127.0.0.1:6333/readyz > /dev/null; then
  QDRANT__STORAGE__STORAGE_PATH="$W/qdrant/storage" QDRANT__SERVICE__HOST=127.0.0.1 \
    nohup "$W/qdrant/qdrant" > "$W/logs/qdrant.log" 2>&1 &
  wait_for qdrant http://127.0.0.1:6333/readyz "$W/logs/qdrant.log"
fi

# The qwen3 reasoning parser keeps any thinking out of the answer text. Thinking is chosen per request and is off
# in the full system. A request's thinking budget ends the thinking with REASONING_END, Qwen's own wording for a cut.
REASONING_END='\n\nConsidering the limited time by the user, I have to give the solution based on the thinking directly now.\n</think>\n\n'
if ! curl -sf http://127.0.0.1:8000/health > /dev/null; then
  echo "starting $LLM_MODEL (the first start downloads nothing if setup.sh ran; loading takes a few minutes)"
  nohup "$W/venv-vllm/bin/vllm" serve "$LLM_MODEL" --host 127.0.0.1 --port 8000 \
    --quantization fp8 --gpu-memory-utilization "$LLM_MEMORY" --max-model-len "$MAX_LEN" \
    --max-num-seqs "$MAX_SEQS" --reasoning-parser qwen3 \
    --reasoning-config "{\"reasoning_start_str\": \"<think>\", \"reasoning_end_str\": \"$REASONING_END\"}" \
    > "$W/logs/vllm-llm.log" 2>&1 &
  # One at a time: each vLLM sizes its cache from the memory free when it starts.
  wait_for "vllm $LLM_MODEL" http://127.0.0.1:8000/health "$W/logs/vllm-llm.log"
fi
served="$(curl -sf http://127.0.0.1:8000/v1/models | python3 -c 'import json, sys; print(json.load(sys.stdin)["data"][0]["id"])')"
if [ "$served" != "$LLM_MODEL" ]; then
  echo "port 8000 serves $served, not $LLM_MODEL: stop it first (pkill -f 'vllm serve'), then run this again"; exit 1
fi

if ! curl -sf http://127.0.0.1:8002/health > /dev/null; then
  nohup "$W/venv-vllm/bin/vllm" serve BAAI/bge-m3 --host 127.0.0.1 --port 8002 \
    --gpu-memory-utilization "$EMBED_MEMORY" > "$W/logs/vllm-embed.log" 2>&1 &
  wait_for "vllm bge-m3" http://127.0.0.1:8002/health "$W/logs/vllm-embed.log"
fi

nvidia-smi --query-gpu=memory.used,memory.total --format=csv
echo "model servers up ($LLM_MODEL)"
