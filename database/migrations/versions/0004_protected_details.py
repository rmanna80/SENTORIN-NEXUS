"""protected details (redaction)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17 06:40:00
"""
from alembic import op
import sqlalchemy as sa

import nexus_core.models


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('protected_details',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('text', sa.String(length=300), nullable=False),
    sa.Column('category', sa.String(length=30), nullable=False),
    sa.Column('note', sa.String(length=300), nullable=False),
    sa.Column('created_by_id', sa.String(length=36), nullable=False),
    sa.Column('created_at', nexus_core.models.UTCDateTime(timezone=True), nullable=False),
    sa.Column('removed_at', nexus_core.models.UTCDateTime(timezone=True), nullable=True),
    sa.Column('removed_by_id', sa.String(length=36), nullable=True),
    sa.Column('org_id', sa.String(length=36), nullable=False),
    sa.Column('case_id', sa.String(length=36), nullable=False),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], ),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('protected_details', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_protected_details_case_id'), ['case_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_protected_details_created_by_id'), ['created_by_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_protected_details_org_id'), ['org_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('protected_details', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_protected_details_org_id'))
        batch_op.drop_index(batch_op.f('ix_protected_details_created_by_id'))
        batch_op.drop_index(batch_op.f('ix_protected_details_case_id'))
    op.drop_table('protected_details')
