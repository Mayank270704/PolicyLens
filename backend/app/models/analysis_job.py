from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base, TimestampMixin


class AnalysisJob(Base, TimestampMixin):
    """One request to run the analysis pipeline (ml/pipeline/analyze_policy.py) for a consultation, run by
    the API's background worker (services/analysis_jobs.py).

    status: queued -> running -> completed | partial | failed; a job still queued or running when the
    application stops is marked interrupted at the next start. `stages` records what each pipeline step
    actually did (completed, skipped because a model is unavailable, failed), as reported by the pipeline
    itself; nothing here is estimated. Job rows are never deleted: they are the analysis audit trail."""

    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_document_id: Mapped[int] = mapped_column(ForeignKey("policy_documents.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    requested_by: Mapped[str] = mapped_column(String(200), nullable=False)
    options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    stages: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    comment_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # comments when the job started
    worker: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
