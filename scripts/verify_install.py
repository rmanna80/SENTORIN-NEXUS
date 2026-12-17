#!/usr/bin/env python3
"""Check that an installation is intact. Read-only.

    python scripts/verify_install.py            # human-readable; exit code 1 if anything fails
    python scripts/verify_install.py --json     # machine-readable (used to compare before/after a migration or restore)

Checks: the database is at the newest schema version; the audit log's hash chain verifies; every evidence item's
custody chain verifies; every stored original can be read (decrypted) and still matches the SHA-256 recorded when
it was received. Also prints a row count per table so two installations can be compared.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, inspect, select, text  # noqa: E402

from nexus_core.db import get_engine, session_factory  # noqa: E402
from nexus_core.models import Base, Evidence  # noqa: E402
from nexus_core.storage import Vault  # noqa: E402
from security.audit import verify_audit_chain, verify_custody_chain  # noqa: E402
from security.checkpoints import verify_checkpoints  # noqa: E402


def newest_revision() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))).get_current_head() or ""


def run() -> dict:
    eng = get_engine()
    out: dict = {"problems": []}
    with session_factory()() as db:
        tables = set(inspect(eng).get_table_names())
        out["schema_revision"] = db.execute(text("select version_num from alembic_version")).scalar() if "alembic_version" in tables else None
        out["newest_revision"] = newest_revision()
        if out["schema_revision"] != out["newest_revision"]:
            out["problems"].append(f"schema is at {out['schema_revision']}, code expects {out['newest_revision']}: run 'alembic upgrade head'")
        missing = sorted(t for t in Base.metadata.tables if t not in tables)
        if missing:
            out["problems"].append(f"missing tables: {missing}")
        out["rows"] = {t: db.execute(select(func.count()).select_from(Base.metadata.tables[t])).scalar() for t in sorted(Base.metadata.tables) if t in tables}
        a = verify_audit_chain(db)
        out["audit_chain"] = a
        if not a["ok"]:
            out["problems"].append(f"audit chain broken at seq {a.get('broken_at_seq')}")
        vault, bad_chain, bad_hash, unreadable, n = Vault(), [], [], [], 0
        for ev in db.execute(select(Evidence).order_by(Evidence.case_id, Evidence.evidence_number)).scalars():
            n += 1
            if not verify_custody_chain(db, ev.id)["ok"]:
                bad_chain.append(ev.evidence_number)
            ok, actual = vault.verify_original(ev.storage_key, ev.sha256)
            if not ok:
                (unreadable if actual.startswith("unreadable") else bad_hash).append(ev.evidence_number)
        out["evidence"] = {"items": n, "custody_chains_broken": bad_chain, "hash_mismatch": bad_hash, "unreadable": unreadable}
        formats: dict[str, int] = {}
        for key in vault.object_keys():
            f = vault.format_of(key)
            formats[f] = formats.get(f, 0) + 1
        out["vault_formats"] = formats
        if vault.encrypted and (formats.get("plaintext") or formats.get("nxv1")):
            out["problems"].append(f"vault objects not yet in the current format: {formats} (run scripts/vault_reencrypt.py)")
        cp = verify_checkpoints(db)
        out["audit_checkpoints"] = cp
        if not cp["ok"]:
            out["problems"].append(f"signed audit checkpoints do not match: {cp['problem']}")
        for label, items in (("custody chain broken", bad_chain), ("original does not match its recorded hash", bad_hash), ("original cannot be read", unreadable)):
            if items:
                out["problems"].append(f"{label}: {items[:10]}{' ...' if len(items) > 10 else ''}")
    out["ok"] = not out["problems"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = run()
    if a.json:
        print(json.dumps(r, indent=1, default=str))
    else:
        print(f"schema revision      {r['schema_revision']} (code expects {r['newest_revision']})")
        print(f"audit log            {r['audit_chain'].get('checked', '?')} events, chain {'intact' if r['audit_chain']['ok'] else 'BROKEN'}")
        e = r["evidence"]
        print(f"evidence             {e['items']} originals read back; {len(e['hash_mismatch'])} hash mismatches, {len(e['unreadable'])} unreadable, {len(e['custody_chains_broken'])} broken custody chains")
        print(f"rows                 {sum(r['rows'].values())} in {len(r['rows'])} tables")
        for p in r["problems"]:
            print("PROBLEM:", p)
        print("RESULT:", "intact" if r["ok"] else "NOT intact")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
