"""TOTP secrets sealed under the vault key; each code accepted once

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17 15:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('totp_secret', existing_type=sa.String(length=64), type_=sa.String(length=200), existing_nullable=True)
        batch_op.add_column(sa.Column('totp_last_step', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    # The column stays 200 wide: sealed secrets would not fit in 64, and the earlier code reads a wider column fine.
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('totp_last_step')
