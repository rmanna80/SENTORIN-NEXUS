"""Database-level append-only enforcement for the audit and chain-of-custody logs.

Installed by the Alembic migration and by development bootstrap. UPDATE and DELETE on
these tables are rejected by the database itself, so application bugs (or a compromised
application account without DDL rights) cannot rewrite history. A database superuser can
still drop the triggers; the hash chains make that detectable."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

TABLES = ("audit_events", "chain_of_custody_events")
CHECKPOINT_TABLES = ("audit_checkpoints",)  # added by migration 0005
ALL_TABLES = TABLES + CHECKPOINT_TABLES


def install_append_only(conn: Connection, tables: tuple[str, ...] = TABLES) -> None:
    dialect = conn.dialect.name
    for t in tables:
        if dialect == "sqlite":
            for op in ("UPDATE", "DELETE"):
                conn.execute(text(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                                  f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END"))
        elif dialect == "postgresql":
            conn.execute(text("CREATE OR REPLACE FUNCTION nexus_append_only() RETURNS trigger AS $$ "
                              "BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"))
            conn.execute(text(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}"))
            conn.execute(text(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
                              "FOR EACH ROW EXECUTE FUNCTION nexus_append_only()"))


def remove_append_only(conn: Connection, tables: tuple[str, ...] = TABLES) -> None:
    dialect = conn.dialect.name
    for t in tables:
        if dialect == "sqlite":
            for op in ("update", "delete"):
                conn.execute(text(f"DROP TRIGGER IF EXISTS {t}_no_{op}"))
        elif dialect == "postgresql":
            conn.execute(text(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}"))
