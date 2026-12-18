#!/usr/bin/env python3
"""Create a user from the command line (e.g. the first administrator).

    python scripts/create_user.py admin@dept.example "Full Name" admin --org "My Department"
The password is read from the NEXUS_NEW_USER_PASSWORD environment variable or prompted for."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from nexus_core.db import session_scope  # noqa: E402
from nexus_core.models import Organization, Role, User  # noqa: E402
from nexus_core.schema import prepare_schema  # noqa: E402
from security.audit import audit  # noqa: E402
from security.authn import hash_password, validate_password_policy  # noqa: E402
from security.authorization import ROLE_MATRIX, seed_roles  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("email")
    ap.add_argument("full_name")
    ap.add_argument("role", choices=sorted(ROLE_MATRIX))
    ap.add_argument("--org", default="Default Organization")
    a = ap.parse_args()
    pw = os.environ.get("NEXUS_NEW_USER_PASSWORD") or getpass.getpass("Password: ")
    problem = validate_password_policy(pw)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    prepare_schema()   # brings a development database up to date first; refuses if a production one is behind
    with session_scope() as db:
        seed_roles(db)
        if db.execute(select(User).where(User.email == a.email.lower())).scalar_one_or_none():
            print("user already exists", file=sys.stderr)
            return 1
        org = db.execute(select(Organization).where(Organization.name == a.org)).scalar_one_or_none()
        if org is None:
            org = Organization(name=a.org)
            db.add(org)
            db.flush()
        role = db.execute(select(Role).where(Role.name == a.role)).scalar_one()
        u = User(org_id=org.id, email=a.email.lower(), full_name=a.full_name, password_hash=hash_password(pw), role_id=role.id)
        db.add(u)
        db.flush()
        audit(db, actor="cli", action="user.create", org_id=org.id, target_type="user", target_id=u.id, detail={"role": a.role})
    print(f"created {a.email} ({a.role}) in '{a.org}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
