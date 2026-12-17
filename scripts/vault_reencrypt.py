#!/usr/bin/env python3
"""Re-encrypt the vault: legacy objects into NXV2 under the current key, and re-wrap after a key change.

    python scripts/vault_reencrypt.py --dry-run   # count what would change; change nothing
    python scripts/vault_reencrypt.py             # do it (stop the workers first; take a backup first)

Changing the vault key: generate a new one, set it as NEXUS_VAULT_KEY, put the old one in NEXUS_VAULT_PREVIOUS_KEYS,
run this, check `python scripts/verify_install.py`, then remove the old key from NEXUS_VAULT_PREVIOUS_KEYS.
Every original is decrypted again and compared with its recorded SHA-256 before the old file is replaced."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nexus_core.db import session_factory  # noqa: E402
from nexus_core.storage import Vault  # noqa: E402
from nexus_core.vault_maintenance import reencrypt  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    with session_factory()() as db:
        result = reencrypt(db, Vault(), dry_run=args.dry_run)
    print(json.dumps(result, indent=1))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
