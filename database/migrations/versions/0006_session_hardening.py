"""TOTP secrets sealed under the vault key; each code accepted once

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17 15:00:00

On SQLite this migration must not rebuild the users table. The first version did (batch mode), and SQLite, with
foreign keys on, refuses to drop a table that other rows refer to: on any installation with a case it failed with
"FOREIGN KEY constraint failed" and left `_alembic_tmp_users` behind, so every later attempt failed on that table.
SQLite can add a column in place, and it does not enforce VARCHAR lengths, so widening `totp_secret` is not needed
there. A table left behind by the earlier attempt is cleared first.
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

_TMP = "_alembic_tmp_users"


def _sqlite_repair_failed_rebuild(bind) -> None:
    tables = set(sa.inspect(bind).get_table_names())
    if _TMP not in tables:
        return
    if "users" in tables:
        # The rebuild stopped before or at dropping users (a failed statement changes nothing), so users is complete
        # and the temporary table is an unused copy.
        op.execute(sa.text(f"DROP TABLE {_TMP}"))
    else:
        # It stopped after dropping users and before renaming the copy: the copy is the table.
        op.execute(sa.text(f"ALTER TABLE {_TMP} RENAME TO users"))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _sqlite_repair_failed_rebuild(bind)
        if "totp_last_step" not in {c["name"] for c in sa.inspect(bind).get_columns("users")}:
            op.add_column('users', sa.Column('totp_last_step', sa.Integer(), nullable=False, server_default='0'))
        return
    op.alter_column('users', 'totp_secret', existing_type=sa.String(length=64), type_=sa.String(length=200), existing_nullable=True)
    op.add_column('users', sa.Column('totp_last_step', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    # The column stays 200 wide: sealed secrets would not fit in 64, and the earlier code reads a wider column fine.
    if op.get_bind().dialect.name == "sqlite":
        op.execute(sa.text("ALTER TABLE users DROP COLUMN totp_last_step"))   # in place; SQLite 3.35 and later
        return
    op.drop_column('users', 'totp_last_step')
