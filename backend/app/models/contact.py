from __future__ import annotations

from typing import Optional

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base, TimestampMixin


class SubmitterContact(Base, TimestampMixin):
    """Contact details, kept in a table DELIBERATELY SEPARATE from
    `comments` and every research/export/analytics path (requirement:
    "Separation of contact details from research records").

    No code in `services/bulk_export.py`, `services/analytics.py`,
    `services/retrieval.py`, or `scripts/annotation/`'s CSV schema
    references this table, by construction -- a research export built
    from `Comment`/`StancePrediction`/`ConcernGroup` structurally cannot
    leak a contact field that was never selected or joined. It is
    written only by the public feedback form (routers/public.py), and only
    when the citizen ticks the consent box; it is readable only by
    administrators.

    Optional per submission, nullable fields: a comment can exist with no
    contact record at all, which is the expected common case for most
    collection channels (e.g. historical datasets with no submitter
    contact info available at all)."""

    __tablename__ = "submitter_contacts"
    __table_args__ = (UniqueConstraint("comment_id", "submission_ref", name="uq_contact_per_submission"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id"), nullable=False, index=True)
    # The public-portal receipt of the submission these details came with. Identical texts are merged into
    # one Comment (multiplicity), so one comment can carry several submitters' details.
    submission_ref: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    consent_to_contact: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
