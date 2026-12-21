from __future__ import annotations

from typing import Optional

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base, TimestampMixin


class AuditEvent(Base, TimestampMixin):
    """Append-only record of an administrative action (consultation created/published/closed, document
    uploaded, dataset imported, analysis requested, account changes, failed sign-ins). `details` holds ids,
    counts and field names only: never comment text, passwords or tokens (services/audit.py)."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(200), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    policy_document_id: Mapped[Optional[int]] = mapped_column(ForeignKey("policy_documents.id"), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
