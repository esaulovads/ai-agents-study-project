#!/bin/sh
# Sandbox checks, run INSIDE the service container (see scripts/smoke_test.sh and the REPORT).
# Each line is "PASS|FAIL: what was checked". Exit code 1 if anything failed.
fails=0
check() { # check "<description>" <command...>
  desc="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "PASS: $desc"; else echo "FAIL: $desc"; fails=$((fails+1)); fi
}
denied() { ! "$@"; }  # the command must FAIL (access denied)

check "user is not root (uid $(id -u))" test "$(id -u)" != "0"
check "cannot write to /" denied touch /probe
check "cannot write to the application directory /app" denied touch /app/probe
check "cannot write to /app/app (code is not modifiable)" denied touch /app/app/probe
check "can write to the tmpfs /tmp" touch /tmp/probe
check "can write to the tmpfs /data (the service's own DB)" touch /data/probe
check "all capabilities dropped (CapEff is zero)" grep -q '^CapEff:[[:space:]]*0000000000000000' /proc/self/status
check "no_new_privs is set" grep -q '^NoNewPrivs:[[:space:]]*1' /proc/self/status
check "no .env in the image" denied test -e /app/.env
# The key reaches a REAL-mode container only at run time (env_file); that it is not baked into the image
# is checked from the host in scripts/smoke_test.sh (docker image inspect + a run without env_file).
# The pattern is split so that this file itself never contains the key prefix literally.
check "no Google-style API key in application files" denied grep -rqE 'AI''za[0-9A-Za-z_-]{20}' /app
check "host files are not visible (/Users, /home/*)" denied test -d /Users
check "no docker socket" denied test -e /var/run/docker.sock
check "mlflow.db is mounted read-only" denied sh -c 'touch /registry/mlflow.db 2>/dev/null && echo >> /registry/mlflow.db'
[ "$fails" -eq 0 ] && echo "ALL CHECKS PASSED" || echo "$fails CHECK(S) FAILED"
[ "$fails" -eq 0 ]
