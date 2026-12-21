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

The application's analysis jobs (backend/app/services/analysis_jobs.py) call
analyze() with a `progress` callback: each step then reports running /
completed / skipped / failed, sentiment and stance report how many comments
are done, and a failing step is recorded and the next one still runs (the
command line keeps stopping at the first error).
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import ml.pipeline  # noqa: E402,F401
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.app.ml_interfaces.concern_grouping import ConcernGrouper  # noqa: E402
from backend.app.ml_interfaces.embedding_provider import EmbeddingProvider  # noqa: E402
from backend.app.ml_interfaces.representative_selector import CentroidSimilarityRepresentativeSelector  # noqa: E402
from backend.app.ml_interfaces.stance_classifier import StanceClassifier  # noqa: E402
from backend.app.ml_interfaces.summarizer import ExtractiveSummarizer  # noqa: E402
from backend.app.models.comment import Comment  # noqa: E402
from backend.app.models.concern import ConcernGroup, GroupMembership, RepresentativeComment  # noqa: E402
from backend.app.models.enums import ModelComponent, PredictionSource, SentimentLabel, StanceLabel, SummaryMethod  # noqa: E402
from backend.app.models.policy import PolicyDocument, PolicySection  # noqa: E402
from backend.app.models.sentiment import SentimentPrediction  # noqa: E402
from backend.app.models.stance import StancePrediction  # noqa: E402
from backend.app.models.summary import EvidenceReference, Summary  # noqa: E402
from backend.app.models.versioning import ModelVersion  # noqa: E402
from backend.app.services.privacy import scan_for_pii  # noqa: E402
from backend.app.services.review import display_text, group_memberships  # noqa: E402
from backend.app.services.validation import classify_comment_for_exclusion  # noqa: E402

ALL_STEPS = ("validate", "sentiment", "stance", "clusters")
PREDICT_CHUNK = 64  # comments per predict call: progress is reported and committed after each chunk
# progress(stage, status, message=None, **info); status: running | progress | completed | skipped | failed
Progress = Callable[..., None]
REPRESENTATIVES_PER_GROUP = 5
SUMMARY_EVIDENCE = 3  # the extractive summary quotes the top-3 representatives verbatim
MIN_TO_CLUSTER = 6
# Off-topic cut-off on the best cosine similarity between a comment and any paragraph of the
# policy text. Similarity scales differ by embedding model, so the default is per model; models
# without an entry get no off-topic group unless a threshold is given. No human off-topic labels
# exist yet, so these were set by inspecting the MyGov relevance distribution (see README).
# Cosine similarity (best match to any policy paragraph) below which a comment is off-topic.
# UNCALIBRATED: chosen by inspecting aggregate counts on the MyGov GODL comments, because no
# human OFF_TOPIC labels exist yet. At 0.20, 19 of 511 Latin-script comments fall below and 1
# of them mentions a licence/data term; at 0.25 it is 46 and 6. Precision first: a false
# positive hides an on-topic comment from the clusters. Models without an entry: no off-topic
# group unless --offtopic-threshold / POLICYLENS_OFFTOPIC_THRESHOLD is given.
DEFAULT_OFFTOPIC_THRESHOLDS: dict[str, float] = {
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 0.20,
}


def dominant_script(text: str) -> str:
    """'latin', 'devanagari' or 'other' by majority of letters ('none' without letters)."""
    latin = dev = other = 0
    for ch in text:
        o = ord(ch)
        if 0x900 <= o <= 0x97F:  # range test: Devanagari vowel signs are marks, not isalpha()
            dev += 1
        elif not ch.isalpha():
            continue
        elif o < 0x250:
            latin += 1
        else:
            other += 1
    total = latin + dev + other
    if not total:
        return "none"
    best = max((latin, "latin"), (dev, "devanagari"), (other, "other"))
    return best[1] if best[0] * 2 > total else "mixed"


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


def run_validate(db: Session, policy_id: int, report: StepReport) -> int:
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
    return n


