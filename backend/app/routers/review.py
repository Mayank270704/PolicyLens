"""Reviewer endpoints backing the Streamlit dashboard (frontend/dashboard/) and the application's analytics
workspace (frontend/app/). Read-only; reviewers and administrators only. Stance from a model is always flagged `provisional`; see
services/review.py."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.policy import PolicyDocument
from backend.app.schemas.review import (
    ReviewClustersOut,
    ReviewCommentDetailOut,
    ReviewCommentPage,
    ReviewOverviewOut,
    TermFrequenciesOut,
)
from backend.app.services import review as svc
from backend.app.services.authz import require_reviewer
from backend.app.services.section_analysis import section_breakdown

router = APIRouter(tags=["review"], dependencies=[Depends(require_reviewer)])

StanceFilter = Literal["Support", "Oppose", "Neutral", "Unclear", "needs_review", "excluded", "pending"]
SentimentFilter = Literal["Positive", "Negative", "Neutral", "pending"]


def _require_policy(db: Session, policy_id: int) -> None:
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")


def _filters(
    q: Optional[str] = Query(default=None, max_length=500, description="Case-insensitive; every word must appear"),
    stance: Optional[StanceFilter] = None,
    sentiment: Optional[SentimentFilter] = None,
    group_id: Optional[int] = None,
    provisional: Optional[bool] = Query(default=None, description="true: model stance only; false: human stance only"),
    language: Optional[str] = Query(default=None, max_length=20),
    topic: Optional[str] = Query(default=None, max_length=100, description="Topic name from terms, or unmatched"),
) -> svc.CommentFilters:
    return svc.CommentFilters(query=q, stance=stance, sentiment=sentiment, group_id=group_id, provisional=provisional,
                              language=language, topic=topic)


@router.get("/policies/{policy_id}/review/overview", response_model=ReviewOverviewOut)
def review_overview(policy_id: int, db: Session = Depends(get_db)):
    _require_policy(db, policy_id)
    return svc.compute_overview(db, policy_id)


@router.get("/policies/{policy_id}/review/clusters", response_model=ReviewClustersOut)
def review_clusters(policy_id: int, db: Session = Depends(get_db)):
    _require_policy(db, policy_id)
    return svc.compute_clusters(db, policy_id)


@router.get("/policies/{policy_id}/review/terms", response_model=TermFrequenciesOut)
def review_terms(
    policy_id: int,
    top_n: int = Query(default=100, ge=1, le=500),
    filters: svc.CommentFilters = Depends(_filters),
    db: Session = Depends(get_db),
):
    _require_policy(db, policy_id)
    return svc.term_frequencies(db, policy_id, filters, top_n=top_n)


@router.get("/policies/{policy_id}/review/comments", response_model=ReviewCommentPage)
def review_comments(
    policy_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    filters: svc.CommentFilters = Depends(_filters),
    db: Session = Depends(get_db),
):
    _require_policy(db, policy_id)
    return svc.search_comments(db, policy_id, filters, page, page_size)


@router.get("/review/comments/{comment_id}", response_model=ReviewCommentDetailOut)
def review_comment_detail(comment_id: int, db: Session = Depends(get_db)):
    detail = svc.comment_detail(db, comment_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Comment {comment_id} not found")
    return detail


@router.get("/policies/{policy_id}/review/sections")
def review_sections(policy_id: int, db: Session = Depends(get_db)):
    """Comments per policy section: explicitly linked and BM25-inferred, reported separately."""
    _require_policy(db, policy_id)
    return section_breakdown(db, policy_id)
