"""submission details on source aliases

Revision ID: a4c7e2f9b1d3
Revises: f3b9d1c4a2e6
Create Date: 2026-12-21 10:00:00.000000

An identical text submitted again is merged into the existing comment (multiplicity + 1) and recorded as a
source alias. Until now the alias kept only the dataset and record id, so the later submission's policy
section, collection channel and submission date were lost. These three nullable columns keep them. Existing
rows are unchanged (the values of earlier merged submissions were never stored and cannot be recovered).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a4c7e2f9b1d3'
down_revision: Union[str, Sequence[str], None] = 'f3b9d1c4a2e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('comment_source_aliases') as b:
        b.add_column(sa.Column('policy_section_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('collection_channel', sa.String(length=100), nullable=True))
        b.add_column(sa.Column('submitted_at', sa.String(length=50), nullable=True))
        b.create_foreign_key('fk_comment_source_aliases_policy_section_id', 'policy_sections',
                             ['policy_section_id'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('comment_source_aliases') as b:
        b.drop_constraint('fk_comment_source_aliases_policy_section_id', type_='foreignkey')
        b.drop_column('submitted_at')
        b.drop_column('collection_channel')
        b.drop_column('policy_section_id')
