#!/usr/bin/env bash
# Build the Docker images and prove the single-host deployment works, end to end, on this machine.
#
#   scripts/deploy_test.sh            # build, start, test, back up, restore, restart, then remove everything it made
#   scripts/deploy_test.sh --keep     # leave the test stack running (API on :18000, web on :13000)
#
# It uses its own project name, its own volumes, its own throwaway secrets and its own ports, so it does not touch
# an installation already running on this machine. Needs Docker with the compose plugin and network access for the build.
set -uo pipefail
cd "$(dirname "$0")/.."
KEEP=0; [ "${1:-}" = "--keep" ] && KEEP=1
export COMPOSE_PROJECT_NAME=nexus-deploytest NEXUS_API_PORT=18000 NEXUS_WEB_PORT=13000
ENVF="$(mktemp /tmp/nexus-deploytest.XXXXXX.env)"; export NEXUS_ENV_FILE="$ENVF"
rnd() { python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"; }
ADMIN_PW="Adm-$(rnd 9)-Zq1"; USER_PW="Usr-$(rnd 9)-Zq1"
cat > "$ENVF" <<EOF
POSTGRES_PASSWORD=$(rnd 16)
NEXUS_SECRET_KEY=$(rnd 48)
NEXUS_VAULT_KEY=$(python3 -c "import os,base64; print(base64.b64encode(os.urandom(32)).decode())")
NEXUS_AUDIT_SIGNING_KEY=$(openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -outform DER | base64 -w0)
NEXUS_BOOTSTRAP_ADMIN_EMAIL=admin@deploytest.example
NEXUS_BOOTSTRAP_ADMIN_PASSWORD=$ADMIN_PW
NEXUS_BOOTSTRAP_ORG=Deploy Test
NEXUS_CORS_ORIGINS=http://localhost:13000
NEXT_PUBLIC_API_URL=http://localhost:18000
EOF
DC="docker compose --env-file $ENVF"
PASS=0; FAIL=0; FAILED=""
ok()   { PASS=$((PASS + 1)); echo "ok    $1"; }
bad()  { FAIL=$((FAIL + 1)); FAILED="$FAILED; $1"; echo "FAIL  $1"; }
check() { local name="$1"; shift; if "$@" > /tmp/nexus-deploytest.out 2>&1; then ok "$name"; else bad "$name"; tail -n 25 /tmp/nexus-deploytest.out | sed 's/^/      /'; fi; }
finish() {
  code=$?
  if [ "$FAIL" -gt 0 ] || [ "$code" -ne 0 ]; then echo; echo "---- last container logs ----"; $DC logs --tail 40 2>&1 | tail -n 120; fi
  if [ "$KEEP" -eq 0 ]; then $DC down -v --remove-orphans > /dev/null 2>&1; rm -f "$ENVF"; else echo "stack left running; env file $ENVF; remove with: NEXUS_ENV_FILE=$ENVF docker compose -p $COMPOSE_PROJECT_NAME --env-file $ENVF down -v"; fi
  echo; echo "$PASS passed, $FAIL failed${FAILED:+ ($FAILED)}"
  [ "$FAIL" -eq 0 ] && [ "$code" -eq 0 ] && exit 0 || exit 1
}
trap finish EXIT
wait_healthy() { for _ in $(seq 1 90); do [ "$($DC ps api --format '{{.Health}}' 2>/dev/null)" = "healthy" ] && return 0; sleep 2; done; return 1; }
in_api() { $DC exec -T api "$@"; }

echo "== build"
check "images build" $DC build
echo "== start"
check "stack starts" $DC up -d
check "API becomes healthy" wait_healthy
[ "$FAIL" -gt 0 ] && exit 1
check "web answers on its port" curl -fsS -o /dev/null --retry 15 --retry-delay 2 --retry-all-errors "http://127.0.0.1:$NEXUS_WEB_PORT/login"
check "API answers on its port from the host" curl -fsS -o /dev/null "http://127.0.0.1:$NEXUS_API_PORT/api/v1/system/health"

echo "== hardening"
check "API runs as an unprivileged user" sh -c "[ \"\$($DC exec -T api id -u)\" = 10001 ]"
check "container file system is read-only" sh -c "! $DC exec -T api touch /app/should-not-be-writable"
check "worker has no route to the internet" sh -c "! $DC exec -T worker python -c \"import socket; socket.create_connection(('1.1.1.1', 443), 4)\""
check "database is not published to the host" sh -c "! $DC port db 5432"
check "schema is at the newest migration" in_api sh -c "alembic current | grep -q '(head)'"

echo "== use it"
check "create an investigator account" $DC exec -T -e NEXUS_NEW_USER_PASSWORD="$USER_PW" api python scripts/create_user.py investigator@deploytest.example "Deploy Test" supervisor --org "Deploy Test"
check "end-to-end smoke test (upload, processing, search, tasks, briefing, disclosure)" in_api python scripts/smoke_test.py --url http://127.0.0.1:8000 --email investigator@deploytest.example --password "$USER_PW"
check "administrator can sign in and the audit chain verifies" in_api python -c "
import httpx
c = httpx.Client(base_url='http://127.0.0.1:8000/api/v1', timeout=30)
t = c.post('/auth/login', json={'email': 'admin@deploytest.example', 'password': '$ADMIN_PW'}).json()['access_token']
r = c.get('/audit/verify', headers={'Authorization': 'Bearer ' + t}).json()
assert r['ok'], r
print(r['checked'], 'audit events verified')"
check "installation integrity check" in_api python scripts/verify_install.py

echo "== back up and restore"
check "create a scratch database for the drill" $DC exec -T db createdb -U nexus nexus_drill
check "restore drill inside the container" in_api sh -c 'scripts/restore_drill.sh "$(echo "$NEXUS_DATABASE_URL" | sed "s#/nexus\$#/nexus_drill#")" /tmp/drill && rm -rf /tmp/drill'
check "backup written to the backups volume" in_api sh -c "python scripts/backup.py create /backups/deploytest.nxb && python scripts/backup.py verify /backups/deploytest.nxb"

echo "== survive a restart"
check "stop and remove the containers (volumes kept)" $DC down
check "start again" $DC up -d
check "API becomes healthy again" wait_healthy
check "data is still there and intact after the restart" in_api python scripts/verify_install.py
check "the backup file is still on its volume" in_api python scripts/backup.py verify /backups/deploytest.nxb
check "users can still sign in" in_api python -c "
import httpx
r = httpx.post('http://127.0.0.1:8000/api/v1/auth/login', json={'email': 'investigator@deploytest.example', 'password': '$USER_PW'}, timeout=30)
assert r.status_code == 200, r.text"
