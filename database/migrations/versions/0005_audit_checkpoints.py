"""signed audit checkpoints

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-17 14:00:00
"""
from alembic import op
import sqlalchemy as sa

from nexus_core.guards import CHECKPOINT_TABLES, install_append_only, remove_append_only


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A development start-up of 0.9.0 on a database still at 0004 created this table directly (create_all) before
    # this migration ran; it is the same table, so keep it and its rows.
    if "audit_checkpoints" in sa.inspect(op.get_bind()).get_table_names():
        install_append_only(op.get_bind(), CHECKPOINT_TABLES)
        return
    op.create_table('audit_checkpoints',
    sa.Column('seq', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('audit_seq', sa.Integer(), nullable=False),
    sa.Column('audit_head', sa.String(length=64), nullable=False),
    sa.Column('custody_seq', sa.Integer(), nullable=False),
    sa.Column('custody_root', sa.String(length=64), nullable=False),
    sa.Column('custody_chains', sa.Integer(), nullable=False),
    sa.Column('prev_checkpoint_digest', sa.String(length=64), nullable=False),
    sa.Column('signed_at', sa.String(length=40), nullable=False),
    sa.Column('key_id', sa.String(length=16), nullable=False),
    sa.Column('signature', sa.String(length=200), nullable=False),
    sa.PrimaryKeyConstraint('seq'),
    sa.UniqueConstraint('id')
    )
    install_append_only(op.get_bind(), CHECKPOINT_TABLES)


def downgrade() -> None:
    remove_append_only(op.get_bind(), CHECKPOINT_TABLES)
    op.drop_table('audit_checkpoints')
