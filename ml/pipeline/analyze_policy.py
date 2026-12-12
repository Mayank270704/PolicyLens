"""Run the review analysis for one policy (or all) and store the results.

    python -m ml.pipeline.analyze_policy --policy-id 1 [--allow-download] [--recluster]
    python -m ml.pipeline.analyze_policy --all

Steps, each idempotent (re-running skips work already stored for the same
model version):
  validate   PII heuristic + exclusion suggestion for comments still "pending"
  sentiment  pretrained sentiment model -> sentiment_predictions
  stance     provisional TF-IDF/LogReg stance model -> stance_predictions (source="model")
  clusters   embeddings -> concern groups -> representative comments -> extractive summaries

A step whose model is unavailable (no cached weights, no local stance run)
is skipped with a message. Nothing is ever substituted for a missing model.
Models are only downloaded with --allow-download.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import ml.pipeline  # noqa: E402,F401
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.app.ml_interfaces.concern_grouping import ConcernGrouper  # noqa: E402
from backend.app.ml_interfaces.embedding_provider import EmbeddingProvider  # noqa: E402
from backend.app.ml_interfaces.representative_selector import CentroidSimilarityRepresentativeSelector  # noqa: E402
from backend.app.ml_interfaces.stance_classifier import StanceClassifier  # noqa: E402
from backend.app.ml_interfaces.summarizer import ExtractiveSummarizer  # noqa: E402
from backend.app.models.comment import Comment  # noqa: E402
from backend.app.models.concern import ConcernGroup, GroupMembership, RepresentativeComment  # noqa: E402
from backend.app.models.enums import ModelComponent, PredictionSource, SentimentLabel, StanceLabel, SummaryMethod  # noqa: E402
from backend.app.models.policy import PolicyDocument  # noqa: E402
from backend.app.models.sentiment import SentimentPrediction  # noqa: E402
from backend.app.models.stance import StancePrediction  # noqa: E402
from backend.app.models.summary import EvidenceReference, Summary  # noqa: E402
from backend.app.models.versioning import ModelVersion  # noqa: E402
from backend.app.services.privacy import scan_for_pii  # noqa: E402
from backend.app.services.review import display_text, group_memberships  # noqa: E402
from backend.app.services.validation import classify_comment_for_exclusion  # noqa: E402

ALL_STEPS = ("validate", "sentiment", "stance", "clusters")
REPRESENTATIVES_PER_GROUP = 5
SUMMARY_EVIDENCE = 3  # the extractive summary quotes the top-3 representatives verbatim


@dataclass
class StepReport:
    policy_id: int
    messages: list[str] = field(default_factory=list)

    def log(self, msg: str) -> None:
        self.messages.append(msg)
        print(f"[policy {self.policy_id}] {msg}")


def get_or_create_model_version(db: Session, component: ModelComponent, name: str, version_string: str,
                                config: dict, source_data_hash: str | None = None) -> ModelVersion:
    mv = db.execute(
        select(ModelVersion).where(
            ModelVersion.component == component, ModelVersion.name == name, ModelVersion.version_string == version_string
        )
    ).scalar_one_or_none()
    if mv is None:
        mv = ModelVersion(component=component, name=name, version_string=version_string, config=config,
                          source_data_hash=source_data_hash)
        db.add(mv)
        db.flush()
    return mv


def _comments(db: Session, policy_id: int) -> list[Comment]:
    return list(db.execute(select(Comment).where(Comment.policy_document_id == policy_id).order_by(Comment.id)).scalars())


def run_validate(db: Session, policy_id: int, report: StepReport) -> None:
    n = 0
    for c in _comments(db, policy_id):
        if c.validation_status != "pending":
            continue
        pii = scan_for_pii(c.original_text)
        c.pii_flagged = pii.flagged
        if pii.flagged:
            c.redacted_text_for_display = pii.redacted_text
        c.validation_status = "flagged_for_review" if (pii.flagged or classify_comment_for_exclusion(c.original_text)) else "validated"
        n += 1
    db.commit()
    report.log(f"validate: checked {n} pending comment(s)")


def run_sentiment(db: Session, policy_id: int, model, report: StepReport) -> None:
    mv = get_or_create_model_version(
        db, ModelComponent.SENTIMENT, model.model_name, model.revision, model.config,
    )
    done = set(db.execute(
        select(SentimentPrediction.comment_id)
        .join(Comment, Comment.id == SentimentPrediction.comment_id)
        .where(Comment.policy_document_id == policy_id, SentimentPrediction.model_version_id == mv.id)
    ).scalars())
    todo = [c for c in _comments(db, policy_id) if c.id not in done]
    if todo:
        results = model.predict([c.normalized_text for c in todo])
        for c, r in zip(todo, results):
            db.add(SentimentPrediction(comment_id=c.id, label=SentimentLabel(r.label), score=r.score, model_version_id=mv.id))
    db.commit()
    report.log(f"sentiment: scored {len(todo)} comment(s) with {model.model_name} ({len(done)} already scored)")


def run_stance(db: Session, policy_id: int, model: StanceClassifier, report: StepReport, *,
               model_name: str, version_string: str, config: dict, source_data_hash: str | None, note: str) -> None:
    mv = get_or_create_model_version(db, ModelComponent.STANCE_CLASSIFIER, model_name, version_string, config,
                                     source_data_hash)
    ref = f"model:{model_name}"
    done = set(db.execute(
        select(StancePrediction.comment_id)
        .join(Comment, Comment.id == StancePrediction.comment_id)
        .where(Comment.policy_document_id == policy_id, StancePrediction.model_version_id == mv.id)
    ).scalars())
    todo = [c for c in _comments(db, policy_id) if c.id not in done]
    if todo:
        results = model.predict_batch([(c.normalized_text, "", "") for c in todo])
        for c, r in zip(todo, results):
            db.add(StancePrediction(
                comment_id=c.id, label=StanceLabel(r.label) if r.label else None, exclusion_code=None,
                confidence=None, notes=note, source=PredictionSource.MODEL, annotator_or_model_ref=ref,
                model_version_id=mv.id, pass_number=1,
            ))
    db.commit()
    report.log(f"stance: {len(todo)} PROVISIONAL prediction(s) from {model_name} ({len(done)} already predicted)")


def run_clusters(db: Session, policy_id: int, embedder: EmbeddingProvider, grouper: ConcernGrouper,
                 report: StepReport, recluster: bool = False) -> None:
    comments = _comments(db, policy_id)
    current = group_memberships(db, policy_id)
    if current and not recluster and set(current) == {c.id for c in comments}:
        report.log("clusters: up to date (use --recluster to run again)")
        return
    if len(comments) < 6:
        report.log(f"clusters: skipped, only {len(comments)} comment(s)")
        return

    ids = [c.id for c in comments]
    vectors = embedder.embed([c.normalized_text for c in comments])
    assignments = grouper.fit_predict(ids, vectors)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    mv = get_or_create_model_version(
        db, ModelComponent.CLUSTERING, f"{embedder.model_name}+{grouper.method_name}", f"policy{policy_id}-{run_id}",
        {"embedding_model": embedder.model_name, "embedding_dim": embedder.dimension,
         "method": grouper.method_name, "params": getattr(grouper, "params", {}), "n_comments": len(ids)},
    )

    by_label: dict[int, list[int]] = {}
    for a in assignments:
        by_label.setdefault(a.group_label, []).append(a.comment_id)
    emb = dict(zip(ids, vectors))
    texts = {c.id: display_text(c) for c in comments}
    selector, summarizer = CentroidSimilarityRepresentativeSelector(), ExtractiveSummarizer()

    n_groups = 0
    for label, members in sorted(by_label.items()):
        is_noise = label == -1
        group = ConcernGroup(policy_document_id=policy_id, model_version_id=mv.id, method=grouper.method_name,
                             hyperparameters={"cluster_label": label}, size=len(members), is_noise=is_noise)
        db.add(group)
        db.flush()
        db.add_all(GroupMembership(comment_id=cid, group_id=group.id, model_version_id=mv.id) for cid in members)
        if is_noise:
            continue
        n_groups += 1
        reps = selector.select(members, emb, top_n=REPRESENTATIVES_PER_GROUP)
        db.add_all(RepresentativeComment(group_id=group.id, comment_id=r.comment_id, rank=r.rank,
                                         similarity_score=r.similarity_score) for r in reps)
        result = summarizer.summarize({r.comment_id: texts[r.comment_id] for r in reps[:SUMMARY_EVIDENCE]})
        summary = Summary(group_id=group.id, text=result.text, method=SummaryMethod(result.method))
        db.add(summary)
        db.flush()
        db.add_all(EvidenceReference(summary_id=summary.id, comment_id=cid, rank=i)
                   for i, cid in enumerate(result.evidence_comment_ids, start=1))
    db.commit()
    noise = len(by_label.get(-1, []))
    report.log(f"clusters: {n_groups} group(s) via {embedder.model_name} + {grouper.method_name}, {noise} unassigned")


def analyze(db: Session, policy_id: int, steps=ALL_STEPS, *, allow_download: bool = False,
            recluster: bool = False) -> StepReport:
    """Build the real models and run the requested steps for one policy."""
    report = StepReport(policy_id)
    if db.get(PolicyDocument, policy_id) is None:
        raise SystemExit(f"Policy {policy_id} not found")

    if "validate" in steps:
        run_validate(db, policy_id, report)

    if "sentiment" in steps:
        from ml.pipeline.sentiment import PretrainedSentimentClassifier, SentimentModelUnavailable

        try:
            run_sentiment(db, policy_id, PretrainedSentimentClassifier(allow_download=allow_download), report)
        except SentimentModelUnavailable as e:
            report.log(f"sentiment: SKIPPED -- {e}")

    if "stance" in steps:
        from ml.pipeline.stance import PROVISIONAL_NOTE, StanceModelUnavailable, TfidfLogRegProvisionalStanceClassifier

        try:
            clf = TfidfLogRegProvisionalStanceClassifier()
            run_stance(
                db, policy_id, clf, report, model_name=clf.version_string, version_string=clf.version_string,
                config={"artifact_dir": clf.artifact_dir.name, "provisional": True,
                        "gold_standard_claim": clf.metadata.get("gold_standard_claim")},
                source_data_hash=clf.metadata.get("split_manifest_source_sha256"), note=PROVISIONAL_NOTE,
            )
        except StanceModelUnavailable as e:
            report.log(f"stance: SKIPPED -- {e}")

    if "clusters" in steps:
        from ml.pipeline.embeddings import load_embedding_provider
        from ml.pipeline.grouping import AdaptiveConcernGrouper

        run_clusters(db, policy_id, load_embedding_provider(allow_download), AdaptiveConcernGrouper(), report, recluster)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    target = ap.add_mutually_exclusive_group(required=True)
    target.add_argument("--policy-id", type=int)
    target.add_argument("--all", action="store_true", help="analyze every policy in the database")
    ap.add_argument("--steps", default=",".join(ALL_STEPS), help=f"comma-separated subset of {','.join(ALL_STEPS)}")
    ap.add_argument("--allow-download", action="store_true", help="allow a one-time Hugging Face model download")
    ap.add_argument("--recluster", action="store_true", help="run clustering again even if it is up to date")
    ap.add_argument("--database-url", help="defaults to DATABASE_URL / backend/policylens_dev.db")
    args = ap.parse_args(argv)

    steps = tuple(s.strip() for s in args.steps.split(",") if s.strip())
    unknown = set(steps) - set(ALL_STEPS)
    if unknown:
        ap.error(f"unknown step(s): {sorted(unknown)}")
    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url

    from backend.app import database  # imported late: the engine reads DATABASE_URL at import time

    database.init_db()
    db = database.SessionLocal()
    try:
        ids = list(db.execute(select(PolicyDocument.id).order_by(PolicyDocument.id)).scalars()) if args.all else [args.policy_id]
        for pid in ids:
            analyze(db, pid, steps, allow_download=args.allow_download, recluster=args.recluster)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
