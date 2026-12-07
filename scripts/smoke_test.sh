#!/usr/bin/env bash
# Smoke test of the service container on the mock model (no network to the provider, no key).
#   1. build the image and start it through docker-compose (read-only FS, no capabilities, ...)
#   2. /health, /version, /ask (200 + fields), /ask with empty input (422)
#   3. sandbox checks inside the container -> artifacts/sandbox_check.txt
#   4. a second container with --network none: the service still answers
# Optional env: SMOKE_EXPECT_AGENT, SMOKE_EXPECT_REGISTRY (used by scripts/rollback.sh), SANDBOX_REPORT.
# Exit code 0 = all good, 1 = something failed. Usage: scripts/smoke_test.sh
set -uo pipefail
cd "$(dirname "$0")/.."

export MODEL_ADAPTER=mock AGENT_VERSION=v2 API_PORT="${API_PORT:-18000}"
export GIT_COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
BASE="http://127.0.0.1:${API_PORT}"
REPORT="${SANDBOX_REPORT:-artifacts/sandbox_check.txt}"
fails=0
ok()   { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; fails=$((fails+1)); }
cleanup() { docker compose down -v >/dev/null 2>&1; docker rm -f shop-nonet >/dev/null 2>&1; }
trap cleanup EXIT

[ -e .env ] || touch .env             # compose requires the env_file; empty is fine for mock
[ -e mlflow.db ] || touch mlflow.db   # the compose file mounts it read-only; empty = no Registry

echo "== build and start"
docker compose up -d --build api || { echo "FAIL: docker compose up"; exit 1; }
for _ in $(seq 1 40); do curl -sf "$BASE/health" >/dev/null && break; sleep 1; done

echo "== HTTP checks"
curl -sf "$BASE/health" | grep -q '"status":"ok"' && ok "/health" || fail "/health"
VERSION="$(curl -s "$BASE/version")"
echo "version: $VERSION"
echo "$VERSION" | python3 -c 'import sys,json; v=json.load(sys.stdin); assert v["service_version"] and v["agent_version"] and v["adapter"]=="mock"' \
  && ok "/version has service_version, agent_version, adapter=mock" || fail "/version"
# Optional: rollback.sh asks which agent version and Registry version this container must be running.
if [ -n "${SMOKE_EXPECT_AGENT:-}" ]; then
  echo "$VERSION" | SMOKE_EXPECT_AGENT="$SMOKE_EXPECT_AGENT" SMOKE_EXPECT_REGISTRY="${SMOKE_EXPECT_REGISTRY:-}" python3 -c '
import sys, json, os
v = json.load(sys.stdin)
assert v["agent_version"] == os.environ["SMOKE_EXPECT_AGENT"], v
exp = os.environ["SMOKE_EXPECT_REGISTRY"]
assert not exp or (v["source"] == "registry" and str(v["registry_version"]) == exp), v' \
    && ok "/version: agent ${SMOKE_EXPECT_AGENT}, registry version ${SMOKE_EXPECT_REGISTRY:-any}" || fail "/version is not the expected version"
fi
RESP="$(curl -s -D /tmp/smoke_headers -X POST "$BASE/ask" -H 'Content-Type: application/json' \
  -d '{"message": "Статус заказа A-128, email pavel.sokolov@example.com"}')"
echo "$RESP" | python3 -c 'import sys,json; r=json.load(sys.stdin); assert r["request_id"] and r["session_id"] and r["version"]["agent_version"] and r["status"]=="ok" and r["answer"] and r["tokens"]["total"]>0' \
  && ok "/ask 200 with request_id, session_id, version, status, answer, tokens" || fail "/ask: $RESP"
grep -qi '^x-request-id:' /tmp/smoke_headers && ok "X-Request-ID header" || fail "X-Request-ID header"
CODE="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"message": ""}')"
[ "$CODE" = "422" ] && ok "/ask with empty input -> 422" || fail "/ask empty input gave $CODE"

echo "== the key is not baked into the image"
docker image inspect shop-agent-api:local --format '{{json .Config.Env}}' | grep -q 'LLM_API_KEY' \
  && fail "LLM_API_KEY is in the image ENV" || ok "image ENV has no LLM_API_KEY"
docker run --rm --entrypoint sh shop-agent-api:local -c 'env | grep -q "^LLM_API_KEY=."' \
  && fail "LLM_API_KEY is set in a container started without env_file" || ok "container without env_file has no key"
docker history --no-trunc shop-agent-api:local | grep -q 'AI''za' && fail "Google-style key in image history" || ok "no Google-style key in image history"

echo "== sandbox checks (inside the container)"
mkdir -p "$(dirname "$REPORT")"
{
  echo "# Sandbox check: $(date -u +%Y-%m-%dT%H:%M:%SZ), commit $GIT_COMMIT"
  echo "# Container: docker compose service 'api' (read_only, cap_drop ALL, no-new-privileges, tmpfs /tmp and /data)"
  docker compose exec -T api sh /app/scripts/sandbox_check.sh
} | tee "$REPORT"
[ "${PIPESTATUS[0]}" -eq 0 ] && ok "sandbox_check.sh" || fail "sandbox_check.sh"

echo "== --network none"
docker run -d --name shop-nonet --network none --read-only --tmpfs /tmp --tmpfs /data:uid=10001 \
  --cap-drop ALL --security-opt no-new-privileges:true -e MODEL_ADAPTER=mock -e AGENT_VERSION=v2 \
  shop-agent-api:local >/dev/null
for _ in $(seq 1 40); do docker exec shop-nonet python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" 2>/dev/null && break; sleep 1; done
docker exec shop-nonet python - <<'PY' && ok "no network: /health and /ask answer" || fail "no network: service does not answer"
import json, urllib.request
base = "http://127.0.0.1:8000"
assert json.load(urllib.request.urlopen(base + "/health"))["status"] == "ok"
req = urllib.request.Request(base + "/ask", json.dumps({"message": "Привет"}).encode(), {"Content-Type": "application/json"})
assert json.load(urllib.request.urlopen(req))["status"] == "ok"
PY

echo; [ "$fails" -eq 0 ] && echo "SMOKE TEST PASSED" || echo "SMOKE TEST FAILED ($fails)"
[ "$fails" -eq 0 ]