def run_sentiment(db: Session, policy_id: int, model, report: StepReport, progress: Progress | None = None) -> tuple[int, int]:
    mv = get_or_create_model_version(
        db, ModelComponent.SENTIMENT, model.model_name, model.revision, model.config,
    )
    done = set(db.execute(
        select(SentimentPrediction.comment_id)
        .join(Comment, Comment.id == SentimentPrediction.comment_id)
        .where(Comment.policy_document_id == policy_id, SentimentPrediction.model_version_id == mv.id)
    ).scalars())
    todo = [c for c in _comments(db, policy_id) if c.id not in done]
    for i in range(0, len(todo), PREDICT_CHUNK):
        chunk = todo[i : i + PREDICT_CHUNK]
        results = model.predict([c.normalized_text for c in chunk])
        for c, r in zip(chunk, results):
            db.add(SentimentPrediction(comment_id=c.id, label=SentimentLabel(r.label), score=r.score, model_version_id=mv.id))
        db.commit()
        if progress:
            progress("sentiment", "progress", done=i + len(chunk), total=len(todo))
    db.commit()
    report.log(f"sentiment: scored {len(todo)} comment(s) with {model.model_name} ({len(done)} already scored)")
    return len(todo), len(done)


def run_stance(db: Session, policy_id: int, model: StanceClassifier, report: StepReport, *,
               model_name: str, version_string: str, config: dict, source_data_hash: str | None, note: str,
               target: str = "", progress: Progress | None = None,
               section_for: Callable[[Comment], str] | None = None) -> tuple[int, int]:
    mv = get_or_create_model_version(db, ModelComponent.STANCE_CLASSIFIER, model_name, version_string, config,
                                     source_data_hash)
    ref = f"model:{model_name}"
    done = set(db.execute(
        select(StancePrediction.comment_id)
        .join(Comment, Comment.id == StancePrediction.comment_id)
        .where(Comment.policy_document_id == policy_id, StancePrediction.model_version_id == mv.id)
    ).scalars())
    todo = [c for c in _comments(db, policy_id) if c.id not in done]
    for i in range(0, len(todo), PREDICT_CHUNK):
        chunk = todo[i : i + PREDICT_CHUNK]
        results = model.predict_batch([(c.normalized_text, target, section_for(c) if section_for else "")
                                       for c in chunk])
        probs = getattr(model, "last_probabilities", None) or [None] * len(chunk)
        for c, r, pr in zip(chunk, results, probs):
            review = getattr(r, "review_reason", None)
            # Zero-shot class probabilities are kept in the note for reviewers; they are uncalibrated,
            # so `confidence` stays empty.
            full_note = note if not pr else note + " p(" + ", ".join(f"{k} {v:.2f}" for k, v in pr.items()) + ")"
            if review:
                full_note += f" Needs human review: {review}."
            db.add(StancePrediction(
                comment_id=c.id, label=StanceLabel(r.label) if r.label else None, exclusion_code=None,
                confidence=None, notes=full_note, source=PredictionSource.MODEL, annotator_or_model_ref=ref,
                model_version_id=mv.id, pass_number=1, review_reason=review,
            ))
        db.commit()
        if progress:
            progress("stance", "progress", done=i + len(chunk), total=len(todo))
    db.commit()
    report.log(f"stance: {len(todo)} PROVISIONAL prediction(s) from {model_name} ({len(done)} already predicted)")
    return len(todo), len(done)


def policy_chunks(policy_text: list[str], min_chars: int = 40) -> list[str]:
    """Paragraph-sized pieces of the policy text to compare comments against."""
    out = []
    for section in policy_text:
        for para in section.split("\n"):
            para = " ".join(para.split())
            if len(para) >= min_chars:
                out.append(para)
    return out


def offtopic_threshold_for(embedding_model: str, override: float | None = None) -> float | None:
    """Explicit value > POLICYLENS_OFFTOPIC_THRESHOLD > per-model default; 0 or None disables."""
    if override is not None:
        return override or None
    env = os.environ.get("POLICYLENS_OFFTOPIC_THRESHOLD", "").strip()
    if env:
        return float(env) or None
    return DEFAULT_OFFTOPIC_THRESHOLDS.get(embedding_model)


