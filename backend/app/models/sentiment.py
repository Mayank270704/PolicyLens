from __future__ import annotations

from sqlalchemy import Float, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.models.base import Base, TimestampMixin, str_enum
from backend.app.models.enums import SentimentLabel


class SentimentPrediction(Base, TimestampMixin):
    """Model-predicted tone for one comment, produced by a pretrained
    sentiment model (see ml/pipeline/sentiment.py).

    Kept in its own table, deliberately separate from StancePrediction:
    sentiment is tone, not stance, and must never be read as a stance
    label (ml/indian_stance/data_loader.py refuses sentiment values as
    stance ground truth for the same reason). Every row is machine output,
    so model_version_id is mandatory -- there is no human sentiment path.

    One row per (comment, model version): re-running the same model is
    idempotent, while a new model version adds new rows instead of
    overwriting history."""

    __tablename__ = "sentiment_predictions"
    __table_args__ = (
        UniqueConstraint("comment_id", "model_version_id", name="uq_sentiment_once_per_model"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id"), nullable=False, index=True)
    label: Mapped[SentimentLabel] = mapped_column(str_enum(SentimentLabel), nullable=False)
    # The model's probability for `label` (softmax output, uncalibrated).
    score: Mapped[float] = mapped_column(Float, nullable=False)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), nullable=False)

    model_version: Mapped["ModelVersion"] = relationship()  # noqa: F821
