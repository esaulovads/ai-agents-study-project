#!/usr/bin/env bash
# Start the service container, send traffic, append the container's request log to logs/requests.jsonl.
#   scripts/run_traffic.sh mock     # free: error paths and edge cases on the demo mock model
#   scripts/run_traffic.sh real     # ~15 dialogs on the real model (needs LLM_* in .env; ~35-50 model calls)
# The container keeps its log only in a tmpfs (/data), so the lines are taken from `docker compose logs` (stdout).
# Also samples `docker stats` every 2 s into artifacts/monitoring/docker_stats_<mode>.txt (budget: CPU and memory).
set -uo pipefail
cd "$(dirname "$0")/.."
MODE="${1:?usage: run_traffic.sh mock|real}"
case "$MODE" in mock|real) ;; *) echo "mode must be mock or real" >&2; exit 2;; esac

export MODEL_ADAPTER="$MODE" AGENT_VERSION=v2 API_PORT=8000
export GIT_COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
[ -e .env ] || touch .env
[ -e mlflow.db ] || touch mlflow.db   # empty file = no Registry; the real one gives version v2 from `champion`
mkdir -p logs artifacts/monitoring

docker compose down -v >/dev/null 2>&1                 # a fresh container: fresh DB copy, empty log
docker compose up -d --build api || exit 1
docker tag shop-agent-api:local "shop-agent-api:${GIT_COMMIT}"
for _ in $(seq 1 40); do curl -sf http://127.0.0.1:8000/health >/dev/null && break; sleep 1; done
curl -s http://127.0.0.1:8000/version; echo

STATS="artifacts/monitoring/docker_stats_${MODE}.txt"
CID="$(docker compose ps -q api)"
( while true; do docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}}' "$CID" >> "$STATS" 2>/dev/null; sleep 2; done ) 2>/dev/null &
SAMPLER=$!

python3 scripts/traffic.py "$MODE" ${TRAFFIC_START:+--start "$TRAFFIC_START"}   # TRAFFIC_START=8: continue the real part from dialog 8
CODE=$?

kill "$SAMPLER" 2>/dev/null; wait "$SAMPLER" 2>/dev/null
docker compose logs --no-log-prefix api | grep '^{"ts"' >> logs/requests.jsonl
echo "logs/requests.jsonl: $(wc -l < logs/requests.jsonl) строк"
docker compose down -v >/dev/null 2>&1
exit "$CODE"
