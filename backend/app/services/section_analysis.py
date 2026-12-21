"""Feedback by policy section.

Two kinds of link are kept apart and never added together:
- explicit: a submission was made against a section (public portal) or imported with a mapped section
  column. An identical text submitted again is merged into one comment, but each submission keeps its
  own section: the first on comments.policy_section_id, later ones on comment_source_aliases. A comment
  submitted against two sections therefore counts under both (`comments` per section counts distinct
  comments, `submissions` counts submissions); the totals at the top count each comment once.
  Sections of older document versions are reported under their own version.
- inferred: for a comment without any explicit section, the section of the current document that shares
  the most informative words with it (Okapi BM25, services/retrieval.py). This is word overlap, not
  understanding; it is uncalibrated, never evaluated against human judgement, and only applied when the
  best score is above zero. English-only tokenisation: comments in other scripts get no inferred section.
Stance per section uses the same resolution as the rest of the application (human label first,
otherwise the provisional model prediction); sentiment uses the latest sentiment model.
"""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.comment import Comment, CommentSourceAlias
from backend.app.models.policy import PolicyDocumentVersion, PolicySection
from backend.app.services import consultations as lifecycle
from backend.app.services.retrieval import BM25Index
from backend.app.services.review import resolve_sentiments, resolve_stances

INFERENCE_NOTE = ("Inferred sections come from word overlap (BM25) between the comment and each section of the "
                  "current document. They are a reading aid, not a classification: uncalibrated, not evaluated "
                  "against human judgement, and English-only.")


def infer_sections(comments: list[Comment], sections: list[PolicySection]) -> dict[int, tuple[int, float]]:
    """comment id -> (section id, BM25 score) for the best-matching section with a positive score."""
    if not sections:
        return {}
    index = BM25Index([(s.id, f"{s.section_label}\n{s.section_text}") for s in sections])
    out = {}
    for c in comments:
        scores = index.score_all(c.normalized_text[:2000])
        if scores:
            sid, score = max(scores, key=lambda x: x[1])
            if score > 0:
                out[c.id] = (sid, round(float(score), 3))
    return out


def explicit_sections(db: Session, comments: list[Comment]) -> dict[int, dict[int, int]]:
    """comment id -> {section id: number of submissions made against it}, from the comment row (its first
    submission) and its source aliases (identical texts submitted later)."""
    out: dict[int, dict[int, int]] = {}
    for c in comments:
        if c.policy_section_id:
            out.setdefault(c.id, {})[c.policy_section_id] = 1
    ids = [c.id for c in comments]
    for i in range(0, len(ids), 900):
        for cid, sid in db.execute(
            select(CommentSourceAlias.comment_id, CommentSourceAlias.policy_section_id)
            .where(CommentSourceAlias.comment_id.in_(ids[i:i + 900]), CommentSourceAlias.policy_section_id.is_not(None))
        ).all():
            per = out.setdefault(cid, {})
            per[sid] = per.get(sid, 0) + 1
    return out


def section_breakdown(db: Session, policy_id: int) -> dict:
    comments = list(db.execute(select(Comment).where(Comment.policy_document_id == policy_id)
                               .order_by(Comment.id)).scalars())
    ids = [c.id for c in comments]
    stances = resolve_stances(db, ids)
    sentiments = resolve_sentiments(db, ids)
    current = lifecycle.latest_processed_version(db, policy_id)
    current_sections = lifecycle.sections_of(db, current.id) if current else []

    explicit = explicit_sections(db, comments)
    linked_ids = {sid for per in explicit.values() for sid in per}
    all_sections = {s.id: s for s in current_sections}
    if linked_ids - set(all_sections):
        for s in db.execute(select(PolicySection).where(PolicySection.id.in_(linked_ids - set(all_sections)))).scalars():
            all_sections[s.id] = s
    version_numbers = dict(db.execute(
        select(PolicyDocumentVersion.id, PolicyDocumentVersion.version_number)
        .where(PolicyDocumentVersion.policy_document_id == policy_id)
    ).all())

    unlinked = [c for c in comments if not explicit.get(c.id)]
    inferred = infer_sections(unlinked, current_sections)

    rows: dict[int, dict] = {}

    def row(sid: int) -> dict:
        if sid not in rows:
            s = all_sections[sid]
            rows[sid] = {
                "section_id": sid, "label": s.section_label, "order_index": s.order_index,
                "document_version": version_numbers.get(s.policy_document_version_id),
                "in_current_document": current is not None and s.policy_document_version_id == current.id,
                "explicit": {"comments": 0, "submissions": 0, "stance": Counter(), "sentiment": Counter()},
                "inferred": {"comments": 0, "stance": Counter(), "sentiment": Counter()},
            }
        return rows[sid]

    for s in current_sections:
        row(s.id)

    def add(bucket: dict, c: Comment) -> None:
        bucket["comments"] += 1
        st = stances.get(c.id)
        bucket["stance"][(st.label or f"Excluded: {st.exclusion_code}") if st else "Pending"] += 1
        se = sentiments.get(c.id)
        bucket["sentiment"][se.label if se else "Pending"] += 1

    for c in comments:
        per = {sid: n for sid, n in explicit.get(c.id, {}).items() if sid in all_sections}
        if per:
            for sid, n in per.items():
                bucket = row(sid)["explicit"]
                add(bucket, c)
                bucket["submissions"] += n
        elif c.id in inferred:
            add(row(inferred[c.id][0])["inferred"], c)

    out_rows = []
    for r in sorted(rows.values(), key=lambda r: (not r["in_current_document"], r["document_version"] or 0, r["order_index"])):
        for kind in ("explicit", "inferred"):
            r[kind]["stance"] = dict(r[kind]["stance"])
            r[kind]["sentiment"] = dict(r[kind]["sentiment"])
        out_rows.append(r)
    n_explicit = sum(1 for c in comments if explicit.get(c.id))
    return {
        "policy_document_id": policy_id,
        "has_document": current is not None,
        "current_document_version": current.version_number if current else None,
        "comment_count": len(comments),
        "explicitly_linked": n_explicit,
        "inferred_linked": len(inferred),
        "not_linked": len(comments) - n_explicit - len(inferred),
        "multi_section_comments": sum(1 for per in explicit.values() if len(per) > 1),
        "sections": out_rows,
        "inference_method": "bm25_word_overlap",
        "inference_note": INFERENCE_NOTE,
        "stance_provisional": any(s.provisional for s in stances.values()),
    }
