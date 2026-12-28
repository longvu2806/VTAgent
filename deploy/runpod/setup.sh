#!/usr/bin/env bash
# One-time setup of a RunPod GPU pod: vLLM, VTAgent's Python environment, Qdrant, Node (to build the web UI) and the
# models. Everything goes under $WORKSPACE (default /workspace). On a network volume, the environments and models
# then survive between pods, and running this again only fills in what is missing (~15–20 min the first time).
#
#   bash deploy/runpod/setup.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=deploy/runpod/config.sh
source "$REPO/deploy/runpod/config.sh"
VLLM_VERSION=0.34.0
ORT_VERSION=1.30.0       # same as onnxruntime in requirements.txt, GPU build
QDRANT_VERSION=v1.19.0   # in step with qdrant-client in requirements.txt
NODE_MAJOR=22

python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ needed: pick a py3.11+ pod template"'

# Each environment is marked done only once fully installed. One cut short (e.g. the disk filled up) is rebuilt
# from scratch on the next run.
# vLLM gets its own environment: it pins torch, transformers and numpy versions of its own.
if [ ! -f "$W/venv-vllm/.done" ]; then
  rm -rf "$W/venv-vllm"
  python3 -m venv "$W/venv-vllm"
  "$W/venv-vllm/bin/pip" install -q --upgrade pip
  "$W/venv-vllm/bin/pip" install -q "vllm==$VLLM_VERSION"
  touch "$W/venv-vllm/.done"
fi

# VTAgent itself, with the GPU build of onnxruntime for the reranker.
if [ ! -f "$W/venv-app/.done" ]; then
  rm -rf "$W/venv-app"
  python3 -m venv "$W/venv-app"
  "$W/venv-app/bin/pip" install -q --upgrade pip
  # Without ragas: scoring runs on your own computer, and its instructor dependency caps rich below the pinned
  # version, so a fresh install cannot resolve it.
  # The copy lives outside the repository, so its "-r requirements-service.txt" must point back into it.
  sed -e '/^ragas==/d' -e "s|^-r |-r $REPO/|" "$REPO/requirements.txt" > "$W/requirements-pod.txt"
  "$W/venv-app/bin/pip" install -q -r "$W/requirements-pod.txt"
  "$W/venv-app/bin/pip" uninstall -y -q onnxruntime
  "$W/venv-app/bin/pip" install -q "onnxruntime-gpu[cuda,cudnn]==$ORT_VERSION"
  touch "$W/venv-app/.done"
fi

# Qdrant server binary (no Docker inside a pod).
if [ ! -x "$W/qdrant/qdrant" ]; then
  mkdir -p "$W/qdrant"
  curl -fsSL "https://github.com/qdrant/qdrant/releases/download/$QDRANT_VERSION/qdrant-x86_64-unknown-linux-gnu.tar.gz" \
    | tar -xz -C "$W/qdrant"
fi

# Node from nodejs.org, for building the web UI (serve.sh builds it). pnpm comes through corepack, at the version
# web/package.json pins.
if [ ! -x "$W/node/bin/node" ]; then
  tarball="$(curl -fsSL "https://nodejs.org/dist/latest-v$NODE_MAJOR.x/SHASUMS256.txt" | awk '/linux-x64\.tar\.gz$/ {print $2}')"
  mkdir -p "$W/node"
  curl -fsSL "https://nodejs.org/dist/latest-v$NODE_MAJOR.x/$tarball" | tar -xz -C "$W/node" --strip-components=1
fi

# Models, downloaded once into $HF_HOME: the answer model that fits this GPU, bge-m3 (embeddings and the chunking
# tokenizer) and the fp16 reranker.
"$PY" - "$LLM_MODEL" <<'PY'
import sys
from huggingface_hub import hf_hub_download, snapshot_download

snapshot_download(sys.argv[1])
snapshot_download("BAAI/bge-m3")
for name in ("onnx/model_fp16.onnx", "tokenizer.json"):
    hf_hub_download("onnx-community/bge-reranker-v2-m3-ONNX", name)
PY

echo "setup done for $LLM_MODEL."
echo "  serve the web app:      bash deploy/runpod/serve.sh"
echo "  run the benchmark:      bash deploy/runpod/bench.sh"