def run_clusters(db: Session, policy_id: int, embedder: EmbeddingProvider, grouper: ConcernGrouper,
                 report: StepReport, recluster: bool = False, policy_text: list[str] | None = None,
                 offtopic_threshold: float | None = None) -> tuple[str, str]:
    """Off-topic first: comments whose best cosine similarity to any paragraph of
    the policy text is below the threshold go into one off-topic group, so they
    do not pull the topical clusters around. The rest is clustered as before.
    Returns (status, message): status "completed" or "skipped"."""
    import numpy as np

    comments = _comments(db, policy_id)
    current = group_memberships(db, policy_id)
    if current and not recluster and set(current) == {c.id for c in comments}:
        report.log("clusters: up to date (use --recluster to run again)")
        return "completed", f"up to date: the latest clustering run already covers all {len(comments)} comments"
    if len(comments) < 6:
        report.log(f"clusters: skipped, only {len(comments)} comment(s)")
        return "skipped", f"only {len(comments)} comment(s); at least {MIN_TO_CLUSTER} are needed to form groups"

    ids = [c.id for c in comments]
    chunks = policy_chunks(policy_text or [])
    threshold = offtopic_threshold_for(embedder.model_name, offtopic_threshold) if chunks else None
    # One call, one vector space: required for the corpus-fitted TF-IDF fallback.
    all_vecs = embedder.embed([c.normalized_text for c in comments] + (chunks if threshold else []))
    vectors = all_vecs[: len(ids)]
    emb = dict(zip(ids, vectors))

    offtopic: list[int] = []
    relevance_stats, exempt = None, 0
    if threshold:
        rel = (np.asarray(vectors) @ np.asarray(all_vecs[len(ids):]).T).max(axis=1)
        # Only comments in the policy text's script are eligible: cross-script similarity runs
        # lower even with a multilingual embedder (MyGov: Devanagari median 0.25 vs Latin 0.47
        # against English policy text), so a flat threshold would flag them for their script.
        policy_script = dominant_script(" ".join(chunks))
        eligible = [dominant_script(c.normalized_text) == policy_script for c in comments]
        exempt = eligible.count(False)
        offtopic = [cid for cid, r, ok in zip(ids, rel, eligible) if ok and r < threshold]
        relevance_stats = {k: round(float(v), 4) for k, v in zip(("p10", "p25", "median", "p75", "p90"),
                                                                    np.percentile(rel, [10, 25, 50, 75, 90]))}
    elif not chunks:
        report.log("clusters: no policy text uploaded, so no off-topic group")
    on_topic = [cid for cid in ids if cid not in set(offtopic)]

    assignments = []
    if len(on_topic) >= MIN_TO_CLUSTER:
        assignments = grouper.fit_predict(on_topic, [emb[cid] for cid in on_topic])
    else:
        report.log(f"clusters: only {len(on_topic)} on-topic comment(s); not clustered")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    mv = get_or_create_model_version(
        db, ModelComponent.CLUSTERING, f"{embedder.model_name}+{grouper.method_name}", f"policy{policy_id}-{run_id}",
        {"embedding_model": embedder.model_name, "embedding_dim": embedder.dimension,
         "method": grouper.method_name, "params": getattr(grouper, "params", {}), "n_comments": len(ids),
         "offtopic": {"threshold": threshold, "policy_chunks": len(chunks), "n_offtopic": len(offtopic),
                      "n_exempt_other_script": exempt, "relevance_percentiles": relevance_stats,
                      "calibrated": False}},
    )

    by_label: dict[int, list[int]] = {}
    for a in assignments:
        by_label.setdefault(a.group_label, []).append(a.comment_id)
    texts = {c.id: display_text(c) for c in comments}
    selector, summarizer = CentroidSimilarityRepresentativeSelector(), ExtractiveSummarizer()

    if offtopic:
        group = ConcernGroup(policy_document_id=policy_id, model_version_id=mv.id, method="policy_relevance",
                             hyperparameters={"threshold": threshold}, size=len(offtopic), is_noise=False,
                             is_off_topic=True)
        db.add(group)
        db.flush()
        db.add_all(GroupMembership(comment_id=cid, group_id=group.id, model_version_id=mv.id) for cid in offtopic)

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
    msg = (f"{n_groups} group(s) via {embedder.model_name} + {grouper.method_name}, {noise} unassigned, "
           f"{len(offtopic)} off-topic" + (f" (relevance < {threshold:g}; {exempt} in another script not checked)"
                                         if threshold else ""))
    report.log(f"clusters: {msg}")
    return "completed", msg


