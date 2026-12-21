"""One place where a submission becomes a comment, for the citizen portal (services/feedback.py), the
administrators' comment endpoint (routers/comments.py) and every CSV import (services/bulk_import.py).

The rules, identical for every path:
- A submission is identified by (source dataset, source record id) within a consultation. Recording the
  same one again changes nothing (`duplicate`): a retried request or a re-imported row is never counted
  twice.
- A new text creates a comment; its source metadata keeps the dataset, record id, channel and date.
- An identical text (same normalised-text hash) is merged into the existing comment: `multiplicity` + 1,
  done as one SQL update so concurrent submissions never lose a count, and the submission is kept as a
  source alias **with its own policy section, channel and date**. Before, the merged submission's section
  was dropped; services/section_analysis.py now counts the sections of every submission.
- Nothing here commits. Under concurrency the database's unique constraints are the arbiter: a losing
  writer gets an IntegrityError (or "database is locked"); callers roll back and call again
  (`retrying`), and the second attempt sees the winner's row and merges or reports the duplicate.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Callable, Optional, TypeVar

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.app.models.comment import Comment, CommentSourceAlias, CommentSourceMetadata
from backend.app.services.privacy import scan_for_pii
from backend.app.services.validation import classify_comment_for_exclusion, hash_normalized_text, normalize_text

T = TypeVar("T")


class SourceConflict(Exception):
    """Another transaction recorded the same (dataset, record id) after this one first looked: roll back and
    call again, and the record is then reported as a duplicate."""


@dataclass
class Stored:
    comment: Comment
    created: bool = False    # a new comment row
    merged: bool = False     # identical text: existing comment, multiplicity + 1, alias recorded
    duplicate: bool = False  # this (dataset, record id) was recorded before: nothing changed


def find_by_source(db: Session, policy_id: int, dataset: str, record_id: str) -> Optional[Comment]:
    for model in (CommentSourceMetadata, CommentSourceAlias):
        cid = db.execute(
            select(model.comment_id).join(Comment, Comment.id == model.comment_id)
            .where(Comment.policy_document_id == policy_id, model.source_dataset == dataset,
                   model.source_record_id == record_id)
        ).scalars().first()
        if cid is not None:
            return db.get(Comment, cid)
    return None


def store_submission(db: Session, policy_id: int, text: str, *, dataset: str, record_id: str,
                     section_id: Optional[int] = None, language: Optional[str] = None,
                     channel: Optional[str] = None, submitted_at: Optional[str] = None,
                     screen_now: bool = False, check_source: bool = True) -> Stored:
    """`screen_now`: run the PII heuristic and the exclusion check at once (the portal does; imports leave
    it to the analysis's validation step). `check_source=False` when the caller already knows the
    (dataset, record id) is new (bulk import keeps them in memory)."""
    if check_source:
        existing = find_by_source(db, policy_id, dataset, record_id)
        if existing is not None:
            return Stored(existing, duplicate=True)
    submitted_at = (submitted_at or "").strip()[:50] or None
    channel = (channel or "").strip()[:100] or None
    text_hash = hash_normalized_text(text)
    comment = db.execute(
        select(Comment).where(Comment.policy_document_id == policy_id, Comment.normalized_text_hash == text_hash)
    ).scalar_one_or_none()
    if comment is not None:
        db.execute(update(Comment).where(Comment.id == comment.id)
                   .values(multiplicity=Comment.multiplicity + 1).execution_options(synchronize_session=False))
        _recheck_source(db, policy_id, dataset, record_id)
        db.add(CommentSourceAlias(comment_id=comment.id, source_dataset=dataset, source_record_id=record_id,
                                  policy_section_id=section_id, collection_channel=channel, submitted_at=submitted_at))
        db.flush()
        db.expire(comment, ["multiplicity"])
        return Stored(comment, merged=True)

    comment = Comment(
        policy_document_id=policy_id, policy_section_id=section_id, original_text=text,
        normalized_text=normalize_text(text), normalized_text_hash=text_hash,
        language=(language or "unknown")[:20], multiplicity=1,
    )
    if screen_now:
        pii = scan_for_pii(text)
        comment.pii_flagged = pii.flagged
        comment.redacted_text_for_display = pii.redacted_text
        comment.validation_status = ("flagged_for_review" if (pii.flagged or classify_comment_for_exclusion(text))
                                     else "validated")
    db.add(comment)
    db.flush()
    _recheck_source(db, policy_id, dataset, record_id)
    db.add(CommentSourceMetadata(comment_id=comment.id, source_dataset=dataset, source_record_id=record_id,
                                 collection_channel=channel, submitted_at=submitted_at))
    db.flush()
    return Stored(comment, created=True)


def _recheck_source(db: Session, policy_id: int, dataset: str, record_id: str) -> None:
    """Called after this transaction's first write, i.e. once it holds SQLite's write lock: no other
    transaction can commit now, so if the (dataset, record id) is not recorded yet, it will not be before
    this one commits. Without it, two requests with the same token could both pass the first check and
    count the same submission twice (no single table holds a unique key for it: the first record of a
    text is in comment_source_metadata, later ones in comment_source_aliases)."""
    if find_by_source(db, policy_id, dataset, record_id) is not None:
        raise SourceConflict(f"{dataset}/{record_id} was recorded concurrently")


def is_conflict(e: Exception) -> bool:
    """A unique-constraint race or a write lock held too long: worth retrying in a new transaction."""
    if isinstance(e, (IntegrityError, SourceConflict)):
        return True
    return isinstance(e, OperationalError) and any(w in str(e).lower() for w in ("locked", "busy"))


def retrying(db: Session, fn: Callable[[], T], attempts: int = 6) -> T:
    """Runs `fn` (which writes and commits); on a conflict rolls back and runs it again, up to `attempts`
    times, then re-raises."""
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except (IntegrityError, OperationalError, SourceConflict) as e:
            db.rollback()
            if attempt == attempts or not is_conflict(e):
                raise
            time.sleep(0.02 * attempt + random.random() * 0.03)
    raise AssertionError("unreachable")
