#!/usr/bin/env bash
# Release and rollback demo: champion v2 -> rollback to `previous` (v1) -> roll forward to v2, each time with
# a restart of the service container and the smoke test (which also checks /version). Mock model: no key, no network.
# Output (also saved): artifacts/rollback/rollback_demo.txt.   Usage: scripts/rollback.sh
set -uo pipefail
cd "$(dirname "$0")/.."
OUT=artifacts/rollback/rollback_demo.txt
mkdir -p artifacts/rollback
PY="${PYTHON:-.venv/bin/python}"
export MLFLOW_TRACKING_URI="sqlite:///$PWD/mlflow.db"
export MLFLOW_DISABLE_AGENT_HINT=1 PYTHONWARNINGS=ignore   # keep the saved demo output free of library noise
export SANDBOX_REPORT=/tmp/rollback_sandbox_check.txt        # do not overwrite artifacts/sandbox_check.txt
COMMIT="$(git rev-parse --short HEAD)"

main() {
  echo "# Rollback demo: $(date -u +%Y-%m-%dT%H:%M:%SZ), commit $COMMIT, image shop-agent-api:$COMMIT"
  [ -s mlflow.db ] || { echo "FAIL: mlflow.db is empty: run scripts/register_models.py first (see README, section Pipeline)"; return 1; }
  echo; echo "== 0. state before"; "$PY" scripts/registry_state.py
  ORIGINAL="$("$PY" scripts/registry_state.py | sed -n 's/^champion -> //p')"
  PREVIOUS="$("$PY" scripts/registry_state.py | sed -n 's/^previous -> //p')"
  # Whatever happens below, leave the Registry as we found it.
  trap '"$PY" scripts/registry_alias.py champion "$ORIGINAL" >/dev/null 2>&1' EXIT

  docker compose down -v >/dev/null 2>&1
  echo; echo "== 1. release as is: champion -> version $ORIGINAL (build, start, smoke test)"
  SMOKE_EXPECT_AGENT=v2 SMOKE_EXPECT_REGISTRY="$ORIGINAL" scripts/smoke_test.sh | grep -E "^(version:|PASS|FAIL|SMOKE)" || return 1
  docker tag shop-agent-api:local "shop-agent-api:$COMMIT"
  echo "image tag: shop-agent-api:$COMMIT"

  echo; echo "== 2. ROLLBACK: champion -> previous (version $PREVIOUS), restart, smoke test"
  "$PY" scripts/registry_alias.py champion previous || return 1
  docker compose down -v >/dev/null 2>&1
  SMOKE_EXPECT_AGENT=v1 SMOKE_EXPECT_REGISTRY="$PREVIOUS" scripts/smoke_test.sh | grep -E "^(version:|PASS|FAIL|SMOKE)" || return 1

  echo; echo "== 3. ROLL FORWARD: champion -> version $ORIGINAL, restart, smoke test"
  "$PY" scripts/registry_alias.py champion "$ORIGINAL" || return 1
  docker compose down -v >/dev/null 2>&1
  SMOKE_EXPECT_AGENT=v2 SMOKE_EXPECT_REGISTRY="$ORIGINAL" scripts/smoke_test.sh | grep -E "^(version:|PASS|FAIL|SMOKE)" || return 1

  echo; echo "== state after"; "$PY" scripts/registry_state.py
  echo; echo "ROLLBACK DEMO PASSED"
}
# MLflow prints a colored UserWarning with an absolute path: drop it so the saved output has no local paths
main 2>&1 | grep -v -e "UserWarning" -e "color_warning(" | tee "$OUT"
exit "${PIPESTATUS[0]}"
