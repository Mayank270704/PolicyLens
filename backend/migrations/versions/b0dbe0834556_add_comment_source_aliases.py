"""add comment source aliases

Revision ID: b0dbe0834556
Revises: 91d0b35d3fb2
Create Date: 2026-11-27 17:33:58.318236

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b0dbe0834556'
down_revision: Union[str, Sequence[str], None] = '91d0b35d3fb2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('comment_source_aliases',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('comment_id', sa.Integer(), nullable=False),
    sa.Column('source_dataset', sa.String(length=200), nullable=False),
    sa.Column('source_record_id', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('comment_id', 'source_dataset', 'source_record_id', name='uq_comment_source_alias')
    )
    op.create_index(op.f('ix_comment_source_aliases_comment_id'), 'comment_source_aliases', ['comment_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_comment_source_aliases_comment_id'), table_name='comment_source_aliases')
    op.drop_table('comment_source_aliases')
