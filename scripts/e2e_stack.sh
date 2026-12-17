#!/usr/bin/env bash
# Start an isolated API + worker + web stack for end-to-end tests, with one investigator account.
# Usage: scripts/e2e_stack.sh start|stop     (data in $NEXUS_E2E_DIR, default /tmp/nexus-e2e)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="${NEXUS_E2E_DIR:-/tmp/nexus-e2e}"
export NEXUS_DATA_DIR="$DIR/data" NEXUS_ENV=development NEXUS_CORS_ORIGINS="http://localhost:3000" NEXUS_WORKER_POLL_SECONDS=0.3
export E2E_EMAIL="${E2E_EMAIL:-investigator@e2e.local}" E2E_PASSWORD="${E2E_PASSWORD:-E2e-Investigator-Pass-1}"
cd "$ROOT"
case "${1:-start}" in
  start)
    "$0" stop >/dev/null 2>&1 || true
    rm -rf "$DIR"; mkdir -p "$DIR/data"
    NEXUS_NEW_USER_PASSWORD="$E2E_PASSWORD" python3 scripts/create_user.py "$E2E_EMAIL" "E2E Investigator" supervisor --org "E2E Org"
    NEXUS_NEW_USER_PASSWORD="$E2E_PASSWORD" python3 scripts/create_user.py "admin@e2e.local" "E2E Admin" admin --org "E2E Org"
    setsid nohup python3 -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000 >"$DIR/api.log" 2>&1 </dev/null & echo $! >"$DIR/api.pid"
    setsid nohup python3 -m apps.worker >"$DIR/worker.log" 2>&1 </dev/null & echo $! >"$DIR/worker.pid"
    ( cd apps/web && { [ -d .next ] || NEXT_TELEMETRY_DISABLED=1 npx next build >/dev/null 2>&1; } )
    setsid nohup node "$ROOT/apps/web/node_modules/next/dist/bin/next" start "$ROOT/apps/web" -p 3000 >"$DIR/web.log" 2>&1 </dev/null &
    echo $! >"$DIR/web.pid"
    for i in $(seq 1 60); do curl -sf --max-time 3 http://127.0.0.1:8000/api/v1/system/health >/dev/null && curl -sf --max-time 3 http://127.0.0.1:3000/login >/dev/null && break; sleep 1; done
    echo "stack up: api :8000, web :3000, data $DIR" ;;
  stop)
    # each process was started with setsid, so it leads its own process group: stopping the group also stops the
    # "next-server (vX)" child that next start forks (pkill -x next-server never matched that truncated name)
    for s in api worker web; do [ -f "$DIR/$s.pid" ] && kill -- "-$(cat "$DIR/$s.pid")" 2>/dev/null || true; done ;;
esac
