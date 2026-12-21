"""add import_runs and submitter_contacts

Revision ID: e8f2a6b41c07
Revises: d7a3c9e15b20
Create Date: 2026-12-19 18:00:00.000000

Both tables were added to the models without a migration, so a database built from the migration chain
lacked them while one made by Base.metadata.create_all had them. Each table is created only if it is
missing, so databases of either origin reach the same schema.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e8f2a6b41c07'
down_revision: Union[str, Sequence[str], None] = 'd7a3c9e15b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _missing(name: str) -> bool:
    return name not in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _missing('import_runs'):
        op.create_table('import_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('policy_document_id', sa.Integer(), nullable=False),
        sa.Column('import_type', sa.String(length=30), nullable=False),
        sa.Column('source_label', sa.String(length=500), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('total_rows', sa.Integer(), nullable=False),
        sa.Column('created_count', sa.Integer(), nullable=False),
        sa.Column('updated_count', sa.Integer(), nullable=False),
        sa.Column('skipped_count', sa.Integer(), nullable=False),
        sa.Column('error_count', sa.Integer(), nullable=False),
        sa.Column('errors', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['policy_document_id'], ['policy_documents.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
    if _missing('submitter_contacts'):
        op.create_table('submitter_contacts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('comment_id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=True),
        sa.Column('display_name', sa.String(length=200), nullable=True),
        sa.Column('consent_to_contact', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('comment_id')
        )


def downgrade() -> None:
    op.drop_table('submitter_contacts')
    op.drop_table('import_runs')
