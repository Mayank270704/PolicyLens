"""Response shapes for the reviewer endpoints (routers/review.py). See
services/review.py for how stance is resolved and when it is provisional."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class StanceOverview(BaseModel):
    available: bool
    provisional: bool
    human_labels_ready: bool
    human_labelled_count: int
    provisional_count: int
    pending_count: int
    distribution: dict[str, int]
    human_distribution: dict[str, int]
    provisional_distribution: dict[str, int]
    exclusion_distribution: dict[str, int]
    model_refs: list[str]
    note: Optional[str]
    # experimental providers: comments a model sent to human review (counted in no stance class)
    needs_review_count: int = 0
    review_reason_distribution: dict[str, int] = {}


class SentimentOverview(BaseModel):
    available: bool
    scored_count: int
    pending_count: int
    labels: list[str]  # classes the sentiment model can emit, display order Positive, Neutral, Negative
    distribution: dict[str, int]  # every class in `labels`, zero included
    mean_label_score: Optional[float]
    model_names: list[str]
    note: str


class ClusterOverview(BaseModel):
    available: bool
    count: int
    noise_comment_count: int
    off_topic_comment_count: int = 0  # set aside before clustering: low similarity to the policy text
    clustering_model_version_id: Optional[int]


class ReviewOverviewOut(BaseModel):
    policy_document_id: int
    total_comments: int
    total_submissions: int
    stance: StanceOverview
    sentiment: SentimentOverview
    clusters: ClusterOverview
    languages: dict[str, int] = {}


class ClusterSummaryOut(BaseModel):
    id: int
    text: str
    method: str
    evidence_comment_ids: list[int]


class ClusterRepresentativeOut(BaseModel):
    comment_id: int
    rank: int
    similarity_score: Optional[float]
    snippet: str


class ClusterOut(BaseModel):
    id: int
    size: int
    is_noise: bool
    is_off_topic: bool = False
    method: str
    keywords: list[str]
    label: str
    summary: Optional[ClusterSummaryOut]
    representative_comments: list[ClusterRepresentativeOut]
    stance_mix: dict[str, int]
    stance_mix_provisional: bool
    sentiment_mix: dict[str, int]


class ClusteringModelOut(BaseModel):
    id: int
    name: str
    version_string: str
    config: dict[str, Any]


class ReviewClustersOut(BaseModel):
    available: bool
    clustering_model: Optional[ClusteringModelOut]
    clusters: list[ClusterOut]


class TermCount(BaseModel):
    term: str
    count: int


class TopicCount(BaseModel):
    name: str
    count: int
    terms: list[str]


class TermFrequenciesOut(BaseModel):
    comments_with_topics: int
    topics: list[TopicCount]
    comment_count: int
    terms: list[TermCount]
    comments_without_terms: int = 0
    coverage_note: Optional[str] = None


class ReviewCommentRow(BaseModel):
    id: int
    snippet: str
    language: str
    multiplicity: int
    pii_flagged: bool
    source_dataset: Optional[str]
    source_record_id: Optional[str]
    stance: Optional[str]
    stance_source: Optional[str]
    stance_provisional: Optional[bool]
    sentiment: Optional[str]
    sentiment_score: Optional[float]
    group_id: Optional[int]


class ReviewCommentPage(BaseModel):
    items: list[ReviewCommentRow]
    total: int
    page: int
    page_size: int
    total_pages: int


class CommentSourceOut(BaseModel):
    source_dataset: str
    source_record_id: str
    collection_channel: Optional[str]
    submitted_at: Optional[str]


class ResolvedStanceOut(BaseModel):
    label: Optional[str]
    exclusion_code: Optional[str]
    source: str
    provisional: bool
    annotator_or_model_ref: str
    review_reason: Optional[str] = None  # a model asked for human review
    needs_review: bool = False


class StanceHistoryItem(BaseModel):
    id: int
    label: Optional[str]
    exclusion_code: Optional[str]
    confidence: Optional[int]
    notes: Optional[str]
    source: str
    provisional: bool
    annotator_or_model_ref: str
    pass_number: int
    created_at: datetime
    review_reason: Optional[str] = None


class SentimentHistoryItem(BaseModel):
    label: str
    score: float
    model_name: str
    model_version: str
    created_at: datetime


class CommentGroupOut(BaseModel):
    id: int
    size: int
    is_noise: bool
    is_off_topic: bool = False
    method: str
    summary_text: Optional[str]
    representative_rank: Optional[int]


class CommentSectionOut(BaseModel):
    section_id: int
    label: str
    submissions: int  # how many of the merged identical submissions named this section


class ReviewCommentDetailOut(BaseModel):
    id: int
    policy_document_id: int
    text: str
    text_is_redacted: bool
    language: str
    multiplicity: int
    validation_status: str
    pii_flagged: bool
    created_at: datetime
    source: Optional[CommentSourceOut]
    resolved_stance: Optional[ResolvedStanceOut]
    stance_history: list[StanceHistoryItem]
    sentiment_history: list[SentimentHistoryItem]
    group: Optional[CommentGroupOut]
    provisional_stance_note: Optional[str]
    sections: list[CommentSectionOut] = []
