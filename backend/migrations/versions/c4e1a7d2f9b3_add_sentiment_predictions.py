"""add sentiment predictions

Revision ID: c4e1a7d2f9b3
Revises: b0dbe0834556
Create Date: 2026-12-12 12:00:00.000000

Adds the sentiment_predictions table (tone from a pretrained model, kept
separate from stance). The new "sentiment" ModelComponent value needs no
DDL: enums are stored as plain VARCHAR with no CHECK constraint
(native_enum=False, see docs/backend/DATABASE_COMPATIBILITY.md), and
"sentiment" fits the existing column length.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4e1a7d2f9b3'
down_revision: Union[str, Sequence[str], None] = 'b0dbe0834556'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('sentiment_predictions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('comment_id', sa.Integer(), nullable=False),
    sa.Column('label', sa.Enum('Positive', 'Negative', 'Neutral', name='sentimentlabel', native_enum=False), nullable=False),
    sa.Column('score', sa.Float(), nullable=False),
    sa.Column('model_version_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], ),
    sa.ForeignKeyConstraint(['model_version_id'], ['model_versions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('comment_id', 'model_version_id', name='uq_sentiment_once_per_model')
    )
    op.create_index(op.f('ix_sentiment_predictions_comment_id'), 'sentiment_predictions', ['comment_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_sentiment_predictions_comment_id'), table_name='sentiment_predictions')
    op.drop_table('sentiment_predictions')
