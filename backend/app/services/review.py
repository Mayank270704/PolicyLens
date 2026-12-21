"""Read-side aggregation for the reviewer dashboard (frontend/dashboard/).

This module only READS: it joins comments with their stance, sentiment and
concern-group records and shapes them for review. It never produces a
prediction itself -- predictions are written by ml/pipeline/ and stored with
the ModelVersion that made them.

Stance resolution rule (per comment):
  1. the latest HUMAN StancePrediction, if any exists -- authoritative;
  2. otherwise the latest MODEL StancePrediction, flagged `provisional=True`;
  3. otherwise no stance (pending).
Model stance output is always provisional: the stance models in this project
are either trained on single-annotator, non-adjudicated data (see
models/stance/*/training_metadata.json "gold_standard_claim") or zero-shot
NLI models with no stance training data at all. The flag is derived from
`source`, not from a stored note, so it cannot be lost.

Sentiment is tone, not stance. It is reported side by side with stance and
never mapped onto it.

Concern groups: a policy can have groups from several clustering runs; only
the most recent run (highest clustering model_version_id) is shown, so a
comment is never counted in two runs at once. Within a run, an off-topic group
(is_off_topic: low similarity to the policy text, set aside before clustering)
and a noise group (fit no cluster) may exist; neither counts as a cluster.

Scale note: filtering by resolved stance/sentiment happens in Python after a
SQL text filter. That is fine for tens of thousands of comments on a laptop;
a production deployment would materialize the resolved stance per comment.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.comment import Comment
from backend.app.models.concern import ConcernGroup, GroupMembership, RepresentativeComment
from backend.app.models.enums import PredictionSource
from backend.app.models.sentiment import SentimentPrediction
from backend.app.models.stance import StancePrediction
from backend.app.models.summary import Summary
from backend.app.models.versioning import ModelVersion
from backend.app.services.concern_terms import stop_words, tokenize, topic_matches
from backend.app.services.privacy import mask_pii

PROVISIONAL_STANCE_NOTE = (
    "Stance shown here is PROVISIONAL model output: it has not been validated against "
    "adjudicated human labels (the stance models are either trained on single-annotator, "
    "non-adjudicated labels or zero-shot with no stance training data). "
    "Do not report it as a finding."
)
SNIPPET_LEN = 240
# Canonical display order: positive pole, neutral midpoint, negative pole.
SENTIMENT_ORDER = ("Positive", "Neutral", "Negative")
# Domain-generic words that dominate every policy-comment corpus and say
# nothing about a particular policy; removed on top of sklearn's English list.
EXTRA_STOPWORDS = frozenset({
    "policy", "policies", "proposal", "proposed", "government", "plan", "plans", "section", "does", "did", "think", "believe", "just",
    "really", "will", "would", "should", "could", "also", "like", "need", "needs", "make",
    "people", "it's", "don't", "i'm", "can't", "won't", "doesn't", "isn't", "that's", "they're",
})


def _enum_value(v) -> Optional[str]:
    if v is None:
        return None
    return v.value if hasattr(v, "value") else str(v)


def _stopwords() -> frozenset[str]:
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS  # lazy: keeps API import light

    return stop_words(frozenset(ENGLISH_STOP_WORDS) | EXTRA_STOPWORDS)


def display_text(comment: Comment) -> str:
    """Text safe to show a reviewer: the PII-redacted form when the PII heuristic flagged the comment;
    otherwise the original text, masked again here, so a comment the validation step has not scanned yet
    (a CSV import before its first analysis) never shows a recognised email, phone or id number either.
    Keywords, word counts and search use this text too, never `normalized_text` (which is unmasked)."""
    if comment.pii_flagged and comment.redacted_text_for_display:
        return comment.redacted_text_for_display
    return mask_pii(comment.original_text)


def masked_summary(text: Optional[str]) -> Optional[str]:
    """Stored summaries are built from display text, but one stored by an older version may not be."""
    return None if text is None else mask_pii(text)


def snippet(text: str, n: int = SNIPPET_LEN) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


# ---- per-comment resolution --------------------------------------------------

@dataclass
class ResolvedStance:
    label: Optional[str]
    exclusion_code: Optional[str]
    source: str  # "human" | "model"
    provisional: bool
    annotator_or_model_ref: str
    prediction_id: int
    review_reason: Optional[str] = None  # a model asked for human review (never set on human labels)

    @property
    def bucket(self) -> str:
        """The one dashboard bucket this comment counts in: a stance label (historical Unclear included),
        "needs_review" or "excluded". Pending comments have no ResolvedStance at all."""
        if self.exclusion_code:
            return "excluded"
        if self.review_reason and self.provisional:
            return "needs_review"
        return self.label or "needs_review"

    def display_key(self, *, raw_exclusion: bool = False) -> str:
        """Use the resolved decision even when a flagged candidate label is retained."""
        bucket = self.bucket
        if bucket == "needs_review":
            return "Needs review"
        if bucket == "excluded" and self.exclusion_code:
            return self.exclusion_code if raw_exclusion else f"Excluded: {self.exclusion_code}"
        return bucket


@dataclass
class ResolvedSentiment:
    label: str
    score: float
    model_name: str
    model_version_id: int


def _chunks(ids: list[int], size: int = 900) -> Iterable[list[int]]:
    # SQLite caps bound parameters per statement; stay well under the limit.
    for i in range(0, len(ids), size):
        yield ids[i : i + size]


def resolve_stances(db: Session, comment_ids: list[int]) -> dict[int, ResolvedStance]:
    human: dict[int, StancePrediction] = {}
    model: dict[int, StancePrediction] = {}
    for chunk in _chunks(comment_ids):
        rows = db.execute(
            select(StancePrediction)
            .where(StancePrediction.comment_id.in_(chunk))
            .order_by(StancePrediction.comment_id, StancePrediction.created_at.desc(), StancePrediction.id.desc())
        ).scalars().all()
        for p in rows:
            bucket = human if _enum_value(p.source) == PredictionSource.HUMAN.value else model
            bucket.setdefault(p.comment_id, p)  # first seen is the latest, given the ORDER BY
    out: dict[int, ResolvedStance] = {}
    for cid in comment_ids:
        p = human.get(cid) or model.get(cid)
        if p is None:
            continue
        is_model = _enum_value(p.source) == PredictionSource.MODEL.value
        out[cid] = ResolvedStance(
            label=_enum_value(p.label),
            exclusion_code=_enum_value(p.exclusion_code),
            source=_enum_value(p.source),
            provisional=is_model,
            annotator_or_model_ref=p.annotator_or_model_ref,
            prediction_id=p.id,
            review_reason=p.review_reason if is_model else None,
        )
    return out


def resolve_sentiments(db: Session, comment_ids: list[int]) -> dict[int, ResolvedSentiment]:
    out: dict[int, ResolvedSentiment] = {}
    for chunk in _chunks(comment_ids):
        rows = db.execute(
            select(SentimentPrediction, ModelVersion.name)
            .join(ModelVersion, ModelVersion.id == SentimentPrediction.model_version_id)
            .where(SentimentPrediction.comment_id.in_(chunk))
            .order_by(SentimentPrediction.comment_id, SentimentPrediction.model_version_id.desc())
        ).all()
        for p, model_name in rows:
            if p.comment_id not in out:  # latest model version wins
                out[p.comment_id] = ResolvedSentiment(
                    label=_enum_value(p.label), score=float(p.score),
                    model_name=model_name, model_version_id=p.model_version_id,
                )
    return out


def latest_clustering_run(db: Session, policy_id: int) -> Optional[int]:
    return db.execute(
        select(func.max(ConcernGroup.model_version_id)).where(ConcernGroup.policy_document_id == policy_id)
    ).scalar_one_or_none()


def group_memberships(db: Session, policy_id: int) -> dict[int, int]:
    """comment_id -> group_id for the latest clustering run of this policy."""
    run = latest_clustering_run(db, policy_id)
    if run is None:
        return {}
    rows = db.execute(
        select(GroupMembership.comment_id, GroupMembership.group_id)
        .join(ConcernGroup, ConcernGroup.id == GroupMembership.group_id)
        .where(ConcernGroup.policy_document_id == policy_id, GroupMembership.model_version_id == run)
    ).all()
    return {cid: gid for cid, gid in rows}


def _policy_comments(db: Session, policy_id: int, query: Optional[str] = None) -> list[Comment]:
    stmt = select(Comment).where(Comment.policy_document_id == policy_id)
    terms = (query or "").split()
    for term in terms:
        # a coarse pre-filter in SQL; the match itself is decided on the display text below
        stmt = stmt.where(Comment.original_text.ilike(f"%{term}%"))
    comments = list(db.execute(stmt.order_by(Comment.id)).scalars().all())
    if terms:
        # Searching the original text would let a reviewer confirm a masked email or phone number by
        # searching for it; only the text a reviewer can read is searchable.
        lowered = [t.lower() for t in terms]
        comments = [c for c in comments if all(t in display_text(c).lower() for t in lowered)]
    return comments


# ---- overview ----------------------------------------------------------------

def compute_overview(db: Session, policy_id: int) -> dict:
    comments = _policy_comments(db, policy_id)
    ids = [c.id for c in comments]
    stances = resolve_stances(db, ids)
    sentiments = resolve_sentiments(db, ids)

    stance_dist: Counter[str] = Counter()
    human_dist: Counter[str] = Counter()
    provisional_dist: Counter[str] = Counter()
    exclusion_dist: Counter[str] = Counter()
    review_dist: Counter[str] = Counter()
    for s in stances.values():  # each comment counts in exactly one bucket (ResolvedStance.bucket)
        b = s.bucket
        if b == "excluded":
            exclusion_dist[s.exclusion_code] += 1
        elif b == "needs_review":
            review_dist[s.review_reason or "UNSPECIFIED"] += 1
        else:
            stance_dist[b] += 1
            (provisional_dist if s.provisional else human_dist)[b] += 1
    human_count = sum(1 for s in stances.values() if not s.provisional)
    model_count = sum(1 for s in stances.values() if s.provisional)

    sentiment_dist = Counter(s.label for s in sentiments.values())
    # Classes the model(s) can emit, from their stored config, so a class with
    # zero comments is reported as 0 rather than silently missing.
    label_set = set(sentiment_dist)
    for mv in db.execute(
        select(ModelVersion).where(ModelVersion.id.in_({s.model_version_id for s in sentiments.values()}))
    ).scalars():
        label_set |= set((mv.config or {}).get("labels", {}).values())
    sentiment_labels = [lab for lab in SENTIMENT_ORDER if lab in label_set]
    mean_score = (sum(s.score for s in sentiments.values()) / len(sentiments)) if sentiments else None

    run = latest_clustering_run(db, policy_id)
    groups = []
    if run is not None:
        groups = db.execute(
            select(ConcernGroup).where(ConcernGroup.policy_document_id == policy_id, ConcernGroup.model_version_id == run)
        ).scalars().all()

    return {
        "policy_document_id": policy_id,
        "total_comments": len(comments),
        "total_submissions": sum(c.multiplicity for c in comments),
        "stance": {
            "available": bool(stances),
            "provisional": model_count > 0,
            "human_labels_ready": human_count > 0 and model_count == 0,
            "human_labelled_count": human_count,
            "provisional_count": model_count,
            "pending_count": len(comments) - len(stances),
            "distribution": dict(stance_dist),
            "human_distribution": dict(human_dist),
            "provisional_distribution": dict(provisional_dist),
            "exclusion_distribution": dict(exclusion_dist),
            "needs_review_count": sum(review_dist.values()),
            "review_reason_distribution": dict(review_dist),
            "model_refs": sorted({s.annotator_or_model_ref for s in stances.values() if s.provisional}),
            "note": PROVISIONAL_STANCE_NOTE if model_count > 0 else None,
        },
        "sentiment": {
            "available": bool(sentiments),
            "scored_count": len(sentiments),
            "pending_count": len(comments) - len(sentiments),
            "labels": sentiment_labels,
            "distribution": {lab: sentiment_dist.get(lab, 0) for lab in sentiment_labels},
            "mean_label_score": round(mean_score, 4) if mean_score is not None else None,
            "model_names": sorted({s.model_name for s in sentiments.values()}),
            "note": "Sentiment is tone from a pretrained model, not stance toward the policy.",
        },
        "languages": dict(Counter(c.language or "unknown" for c in comments).most_common()),
        "clusters": {
            "available": bool(groups),
            "count": sum(1 for g in groups if not g.is_noise and not g.is_off_topic),
            "noise_comment_count": sum(g.size for g in groups if g.is_noise),
            "off_topic_comment_count": sum(g.size for g in groups if g.is_off_topic),
            "clustering_model_version_id": run,
        },
    }


# ---- clusters ----------------------------------------------------------------

def cluster_keywords(member_texts: dict[int, list[str]], stopwords: frozenset[str], top_n: int = 8) -> dict[int, list[str]]:
    return _cluster_features(member_texts, stopwords, top_n)[0]


def _cluster_features(member_texts: dict[int, list[str]], stopwords: frozenset[str], top_n: int = 8):
    """Rank keywords by class TF-IDF and count dictionary mentions once per comment."""
    counts: dict[int, Counter[str]] = {}
    topics: dict[int, Counter[str]] = {}
    for gid, texts in member_texts.items():
        counts[gid], topics[gid] = Counter(), Counter()
        for text in texts:
            terms = set(tokenize(text, stopwords))
            counts[gid].update(terms)
            topics[gid].update(topic_matches(terms).keys())
    n_groups = max(1, len(counts))
    df: Counter[str] = Counter()
    for c in counts.values():
        df.update(c.keys())
    out = {}
    for gid, c in counts.items():
        total = sum(c.values()) or 1
        scored = sorted(
            ((term, (n / total) * math.log(1 + n_groups / df[term])) for term, n in c.items() if n >= 2 or len(c) < 20),
            key=lambda x: (-x[1], x[0]),
        )
        out[gid] = [t for t, _ in scored[:top_n]]
    return out, topics


def _group_label(g: ConcernGroup, keywords: list[str], topics: Counter[str]) -> str:
    if g.is_noise:
        return "Unassigned (noise)"
    if g.is_off_topic:
        return "Off-topic (low similarity to policy text)"
    repeated = [(t, n) for t, n in sorted(topics.items(), key=lambda item: (-item[1], item[0])) if n >= 2]
    if repeated:
        return "Mentions " + " · ".join(f"{t} ({n})" for t, n in repeated[:2])
    return ", ".join(keywords[:3])


def compute_clusters(db: Session, policy_id: int) -> dict:
    run = latest_clustering_run(db, policy_id)
    if run is None:
        return {"available": False, "clustering_model": None, "clusters": []}
    model = db.get(ModelVersion, run)
    groups = db.execute(
        select(ConcernGroup)
        .where(ConcernGroup.policy_document_id == policy_id, ConcernGroup.model_version_id == run)
        .order_by(ConcernGroup.is_noise, ConcernGroup.is_off_topic, ConcernGroup.size.desc(), ConcernGroup.id)
    ).scalars().all()

    membership = group_memberships(db, policy_id)
    comments = {c.id: c for c in _policy_comments(db, policy_id)}
    stances = resolve_stances(db, list(membership))
    sentiments = resolve_sentiments(db, list(membership))

    members: dict[int, list[int]] = {}
    for cid, gid in membership.items():
        members.setdefault(gid, []).append(cid)

    stop = _stopwords()
    keywords, topics = _cluster_features(
        {g.id: [display_text(comments[c]) for c in members.get(g.id, []) if c in comments] for g in groups if not g.is_noise},  # off-topic included: its keywords say what it is about
        stop,
    )

    out = []
    for g in groups:
        ids = members.get(g.id, [])
        summary = db.execute(
            select(Summary).where(Summary.group_id == g.id).order_by(Summary.created_at.desc(), Summary.id.desc())
        ).scalars().first()
        reps = db.execute(
            select(RepresentativeComment).where(RepresentativeComment.group_id == g.id).order_by(RepresentativeComment.rank)
        ).scalars().all()
        stance_mix = Counter(stances[c].display_key(raw_exclusion=True) for c in ids if c in stances)
        out.append({
            "id": g.id,
            "size": g.size,
            "is_noise": g.is_noise,
            "is_off_topic": g.is_off_topic,
            "method": g.method,
            "keywords": keywords.get(g.id, []),
            "label": _group_label(g, keywords.get(g.id, []), topics.get(g.id, Counter())),
            "summary": None if summary is None else {
                "id": summary.id,
                "text": masked_summary(summary.text),
                "method": _enum_value(summary.method),
                "evidence_comment_ids": [e.comment_id for e in summary.evidence_references],
            },
            "representative_comments": [
                {
                    "comment_id": r.comment_id,
                    "rank": r.rank,
                    "similarity_score": r.similarity_score,
                    "snippet": snippet(display_text(comments[r.comment_id])) if r.comment_id in comments else "",
                }
                for r in reps
            ],
            "stance_mix": dict(stance_mix),
            "stance_mix_provisional": any(stances[c].provisional for c in ids if c in stances),
            "sentiment_mix": dict(Counter(sentiments[c].label for c in ids if c in sentiments)),
        })
    return {
        "available": True,
        "clustering_model": None if model is None else {
            "id": model.id, "name": model.name, "version_string": model.version_string, "config": model.config,
        },
        "clusters": out,
    }


# ---- search / filtering ------------------------------------------------------

@dataclass
class CommentFilters:
    query: Optional[str] = None
    stance: Optional[str] = None  # a StanceLabel value, "excluded", or "pending"
    sentiment: Optional[str] = None  # a SentimentLabel value or "pending"
    group_id: Optional[int] = None
    provisional: Optional[bool] = None
    language: Optional[str] = None
    topic: Optional[str] = None


def filtered_comments(db: Session, policy_id: int, f: CommentFilters):
    comments = _policy_comments(db, policy_id, f.query)
    ids = [c.id for c in comments]
    stances = resolve_stances(db, ids)
    sentiments = resolve_sentiments(db, ids)
    membership = group_memberships(db, policy_id)

    stop = _stopwords() if f.topic else frozenset()

    def keep(c: Comment) -> bool:
        s = stances.get(c.id)
        if f.stance:
            if f.stance == "pending":
                if s is not None:
                    return False
            elif f.stance == "excluded":
                if s is None or s.bucket != "excluded":
                    return False
            elif f.stance == "needs_review":
                if s is None or s.bucket != "needs_review":
                    return False
            elif s is None or s.bucket != f.stance:
                return False
        if f.provisional is not None and (s is None or s.provisional != f.provisional):
            return False
        if f.sentiment:
            sent = sentiments.get(c.id)
            if f.sentiment == "pending":
                if sent is not None:
                    return False
            elif sent is None or sent.label != f.sentiment:
                return False
        if f.group_id is not None and membership.get(c.id) != f.group_id:
            return False
        if f.language and (c.language or "unknown") != f.language:
            return False
        if f.topic:
            matches = topic_matches(set(tokenize(display_text(c), stop)))
            return not matches if f.topic == "unmatched" else f.topic in matches
        return True

    kept = [c for c in comments if keep(c)]
    return kept, stances, sentiments, membership


def _row(c: Comment, stances, sentiments, membership) -> dict:
    s = stances.get(c.id)
    sent = sentiments.get(c.id)
    meta = c.source_metadata
    return {
        "id": c.id,
        "snippet": snippet(display_text(c)),
        "language": c.language,
        "multiplicity": c.multiplicity,
        "pii_flagged": c.pii_flagged,
        "source_dataset": meta.source_dataset if meta else None,
        "source_record_id": meta.source_record_id if meta else None,
        "stance": s.display_key() if s else None,
        "stance_source": s.source if s else None,
        "stance_provisional": s.provisional if s else None,
        "sentiment": sent.label if sent else None,
        "sentiment_score": round(sent.score, 4) if sent else None,
        "group_id": membership.get(c.id),
    }


def search_comments(db: Session, policy_id: int, f: CommentFilters, page: int, page_size: int) -> dict:
    kept, stances, sentiments, membership = filtered_comments(db, policy_id, f)
    total = len(kept)
    start = (page - 1) * page_size
    window = kept[start : start + page_size]
    return {
        "items": [_row(c, stances, sentiments, membership) for c in window],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, math.ceil(total / page_size)),
    }


def term_frequencies(db: Session, policy_id: int, f: CommentFilters, top_n: int = 100) -> dict:
    """Word counts for the word cloud: each term counted at most once per
    comment (document frequency), so one long comment cannot dominate."""
    kept, *_ = filtered_comments(db, policy_id, f)
    stop = _stopwords()
    df: Counter[str] = Counter()
    without_terms = 0
    topic_counts: Counter[str] = Counter()
    evidence: dict[str, Counter[str]] = {}
    matched = 0
    for c in kept:
        toks = set(tokenize(display_text(c), stop))
        without_terms += not toks
        df.update(toks)
        matches = topic_matches(toks)
        matched += bool(matches)
        for name, terms in matches.items():
            topic_counts[name] += 1
            evidence.setdefault(name, Counter()).update(terms)
    return {
        "comment_count": len(kept),
        "comments_without_terms": without_terms,
        "coverage_note": "English, Roman Hindi and Devanagari Hindi are supported. Common filler words are "
                         "removed. Each distinct comment counts once per term.",
        "comments_with_topics": matched,
        "topics": [
            {"name": name, "count": count,
             "terms": sorted(evidence[name], key=lambda t: (-evidence[name][t], t))}
            for name, count in sorted(topic_counts.items(), key=lambda t: (-t[1], t[0]))
        ],
        "terms": [{"term": t, "count": n} for t, n in sorted(df.items(), key=lambda x: (-x[1], x[0]))[:top_n]],
    }


# ---- drill-down --------------------------------------------------------------

def comment_detail(db: Session, comment_id: int) -> Optional[dict]:
    c = db.get(Comment, comment_id)
    if c is None:
        return None
    stance_rows = db.execute(
        select(StancePrediction).where(StancePrediction.comment_id == comment_id)
        .order_by(StancePrediction.created_at, StancePrediction.id)
    ).scalars().all()
    sentiment_rows = db.execute(
        select(SentimentPrediction, ModelVersion.name, ModelVersion.version_string)
        .join(ModelVersion, ModelVersion.id == SentimentPrediction.model_version_id)
        .where(SentimentPrediction.comment_id == comment_id)
        .order_by(SentimentPrediction.model_version_id)
    ).all()
    resolved = resolve_stances(db, [comment_id]).get(comment_id)
    membership = group_memberships(db, c.policy_document_id)
    group_id = membership.get(comment_id)
    group = None
    if group_id is not None:
        g = db.get(ConcernGroup, group_id)
        summary = db.execute(
            select(Summary).where(Summary.group_id == group_id).order_by(Summary.created_at.desc(), Summary.id.desc())
        ).scalars().first()
        is_rep = db.execute(
            select(RepresentativeComment.rank).where(
                RepresentativeComment.group_id == group_id, RepresentativeComment.comment_id == comment_id
            )
        ).scalar_one_or_none()
        group = {
            "id": g.id, "size": g.size, "is_noise": g.is_noise, "is_off_topic": g.is_off_topic, "method": g.method,
            "summary_text": masked_summary(summary.text) if summary else None,
            "representative_rank": is_rep,
        }
    meta = c.source_metadata
    return {
        "id": c.id,
        "policy_document_id": c.policy_document_id,
        "text": display_text(c),
        "text_is_redacted": display_text(c) != c.original_text,
        "language": c.language,
        "multiplicity": c.multiplicity,
        "validation_status": c.validation_status,
        "pii_flagged": c.pii_flagged,
        "created_at": c.created_at,
        "source": None if meta is None else {
            "source_dataset": meta.source_dataset, "source_record_id": meta.source_record_id,
            "collection_channel": meta.collection_channel, "submitted_at": meta.submitted_at,
        },
        "resolved_stance": None if resolved is None else {
            "label": resolved.label, "exclusion_code": resolved.exclusion_code, "source": resolved.source,
            "provisional": resolved.provisional, "annotator_or_model_ref": resolved.annotator_or_model_ref,
            "review_reason": resolved.review_reason, "needs_review": resolved.bucket == "needs_review",
        },
        "stance_history": [
            {
                "id": p.id, "label": _enum_value(p.label), "exclusion_code": _enum_value(p.exclusion_code),
                "confidence": p.confidence, "notes": p.notes, "source": _enum_value(p.source),
                "provisional": _enum_value(p.source) == PredictionSource.MODEL.value,
                "annotator_or_model_ref": p.annotator_or_model_ref, "pass_number": p.pass_number,
                "created_at": p.created_at, "review_reason": p.review_reason,
            }
            for p in stance_rows
        ],
        "sentiment_history": [
            {"label": _enum_value(p.label), "score": round(float(p.score), 4), "model_name": name,
             "model_version": ver, "created_at": p.created_at}
            for p, name, ver in sentiment_rows
        ],
        "group": group,
        "provisional_stance_note": PROVISIONAL_STANCE_NOTE if resolved and resolved.provisional else None,
        "sections": _comment_sections(db, c),
    }


def _comment_sections(db: Session, c: Comment) -> list[dict]:
    """The policy sections the submissions merged into this comment were made against."""
    from backend.app.models.policy import PolicySection
    from backend.app.services.section_analysis import explicit_sections

    per = explicit_sections(db, [c]).get(c.id, {})
    out = []
    for sid, n in sorted(per.items()):
        s = db.get(PolicySection, sid)
        if s is not None:
            out.append({"section_id": sid, "label": s.section_label, "submissions": n})
    return out
