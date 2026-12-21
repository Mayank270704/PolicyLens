"""Consultation lifecycle and the rules for accepting public feedback.

    draft --publish--> published --close--> closed

- draft: being prepared; never shown publicly; staff can edit everything.
- published: listed on the public portal; accepts feedback while now is inside [opens_at, closes_at)
  (either bound may be empty).
- closed: still listed publicly as read-only; accepts no public feedback. Closing is final: a closed
  consultation cannot be reopened, so its comment set is stable for reporting. To consult again, create
  a new consultation.
Administrators can still add historical comments to any consultation through dataset import; the
lifecycle governs the public portal only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.enums import DocumentProcessingStatus
from backend.app.models.policy import PolicyDocument, PolicyDocumentVersion, PolicySection

DRAFT, PUBLISHED, CLOSED = "draft", "published", "closed"
STATUSES = (DRAFT, PUBLISHED, CLOSED)
PUBLIC_STATUSES = (PUBLISHED, CLOSED)


class LifecycleError(ValueError):
    """A lifecycle change that is not allowed; the message is safe to show."""


def aware(dt: Optional[datetime]) -> Optional[datetime]:
    """SQLite returns naive datetimes; every stored datetime is UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def now() -> datetime:
    return datetime.now(timezone.utc)


def check_window(opens_at: Optional[datetime], closes_at: Optional[datetime]) -> None:
    if opens_at and closes_at and aware(closes_at) <= aware(opens_at):
        raise LifecycleError("The closing date must be after the opening date.")


@dataclass
class FeedbackWindow:
    accepting: bool
    reason: str  # shown to citizens when not accepting


def feedback_window(policy: PolicyDocument, at: Optional[datetime] = None) -> FeedbackWindow:
    at = at or now()
    if policy.status == DRAFT:
        return FeedbackWindow(False, "This consultation has not been published.")
    if policy.status == CLOSED:
        return FeedbackWindow(False, "This consultation is closed and no longer accepts feedback.")
    opens, closes = aware(policy.opens_at), aware(policy.closes_at)
    if opens and at < opens:
        return FeedbackWindow(False, f"Feedback opens on {opens:%d %b %Y, %H:%M} UTC.")
    if closes and at >= closes:
        return FeedbackWindow(False, f"The feedback period ended on {closes:%d %b %Y, %H:%M} UTC.")
    return FeedbackWindow(True, "Open for feedback.")


def latest_processed_version(db: Session, policy_id: int) -> Optional[PolicyDocumentVersion]:
    """The newest document version whose text was extracted. A newer upload that failed does not hide
    the last good one; this is also the text the analysis pipeline uses (ml/pipeline/analyze_policy.py
    policy_texts reads the newest version that has sections)."""
    return db.execute(
        select(PolicyDocumentVersion)
        .where(PolicyDocumentVersion.policy_document_id == policy_id,
               PolicyDocumentVersion.status == DocumentProcessingStatus.PROCESSED)
        .order_by(PolicyDocumentVersion.version_number.desc())
    ).scalars().first()


def sections_of(db: Session, version_id: int) -> list[PolicySection]:
    return list(db.execute(
        select(PolicySection).where(PolicySection.policy_document_version_id == version_id)
        .order_by(PolicySection.order_index)
    ).scalars())


def section_counts(db: Session, version_ids: list[int]) -> dict[int, int]:
    if not version_ids:
        return {}
    rows = db.execute(
        select(PolicySection.policy_document_version_id, func.count(PolicySection.id))
        .where(PolicySection.policy_document_version_id.in_(version_ids))
        .group_by(PolicySection.policy_document_version_id)
    ).all()
    return dict(rows)


def publish(db: Session, policy: PolicyDocument) -> list[str]:
    """draft -> published. Returns warnings that do not block publishing."""
    if policy.status != DRAFT:
        raise LifecycleError(f"Only a draft can be published; this consultation is {policy.status}.")
    check_window(policy.opens_at, policy.closes_at)
    if policy.closes_at and aware(policy.closes_at) <= now():
        raise LifecycleError("The closing date is in the past; change it before publishing.")
    warnings = []
    if latest_processed_version(db, policy.id) is None:
        warnings.append("No policy document has been uploaded, so citizens can read only the description.")
    policy.status = PUBLISHED
    policy.updated_at = now()
    return warnings


def close(db: Session, policy: PolicyDocument) -> None:
    """published -> closed (final)."""
    if policy.status != PUBLISHED:
        raise LifecycleError(f"Only a published consultation can be closed; this consultation is {policy.status}.")
    policy.status = CLOSED
    policy.updated_at = now()
