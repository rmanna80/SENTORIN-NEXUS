from __future__ import annotations

import sqlalchemy as sa
from alembic import context

from nexus_core import models  # noqa: F401
from nexus_core.config import get_settings
from nexus_core.db import Base, get_engine

target_metadata = Base.metadata


def compare_type(context, inspected_column, metadata_column, inspected_type, metadata_type):
    """SQLite does not enforce VARCHAR lengths, and migrations do not rebuild a table there just to change one (a
    rebuild of a table that other rows refer to fails with foreign keys on; see 0006). So on SQLite a difference in
    length alone between two VARCHARs is not a difference. Everything else uses Alembic's own comparison."""
    if (context.dialect.name == "sqlite" and isinstance(inspected_type, sa.String) and isinstance(metadata_type, sa.String)
            and not isinstance(inspected_type, sa.Text) and not isinstance(metadata_type, sa.Text)):
        return False
    return None


def run_migrations_offline() -> None:
    context.configure(url=get_settings().db_url, target_metadata=target_metadata, literal_binds=True, compare_type=compare_type)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with get_engine().connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=compare_type,
                          render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
