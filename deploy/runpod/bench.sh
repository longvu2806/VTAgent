#!/usr/bin/env bash
# The benchmark in one command. It runs these steps:
#   1. Starts the model servers (start.sh).
#   2. Indexes the 60 documents of benchmark/docs/.
#   3. Answers benchmark/final_150.csv twice: with plain RAG, and with the full system (critic + Analyst). Both use
#      the same retrieval settings (config.sh).
#   4. Packs the runs into $WORKSPACE/results.tgz, to score on your own computer.
# Run setup.sh once first. A run resumes where it stopped, so a trial with --limit counts towards the full run.
#
#   bash deploy/runpod/bench.sh --limit 3        # trial: 3 questions per arm
#   bash deploy/runpod/bench.sh                  # all 150 questions
#   ARMS=final bash deploy/runpod/bench.sh       # one arm only
#   DATASET=other.csv DOCS=other_docs/ bash deploy/runpod/bench.sh
#
# Arms run one after the other, alone on the GPU, so their latencies can be compared. On a 48 GB card the full
# system takes about one to two minutes a question.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=deploy/runpod/config.sh
source "$REPO/deploy/runpod/config.sh"
cd "$REPO"
DATASET="${DATASET:-benchmark/final_150.csv}"
DOCS="${DOCS:-benchmark/docs}"
ARMS="${ARMS:-rag final}"
MODEL_TAG="$(basename "$LLM_MODEL" | tr 'A-Z.' 'a-z_')"   # Qwen/Qwen3.6-27B → qwen3_6-27b
PREFIX="${PREFIX:-$(basename "$DATASET" .csv)_$MODEL_TAG}"  # final_150_qwen3_6-27b

export HF_HUB_OFFLINE=1
export VTAGENT_COLLECTION="${COLLECTION:-vtagent_bench}"  # apart from the service's documents
export VTAGENT_DATA_DIR="$W/bench"                        # its document registry and copies of the files

bash "$REPO/deploy/runpod/start.sh"

# Every document a user's collection would hold, not only the ones the questions name. Files already indexed are
# skipped.
find "$DOCS" -type f \( -name '*.pdf' -o -name '*.docx' \) -print0 | xargs -0 "$PY" main.py ingest

runs=()
for arm in $ARMS; do
  case "$arm" in
    rag)   critic=false analyst=false ;;
    final) critic=true analyst=true ;;
    *) echo "unknown arm $arm (rag or final)"; exit 1 ;;
  esac
  name="${PREFIX}_$arm"
  echo "== $name"
  VTAGENT_CRITIC=$critic VTAGENT_ANALYST=$analyst \
    "$PY" -m tests.eval.generate "$DATASET" --name "$name" "$@" 2>&1 | tee -a "$W/logs/$name.log"
  runs+=("eval_runs/$name")
done

tar -czf "$W/results.tgz" -C "$VTAGENT_DATA_DIR" "${runs[@]}"
echo "results: $W/results.tgz"
echo "on your computer: unpack it into data/, stop the pod, then  python -m tests.eval.score data/eval_runs/<run name>"
