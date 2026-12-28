#!/usr/bin/env bash
# The benchmark in one command: an ablation over benchmark/final_150.csv, each arm adding one thing to the one before.
#
#   arm         what it adds                                   collection (indexed once, shared where it can be)
#   baseline    fixed 400-token chunks, dense search, top 5    vtagent_bench_fixed
#   structured  parent-child chunks along the outline          vtagent_bench_structured
#   headers     contextual headers                             vtagent_bench_structured_headers
#   hybrid      BM25 sparse vectors fused by RRF               vtagent_bench_structured_headers_bm25
#   rerank      cross-encoder reranking, 40 -> 5               (as hybrid)
#   rag         10 passages instead of 5                       (as hybrid)
#   final       the critic over the Analyst's evidence         (as hybrid)
#
# Steps:
#   1. Starts the model servers.
#   2. Indexes the 60 documents of benchmark/docs once into each collection.
#   3. Runs the arms:
#      - LADDER: PARALLEL arms at a time; only accuracy is compared there;
#      - ALONE: one at a time, alone on the GPU, so their latencies compare.
#   4. Packs every run into $WORKSPACE/results.tgz, to score on your own computer.
# Run setup.sh once first. A run resumes where it stopped, so a trial with --limit counts towards the full run.
#
#   bash deploy/runpod/bench.sh --limit 3                       # trial: 3 questions per arm
#   bash deploy/runpod/bench.sh                                 # all 150 questions, every arm
#   LADDER= ALONE="rag final" bash deploy/runpod/bench.sh       # some arms only
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=deploy/runpod/config.sh
source "$REPO/deploy/runpod/config.sh"
cd "$REPO"
DATASET="${DATASET:-benchmark/final_150.csv}"
DOCS="${DOCS:-benchmark/docs}"
LADDER="${LADDER-baseline structured headers hybrid rerank}"
ALONE="${ALONE-rag final}"
PARALLEL="${PARALLEL:-3}"
MODEL_TAG="$(basename "$LLM_MODEL" | tr 'A-Z.' 'a-z_')"   # Qwen/Qwen3.6-27B -> qwen3_6-27b
PREFIX="${PREFIX:-$(basename "$DATASET" .csv)_$MODEL_TAG}"  # final_150_qwen3_6-27b

export HF_HUB_OFFLINE=1
export VTAGENT_DATA_DIR="$W/bench"  # the document registry and copies of the files, apart from the service's

# arm -> chunking, contextual headers, sparse, rerank, top_k, context budget, critic, analyst
settings_of() {
  case "$1" in
    baseline)   echo "fixed false none false 5 2500 false false" ;;
    structured) echo "structured false none false 5 2500 false false" ;;
    headers)    echo "structured true none false 5 2500 false false" ;;
    hybrid)     echo "structured true bm25 false 5 2500 false false" ;;
    rerank)     echo "structured true bm25 true 5 2500 false false" ;;
    rag)        echo "structured true bm25 true 10 5000 false false" ;;
    final)      echo "structured true bm25 true 10 5000 true true" ;;
    *) echo "unknown arm $1 (baseline structured headers hybrid rerank rag final)" >&2; return 1 ;;
  esac
}

with_arm() {  # arm command...: runs the command with the arm's settings
  local chunking headers sparse rerank top_k budget critic analyst collection
  read -r chunking headers sparse rerank top_k budget critic analyst <<< "$(settings_of "$1")"
  collection="vtagent_bench_$chunking"
  if [ "$headers" = true ]; then collection+="_headers"; fi
  if [ "$sparse" != none ]; then collection+="_$sparse"; fi
  VTAGENT_CHUNKING="$chunking" VTAGENT_CONTEXTUAL_HEADERS="$headers" VTAGENT_SPARSE="$sparse" VTAGENT_RERANK="$rerank" \
    VTAGENT_TOP_K="$top_k" VTAGENT_CONTEXT_BUDGET_TOKENS="$budget" VTAGENT_CRITIC="$critic" VTAGENT_ANALYST="$analyst" \
    VTAGENT_COLLECTION="$collection" "${@:2}"
}

answer() {  # arm [generate options]: answers every question with the arm's settings, into its own run
  local name="${PREFIX}_$1"
  if with_arm "$1" "$PY" -m tests.eval.generate "$DATASET" --name "$name" "${@:2}" >> "$W/logs/$name.log" 2>&1; then
    echo "  done $name (log: $W/logs/$name.log)"
  else
    echo "  FAILED $name (log: $W/logs/$name.log)"
    return 1
  fi
}

for arm in $LADDER $ALONE; do settings_of "$arm" > /dev/null; done  # a typo stops here, before the GPU is used

bash "$REPO/deploy/runpod/start.sh"

# Every document a user's collection would hold, not only the ones the questions name, once per collection. A file
# already indexed in a collection is skipped.
indexed=" "
for arm in $LADDER $ALONE; do
  key="$(settings_of "$arm" | cut -d' ' -f1-3)"
  if [[ "$indexed" != *" $key "* ]]; then
    echo "== indexing for $arm ($key)"
    find "$DOCS" -type f \( -name '*.pdf' -o -name '*.docx' \) -print0 | with_arm "$arm" xargs -0 "$PY" main.py ingest \
      >> "$W/logs/bench_ingest.log" 2>&1
    indexed+="$key "
  fi
done

failed=0
if [ -n "$LADDER" ]; then
  echo "== ladder: $LADDER ($PARALLEL at a time)"
  for arm in $LADDER; do
    while [ "$(jobs -rp | wc -l)" -ge "$PARALLEL" ]; do wait -n || failed=1; done
    answer "$arm" "$@" &
  done
  while [ "$(jobs -rp | wc -l)" -gt 0 ]; do wait -n || failed=1; done
fi
for arm in $ALONE; do
  echo "== $arm, alone"
  answer "$arm" "$@" || failed=1
done

runs=()
for arm in $LADDER $ALONE; do
  if [ -d "$VTAGENT_DATA_DIR/eval_runs/${PREFIX}_$arm" ]; then runs+=("eval_runs/${PREFIX}_$arm"); fi
done
tar -czf "$W/results.tgz" -C "$VTAGENT_DATA_DIR" "${runs[@]}"
echo "results: $W/results.tgz (${#runs[@]} runs)"
echo "on your computer: unpack it into data/, stop the pod, then score each run:"
echo "  python -m tests.eval.score data/eval_runs/${PREFIX}_<arm>"
if [ "$failed" -ne 0 ]; then echo "some arm failed: see its log"; exit 1; fi