def policy_texts(db: Session, policy_id: int) -> list[str]:
    """Section texts of the policy's latest uploaded document version (empty if none)."""
    latest = db.execute(
        select(PolicySection.policy_document_version_id).where(PolicySection.policy_document_id == policy_id)
        .order_by(PolicySection.policy_document_version_id.desc())
    ).scalars().first()
    if latest is None:
        return []
    return list(db.execute(
        select(PolicySection.section_text).where(PolicySection.policy_document_version_id == latest)
        .order_by(PolicySection.order_index)
    ).scalars())


def analyze(db: Session, policy_id: int, steps=ALL_STEPS, *, allow_download: bool = False,
            recluster: bool = False, stance_model: str | None = None, stance_target: str | None = None,
            offtopic_threshold: float | None = None, progress: Progress | None = None) -> StepReport:
    """Build the real models and run the requested steps for one policy.

    With `progress`, each step's outcome is reported through it and an exception in one step is
    recorded as that step's failure (after a rollback) instead of ending the run."""
    report = StepReport(policy_id)
    if db.get(PolicyDocument, policy_id) is None:
        raise SystemExit(f"Policy {policy_id} not found")

    def step(name: str, body: Callable[[], tuple[str, str]]) -> None:
        if name not in steps:
            return
        if progress:
            progress(name, "running")
        try:
            status, message = body()
        except Exception as e:  # noqa: BLE001 -- recorded as this step's failure; the next step still runs
            if progress is None:
                raise
            db.rollback()
            reason = f"{type(e).__name__}: {e}"[:500]
            report.log(f"{name}: FAILED -- {reason}")
            progress(name, "failed", reason)
            return
        if progress:
            progress(name, status, message)

    step("validate", lambda: ("completed", f"checked {run_validate(db, policy_id, report)} new comment(s) "
                                           "for contact details and trivial text"))
    step("sentiment", lambda: _sentiment_step(db, policy_id, report, allow_download, progress))
    step("stance", lambda: _stance_step(db, policy_id, report, allow_download, stance_model, stance_target, progress))
    step("clusters", lambda: _clusters_step(db, policy_id, report, allow_download, recluster, offtopic_threshold))
    return report


def _sentiment_step(db, policy_id, report, allow_download, progress) -> tuple[str, str]:
    from ml.pipeline.sentiment import PretrainedSentimentClassifier, SentimentModelUnavailable

    try:
        model = PretrainedSentimentClassifier(allow_download=allow_download)
    except SentimentModelUnavailable as e:
        report.log(f"sentiment: SKIPPED -- {e}")
        return "skipped", f"model unavailable: {e}"[:500]
    new, old = run_sentiment(db, policy_id, model, report, progress)
    return "completed", f"scored {new} comment(s) with {model.model_name} ({old} already scored)"


def _stance_step(db, policy_id, report, allow_download, stance_model, stance_target, progress) -> tuple[str, str]:
    from ml.pipeline.stance import (
        PROVISIONAL_NOTE,
        ZEROSHOT_NOTE,
        StanceModelUnavailable,
        ZeroShotNliStanceClassifier,
        load_stance_classifier,
        stance_target_from_title,
    )

    target = stance_target or stance_target_from_title(db.get(PolicyDocument, policy_id).title)
    try:
        clf = load_stance_classifier(stance_model, target=target, allow_download=allow_download)
    except StanceModelUnavailable as e:
        report.log(f"stance: SKIPPED -- {e}")
        return "skipped", f"model unavailable: {e}"[:500]
    zero_shot = isinstance(clf, ZeroShotNliStanceClassifier)
    if getattr(clf, "config", {}).get("provider") == "ollama":
        return _ollama_stance_step(db, policy_id, report, clf, target, progress)
    new, old = run_stance(
        db, policy_id, clf, report, model_name=clf.model_name, version_string=clf.version_string,
        config=clf.config, source_data_hash=clf.source_data_hash,
        note=ZEROSHOT_NOTE if zero_shot else PROVISIONAL_NOTE, target=target if zero_shot else "",
        progress=progress,
    )
    return "completed", f"{new} PROVISIONAL prediction(s) from {clf.model_name} ({old} already predicted)"


