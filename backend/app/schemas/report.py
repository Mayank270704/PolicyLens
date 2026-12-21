from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class PolicyReportOut(BaseModel):
    policy_document_id: int
    generated_at: datetime
    total_comments: int
    stance_distribution: dict[str, int]
    exclusion_distribution: dict[str, int]
    pending_count: int
    concern_group_count: int
    noise_comment_count: int
    completeness_flags: dict[str, bool]
    # added with the shared aggregation (services/review.py); defaults keep older clients working
    total_submissions: int = 0
    human_labelled_count: int = 0
    provisional_count: int = 0
    stance_provisional: bool = False
    sentiment_distribution: dict[str, int] = {}
    sentiment_pending_count: int = 0
    off_topic_comment_count: int = 0
    clustering_model_version_id: Optional[int] = None
    needs_review_count: int = 0
