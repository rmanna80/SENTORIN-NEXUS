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