def ollama_policy_context(db: Session, policy_id: int, target: str) -> tuple[str, Callable[[Comment], str]]:
    """Bounded, policy-aware context for the LLM: the stance target and a short excerpt of the policy
    description; per comment, the label and opening text of the section it was submitted on (if any).
    Never the whole document."""
    from ml.pipeline.ollama_stance import build_target

    policy = db.get(PolicyDocument, policy_id)
    context = build_target(target, excerpt=(policy.description or "")[:400] if policy else "")
    labels = {sid: (lab, txt) for sid, lab, txt in db.execute(
        select(PolicySection.id, PolicySection.section_label, PolicySection.section_text)
        .where(PolicySection.policy_document_id == policy_id)).all()}

    def section_for(c: Comment) -> str:
        if c.policy_section_id not in labels:
            return ""
        lab, txt = labels[c.policy_section_id]
        txt = " ".join((txt or "").split())
        return f"{lab}: {txt[:200]}" if txt else lab

    return context, section_for


def _ollama_stance_step(db, policy_id, report, clf, target, progress) -> tuple[str, str]:
    """Experimental Ollama provider. Unavailability mid-run raises (the job fails with an actionable message);
    chunks already committed are kept and a retry continues where it stopped (same model version)."""
    from ml.pipeline.ollama_stance import OLLAMA_NOTE, OllamaUnavailable

    context, section_for = ollama_policy_context(db, policy_id, target)
    try:
        new, old = run_stance(
            db, policy_id, clf, report, model_name=clf.model_name, version_string=clf.version_string,
            config=clf.config, source_data_hash=None, note=OLLAMA_NOTE, target=context, progress=progress,
            section_for=section_for,
        )
    except OllamaUnavailable as e:
        db.rollback()
        raise RuntimeError(f"stance (Ollama) stopped: {e} Results stored so far are kept; run the analysis "
                           "again after Ollama is available to continue.") from None
    review = db.execute(
        select(func.count()).select_from(StancePrediction).join(Comment, Comment.id == StancePrediction.comment_id)
        .join(ModelVersion, ModelVersion.id == StancePrediction.model_version_id)
        .where(Comment.policy_document_id == policy_id, ModelVersion.version_string == clf.version_string,
               StancePrediction.review_reason.is_not(None))).scalar_one()
    msg = (f"{new} EXPERIMENTAL prediction(s) from {clf.model_name} ({old} already predicted; "
           f"{review} need human review; {clf.invalid_responses} invalid model response(s) this run)")
    report.log(f"stance: {msg}")
    return "completed", msg


def _clusters_step(db, policy_id, report, allow_download, recluster, offtopic_threshold) -> tuple[str, str]:
    from ml.pipeline.embeddings import load_embedding_provider
    from ml.pipeline.grouping import AdaptiveConcernGrouper

    embedder = load_embedding_provider(allow_download)
    status, message = run_clusters(db, policy_id, embedder, AdaptiveConcernGrouper(), report, recluster,
                                   policy_text=policy_texts(db, policy_id), offtopic_threshold=offtopic_threshold)
    if embedder.model_name == "tfidf-svd":
        message += ("; FALLBACK: the pretrained embedding model is not available locally, so TF-IDF + SVD "
                    "vectors were used (documented fallback; groups are word-overlap based)")
    return status, message


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    target = ap.add_mutually_exclusive_group(required=True)
    target.add_argument("--policy-id", type=int)
    target.add_argument("--all", action="store_true", help="analyze every policy in the database")
    ap.add_argument("--steps", default=",".join(ALL_STEPS), help=f"comma-separated subset of {','.join(ALL_STEPS)}")
    ap.add_argument("--allow-download", action="store_true", help="allow a one-time Hugging Face model download")
    ap.add_argument("--recluster", action="store_true", help="run clustering again even if it is up to date")
    ap.add_argument("--stance-model", choices=("tfidf", "zeroshot", "ollama"), default=None,
                    help="provisional stance model (default: POLICYLENS_STANCE_MODEL, else the evaluated default)")
    ap.add_argument("--stance-target", default=None,
                    help="what stance is about, for zero-shot (default: derived from the policy title)")
    ap.add_argument("--offtopic-threshold", type=float, default=None,
                    help="policy-relevance cut-off for the off-topic group (default: POLICYLENS_OFFTOPIC_THRESHOLD "
                         "or the built-in default; needs an uploaded policy document; 0 disables)")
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
            analyze(db, pid, steps, allow_download=args.allow_download, recluster=args.recluster,
                    stance_model=args.stance_model, stance_target=args.stance_target,
                    offtopic_threshold=args.offtopic_threshold)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
