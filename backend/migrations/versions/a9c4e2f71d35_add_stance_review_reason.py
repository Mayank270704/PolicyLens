"""stance_predictions.review_reason: a model's request for human review (experimental Ollama provider).

Additive and backward compatible: one nullable column. Existing rows (human labels, TF-IDF and zero-shot
predictions, historical Unclear) are untouched and get NULL, which means "no review requested".

Revision ID: a9c4e2f71d35
Revises: a4c7e2f9b1d3
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9c4e2f71d35'
down_revision: Union[str, Sequence[str], None] = 'a4c7e2f9b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("stance_predictions") as batch:
        batch.add_column(sa.Column("review_reason", sa.String(length=40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("stance_predictions") as batch:
        batch.drop_column("review_reason")
