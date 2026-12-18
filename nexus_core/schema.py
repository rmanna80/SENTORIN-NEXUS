"""Keeps the database schema in step with the code when NEXUS starts.

Deployments run Alembic (the container does `alembic upgrade head` before the API starts); development installations
also create missing tables directly, for convenience. The two met badly after a `git pull` without
`alembic upgrade head`: create_all made the new tables, did not add the new columns to existing ones, and the
migration that would have done both then failed because its table already existed. Every sign-in failed with a
server error, which the browser reported as "cannot reach the API".

So, at start-up:
* production checks that the database is at the code's revision and refuses to start, with the command to run, if
  it is not. Its schema never changes as a side effect of starting.
* development upgrades a database Alembic manages before creating anything, then creates what is missing, checks
  that no column is missing, and records the revision so the next update can be applied the same way.
"""
from __future__ import annotations

import logging
import os

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from .config import REPO_ROOT, Settings, get_settings
from .db import Base, create_all, get_engine

log = logging.getLogger("nexus.schema")


def alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))   # works from any directory
    return cfg


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    assert head, "no migrations found"
    return head


def current_revision() -> str | None:
    with get_engine().connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def missing_columns() -> list[str]:
    """Columns the models have and the database lacks, for tables that exist."""
    insp = inspect(get_engine())
    tables = set(insp.get_table_names())
    out = []
    for t in Base.metadata.sorted_tables:
        if t.name in tables:
            have = {c["name"] for c in insp.get_columns(t.name)}
            out += [f"{t.name}.{c.name}" for c in t.columns if c.name not in have]
    return out


def behind_message(current: str | None, head: str) -> str:
    return (f"the database schema is at revision {current or 'none'} and this version of NEXUS needs {head}. "
            "Back up, then run: alembic upgrade head")


def prepare_schema(settings: Settings | None = None) -> None:
    s = settings or get_settings()
    head = head_revision()
    if s.env == "production":
        if os.environ.get("NEXUS_AUTO_CREATE_SCHEMA") == "1":      # explicit opt-in, as before: create, never alter
            create_all()
            return
        current = current_revision()
        if current != head:
            raise RuntimeError("refusing to start: " + behind_message(current, head))
        return

    current = current_revision()
    has_tables = "users" in inspect(get_engine()).get_table_names()
    if has_tables and current and current != head:
        log.warning("database schema is at revision %s; upgrading to %s (development start-up does this; "
                    "deployments run alembic upgrade head)", current, head)
        command.upgrade(alembic_config(), "head")
    create_all()
    missing = missing_columns()
    if missing:
        raise RuntimeError(
            "the database lacks columns this version of NEXUS needs (" + ", ".join(missing) + "). It was created "
            "without Alembic, so it cannot be upgraded in place: back up the data directory, then start from an "
            "empty database (alembic upgrade head) and load the cases again")
    if current_revision() != head:
        command.stamp(alembic_config(), "head")   # the schema now matches head; later updates can be applied in place
