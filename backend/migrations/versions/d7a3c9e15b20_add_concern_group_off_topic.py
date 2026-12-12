"""add concern_groups.is_off_topic

Revision ID: d7a3c9e15b20
Revises: c4e1a7d2f9b3
Create Date: 2026-12-12 18:00:00.000000

Marks the group of comments set aside as off-topic (low similarity to the
policy text) before clustering. Existing groups default to false.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd7a3c9e15b20'
down_revision: Union[str, Sequence[str], None] = 'c4e1a7d2f9b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('concern_groups') as batch_op:
        batch_op.add_column(sa.Column('is_off_topic', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('concern_groups') as batch_op:
        batch_op.drop_column('is_off_topic')
