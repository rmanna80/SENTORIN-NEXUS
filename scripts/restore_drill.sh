#!/usr/bin/env bash
# Restore drill: prove that a backup of THIS installation can be restored and that the restored copy is intact.
# A backup that has never been restored is a hope, not a backup. Run this after installing and on a schedule.
#
#   scripts/restore_drill.sh <scratch-database-url> [work-dir]
#
# The live installation is read from the environment (NEXUS_DATA_DIR, NEXUS_DATABASE_URL, NEXUS_VAULT_KEY).
# The scratch database must exist and be EMPTY; it and the work dir are only written to, the live system only read.
# PostgreSQL needs pg_dump and psql on PATH. Exit code 0 only if every check passes.
set -euo pipefail
SCRATCH_URL="${1:?usage: restore_drill.sh <scratch-database-url> [work-dir]}"
WORK="${2:-$(mktemp -d /tmp/nexus-drill.XXXXXX)}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"; cd "$HERE"
mkdir -p "$WORK"; BK="$WORK/drill.nxb"; RESTORED="$WORK/restored"
say() { printf '\n== %s\n' "$*"; }

say "1. integrity of the live installation"
python3 scripts/verify_install.py --json > /dev/null || { echo "live installation is NOT intact; fix that first"; python3 scripts/verify_install.py; exit 1; }
say "2. create the backup"
T0=$SECONDS; python3 scripts/backup.py create "$BK"; echo "backup took $((SECONDS - T0)) s"
# The backup signs an audit checkpoint before it dumps (when a signing key is set), so the live figures that the
# restored copy is compared with are taken after it: the restored copy must then have nothing the live system lacks.
python3 scripts/verify_install.py --json > "$WORK/live.json"
ls -l "$BK" | awk '{print "backup size " $5 " bytes"}'
head -c 8 "$BK" | grep -q "NXB1ENC" && echo "archive is encrypted" || echo "WARNING: archive is NOT encrypted (NEXUS_VAULT_KEY is not set)"
say "3. verify the backup file"
python3 scripts/backup.py verify "$BK"
say "4. a damaged copy must be refused"
cp "$BK" "$WORK/damaged.nxb"
python3 - "$WORK/damaged.nxb" <<'PY'
import os, sys
p = sys.argv[1]; n = os.path.getsize(p)
with open(p, "r+b") as f:
    f.seek(n // 2); b = f.read(1); f.seek(n // 2); f.write(bytes([b[0] ^ 0xFF]))
PY
if python3 scripts/backup.py verify "$WORK/damaged.nxb" >/dev/null 2>&1; then echo "FAIL: a damaged backup passed verification"; exit 1; else echo "damaged copy refused, as it should be"; fi
rm -f "$WORK/damaged.nxb"
say "5. restore into the scratch database and an empty directory"
T0=$SECONDS; python3 scripts/backup.py restore "$BK" --data-dir "$RESTORED" --database-url "$SCRATCH_URL"; echo "restore took $((SECONDS - T0)) s"
say "6. integrity of the restored copy"
NEXUS_DATA_DIR="$RESTORED" NEXUS_DATABASE_URL="$SCRATCH_URL" python3 scripts/verify_install.py --json > "$WORK/restored.json" || { NEXUS_DATA_DIR="$RESTORED" NEXUS_DATABASE_URL="$SCRATCH_URL" python3 scripts/verify_install.py; exit 1; }
say "7. compare live and restored"
python3 - "$WORK/live.json" "$WORK/restored.json" <<'PY'
import json, sys
a, b = (json.load(open(p)) for p in sys.argv[1:3])
# The live system may have written audit rows while the backup ran; the restored copy must not have MORE of anything, and evidence must match exactly.
diff = {t: (a["rows"][t], b["rows"].get(t)) for t in a["rows"] if a["rows"][t] != b["rows"].get(t)}
print("evidence originals: live", a["evidence"]["items"], "restored", b["evidence"]["items"])
print("audit events:       live", a["audit_chain"]["checked"], "restored", b["audit_chain"]["checked"])
print("tables with different row counts:", diff or "none")
ok = b["ok"] and a["evidence"]["items"] == b["evidence"]["items"] and a["rows"].get("evidence") == b["rows"].get("evidence") and all(v[1] is not None and v[1] <= v[0] for v in diff.values())
print("RESULT:", "restore drill PASSED" if ok else "restore drill FAILED")
sys.exit(0 if ok else 1)
PY
echo "work files kept in $WORK (delete them when done: they contain case data)"
