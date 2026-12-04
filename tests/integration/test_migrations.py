"""The Alembic migrations, not create_all(), are what deployments run: they must build the same schema as the models."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_migrations_build_the_model_schema_and_install_append_only_guards(tmp_path):
    env = {**os.environ, "NEXUS_DATA_DIR": str(tmp_path), "NEXUS_DATABASE_URL": "", "PYTHONPATH": str(ROOT)}
    up = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert up.returncode == 0, up.stderr[-1500:]
    check = subprocess.run([sys.executable, "-m", "alembic", "check"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert check.returncode == 0 and "No new upgrade operations detected" in check.stdout + check.stderr, check.stdout + check.stderr
    import sqlite3

    con = sqlite3.connect(tmp_path / "nexus.db")
    triggers = {r[0] for r in con.execute("select name from sqlite_master where type='trigger'")}
    assert {"audit_events_no_update", "audit_events_no_delete", "chain_of_custody_events_no_update", "chain_of_custody_events_no_delete"} <= triggers
    down = subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert down.returncode == 0, down.stderr[-1500:]
    assert [r[0] for r in sqlite3.connect(tmp_path / "nexus.db").execute("select name from sqlite_master where type='table' and name != 'alembic_version'")] == []
