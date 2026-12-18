"""Start-up against a database left behind by an update (`git pull` without `alembic upgrade head`).

0.9.0 added a table and a column. A development start-up created the table directly, the column was never added,
`alembic upgrade head` then failed on the existing table, and every sign-in failed with a server error that the
browser reported as "cannot reach the API". Each step of that is checked here, in a separate process per database so
that settings and the engine are those of that database.
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

LEFT_BEHIND = """
from alembic import command
from nexus_core.db import create_all
from nexus_core.schema import alembic_config
command.upgrade(alembic_config(), "0004")   # the database as 0.8.0 left it
create_all()                                 # what a development start of 0.9.0 then did to it
"""


# Rows that refer to users, as any installation with a case has. The first 0006 rebuilt the users table on SQLite,
# which foreign keys refuse while such rows exist; the tests that ran it before had no cases.
ROWS = [
    "insert into organizations (id, name, created_at) values ('o1', 'Fictional PD', '2026-01-01')",
    "insert into roles (id, name, description) values ('r1', 'investigator', '')",
    "insert into users (id, org_id, email, full_name, password_hash, role_id, is_active, mfa_enabled, failed_attempts, "
    "token_version, created_at) values ('u1', 'o1', 'a@example.org', 'A', 'x', 'r1', 1, 0, 0, 0, '2026-01-01')",
    "insert into cases (id, org_id, case_number, title, description, category, status, context, is_synthetic, "
    "evidence_seq, created_by, created_at, updated_at) values ('c1', 'o1', 'C-1', 'T', '', 'general', 'open', '', 1, 0, "
    "'u1', '2026-01-01', '2026-01-01')",
    "insert into case_memberships (id, case_id, user_id, access, added_by, created_at) "
    "values ('m1', 'c1', 'u1', 'lead', 'u1', '2026-01-01')",
]
WITH_A_CASE = f"""
import sqlite3
from alembic import command
from nexus_core.config import get_settings
from nexus_core.schema import alembic_config
command.upgrade(alembic_config(), "0004")
con = sqlite3.connect(get_settings().data_dir / "nexus.db")
for statement in {ROWS!r}:
    con.execute(statement)
con.commit()
"""


def _counts(tmp_path) -> dict:
    con = sqlite3.connect(tmp_path / "nexus.db")
    return {t: con.execute(f"select count(*) from {t}").fetchone()[0] for t in ("users", "cases", "case_memberships")}


def _run(tmp_path, code: str, **env_over: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "NEXUS_DATA_DIR": str(tmp_path), "NEXUS_DATABASE_URL": "", "PYTHONPATH": str(ROOT),
           "NEXUS_ENV": "development", **env_over}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def _state(tmp_path) -> tuple[str, bool]:
    con = sqlite3.connect(tmp_path / "nexus.db")
    rev = con.execute("select version_num from alembic_version").fetchone()[0]
    return rev, "totp_last_step" in [r[1] for r in con.execute("pragma table_info(users)")]


def test_development_start_brings_a_left_behind_database_up_to_date(tmp_path):
    r = _run(tmp_path, LEFT_BEHIND + "from nexus_core.schema import prepare_schema, head_revision\nprepare_schema()\nprint(head_revision())")
    assert r.returncode == 0, r.stderr[-2000:]
    assert _state(tmp_path) == (r.stdout.split()[-1], True)


def test_alembic_upgrade_also_works_on_that_database(tmp_path):
    r = _run(tmp_path, LEFT_BEHIND)
    assert r.returncode == 0, r.stderr[-2000:]
    up = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, capture_output=True, text=True,
                        env={**os.environ, "NEXUS_DATA_DIR": str(tmp_path), "NEXUS_DATABASE_URL": "", "PYTHONPATH": str(ROOT)})
    assert up.returncode == 0, up.stderr[-2000:]
    assert _state(tmp_path)[1]


def test_production_refuses_to_start_on_a_database_behind_the_code(tmp_path):
    r = _run(tmp_path, "from alembic import command\nfrom nexus_core.schema import alembic_config, prepare_schema\n"
                       "command.upgrade(alembic_config(), '0004')\nprepare_schema()", NEXUS_ENV="production")
    assert r.returncode != 0
    assert "refusing to start" in r.stderr and "revision 0004" in r.stderr and "alembic upgrade head" in r.stderr
    assert _state(tmp_path) == ("0004", False)      # starting never changes a production schema


def test_a_fresh_development_database_is_recorded_at_the_current_revision(tmp_path):
    r = _run(tmp_path, "from nexus_core.schema import prepare_schema, head_revision\nprepare_schema()\nprint(head_revision())")
    assert r.returncode == 0, r.stderr[-2000:]
    assert _state(tmp_path) == (r.stdout.split()[-1], True)   # so the next update can be applied in place


def test_server_errors_reach_the_browser_as_errors(client, monkeypatch):
    """A 500 without CORS headers is reported by the browser as a network failure ("cannot reach the API")."""
    from apps.api.routers import admin

    def broken(*a, **k):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(admin, "datetime", type("D", (), {"now": staticmethod(broken)}))
    r = client.get("/api/v1/system/health", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 500
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert r.json()["error"]["code"] == "internal_error"


def test_an_installation_with_cases_upgrades_without_losing_rows(tmp_path):
    r = _run(tmp_path, WITH_A_CASE + "from nexus_core.schema import prepare_schema, head_revision\nprepare_schema()\nprint(head_revision())")
    assert r.returncode == 0, r.stderr[-2000:]
    assert _state(tmp_path) == (r.stdout.split()[-1], True)
    assert _counts(tmp_path) == {"users": 1, "cases": 1, "case_memberships": 1}
    assert sqlite3.connect(tmp_path / "nexus.db").execute("pragma foreign_key_check").fetchall() == []


def test_a_database_left_by_the_failed_rebuild_is_repaired(tmp_path):
    """The state the first 0006 left: revision 0005 and a `_alembic_tmp_users` copy beside the intact users table."""
    left = WITH_A_CASE + (
        "command.upgrade(alembic_config(), '0005')\n"
        "con.execute('create table _alembic_tmp_users as select * from users')\n"
        "con.commit()\n"
        "from nexus_core.schema import prepare_schema, head_revision\n"
        "prepare_schema()\n"
        "print(head_revision())\n")
    r = _run(tmp_path, left)
    assert r.returncode == 0, r.stderr[-2000:]
    assert _state(tmp_path) == (r.stdout.split()[-1], True)
    con = sqlite3.connect(tmp_path / "nexus.db")
    assert con.execute("select count(*) from sqlite_master where name = '_alembic_tmp_users'").fetchone()[0] == 0
    assert _counts(tmp_path) == {"users": 1, "cases": 1, "case_memberships": 1}
