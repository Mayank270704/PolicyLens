from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.services.authz import require_admin
from backend.app.models.comment import Comment
from backend.app.models.policy import PolicyDocument, PolicySection
from backend.app.schemas.comment import CommentCreate, CommentOut, CommentValidationResult
from backend.app.schemas.common import PaginatedResponse
from backend.app.services.pagination import paginate
from backend.app.services.privacy import scan_for_pii
from backend.app.services import comment_store
from backend.app.services.validation import classify_comment_for_exclusion

# These endpoints return or accept the original, unredacted comment text, so they are for administrators.
# Reviewers read comments through routers/review.py (PII-redacted display text); citizens submit through
# routers/public.py.
router = APIRouter(tags=["comments"], dependencies=[Depends(require_admin)])


@router.post("/policies/{policy_id}/comments", response_model=CommentOut, status_code=201)
def submit_comment(policy_id: int, payload: CommentCreate, db: Session = Depends(get_db)) -> Comment:
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    if payload.policy_section_id is not None:
        section = db.get(PolicySection, payload.policy_section_id)
        if section is None or section.policy_document_id != policy_id:
            raise HTTPException(status_code=422, detail="policy_section_id does not belong to this policy")

    def attempt() -> Comment:
        # Identical text increments the existing comment's multiplicity (one atomic update) and keeps this
        # record, with its section, as a source alias; the same (dataset, record id) sent again is
        # recognised and changes nothing, so a retried request is never counted twice.
        stored = comment_store.store_submission(
            db, policy_id, payload.original_text, dataset=payload.source_dataset,
            record_id=payload.source_record_id, section_id=payload.policy_section_id, language=payload.language)
        db.commit()
        db.refresh(stored.comment)
        return stored.comment

    try:
        return comment_store.retrying(db, attempt)
    except (IntegrityError, OperationalError, comment_store.SourceConflict) as e:
        if comment_store.is_conflict(e):
            raise HTTPException(status_code=503, detail="The database is busy; try again.") from e
        raise


@router.get("/policies/{policy_id}/comments", response_model=PaginatedResponse[CommentOut])
def list_comments(policy_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                  db: Session = Depends(get_db)):
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    stmt = select(Comment).where(Comment.policy_document_id == policy_id).order_by(Comment.id)
    return paginate(db, stmt, page, page_size, Comment, CommentOut)


@router.get("/comments/{comment_id}", response_model=CommentOut)
def get_comment(comment_id: int, db: Session = Depends(get_db)) -> Comment:
    comment = db.get(Comment, comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail=f"Comment {comment_id} not found")
    return comment


@router.post("/comments/{comment_id}/validate", response_model=CommentValidationResult)
def validate_comment(comment_id: int, db: Session = Depends(get_db)) -> CommentValidationResult:
    """Runs the PII scan and the exclusion-code heuristic over a comment,
    updates its stored validation_status, and returns the result. Per
    services/privacy.py's own disclaimer, a clean PII scan is reported as
    "not flagged by this heuristic," never as "verified anonymous.\""""
    comment = db.get(Comment, comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail=f"Comment {comment_id} not found")

    pii_result = scan_for_pii(comment.original_text)
    suggested_exclusion = classify_comment_for_exclusion(comment.original_text)

    comment.pii_flagged = pii_result.flagged
    if pii_result.flagged:
        comment.redacted_text_for_display = pii_result.redacted_text
    comment.validation_status = "flagged_for_review" if (pii_result.flagged or suggested_exclusion) else "validated"
    db.commit()

    return CommentValidationResult(
        comment_id=comment_id,
        validation_status=comment.validation_status,
        pii_flagged=pii_result.flagged,
        pii_flag_reasons=pii_result.reasons,
        suggested_exclusion_code=suggested_exclusion,
    )
