#!/usr/bin/env bash
# End-to-end pipeline without Airflow: prepare -> evaluate (from saved) -> validate -> publish.
# Stops at the first failing step. Usage: scripts/run_pipeline.sh <eval_run_id> [pipeline_run_id]
set -euo pipefail
cd "$(dirname "$0")/.."

EVAL_RUN_ID="${1:?usage: run_pipeline.sh <eval_run_id> [pipeline_run_id]}"
PIPELINE_RUN_ID="${2:-manual_$(date +%Y%m%d-%H%M%S)}"
PY="${PYTHON:-.venv/bin/python}"
OUT="artifacts/pipeline_runs/${PIPELINE_RUN_ID}"

"$PY" -m pipeline.prepare "$EVAL_RUN_ID"
"$PY" -m pipeline.evaluate --from-saved "$EVAL_RUN_ID" --write-to "$OUT" > /dev/null
echo "evaluate: метрики пересчитаны -> $OUT"
"$PY" -m pipeline.validate "$EVAL_RUN_ID" "$OUT"
"$PY" -m pipeline.publish "$EVAL_RUN_ID" "$OUT"
