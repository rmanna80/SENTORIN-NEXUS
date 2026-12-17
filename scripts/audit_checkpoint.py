#!/usr/bin/env python3
"""Sign, verify or export audit checkpoints.

    python scripts/audit_checkpoint.py            # sign a checkpoint now (if anything changed)
    python scripts/audit_checkpoint.py --verify   # check the audit chain and every checkpoint; exit 1 if broken
    python scripts/audit_checkpoint.py --export   # print the newest checkpoint as JSON, to keep write-once

The worker signs checkpoints by itself every NEXUS_CHECKPOINT_MINUTES; this is for operators and backups."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nexus_core.db import session_scope  # noqa: E402
from security.audit import verify_audit_chain  # noqa: E402
from security.checkpoints import configured_signer, create_checkpoint, export_latest, verify_checkpoints  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--export", action="store_true")
    args = ap.parse_args()
    with session_scope() as db:
        if args.export:
            latest = export_latest(db)
            if latest is None:
                print("no checkpoint has been signed yet", file=sys.stderr)
                return 1
            print(json.dumps(latest, indent=1))
            return 0
        if args.verify:
            chain, checkpoints = verify_audit_chain(db), verify_checkpoints(db)
            print(json.dumps({"audit_chain": chain, "checkpoints": checkpoints}, indent=1))
            return 0 if chain["ok"] and checkpoints["ok"] else 1
        signer = configured_signer()
        if signer is None:
            print("NEXUS_AUDIT_SIGNING_KEY is not set (scripts/generate_signing_key.py makes one)", file=sys.stderr)
            return 1
        c = create_checkpoint(db, signer)
        print(f"checkpoint {c.seq} signed at {c.signed_at}" if c else "nothing changed since the last checkpoint")
        return 0


if __name__ == "__main__":
    sys.exit(main())
