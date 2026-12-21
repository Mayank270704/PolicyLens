"""Background analysis jobs: the application's "Run analysis" button.

One worker thread inside the API process runs jobs one at a time, in request order. That bound is
deliberate for a CPU-first machine with about 16 GB of RAM: only one set of models (sentiment ~0.5 GB,
stance, embeddings) is loaded at a time, the models are released when a job ends, and the API keeps
answering requests while a job runs (PyTorch releases the GIL during inference).

Lifecycle of a job row (models/analysis_job.py):
  queued -> running -> completed   every requested step completed
                    -> partial     at least one step completed, but at least one was skipped (model not
                                   available) or failed
                    -> failed      no step completed, or the job crashed outside a step
  queued/running -> interrupted    the application stopped before the job finished (set at the next start
                                   by recover_interrupted; partial results already committed are kept, and
                                   the next run continues from them because every step is idempotent)
Only one queued or running job per consultation is allowed (a second request gets 409).

The job runs the real pipeline, ml.pipeline.analyze_policy.analyze, with a progress callback; the stage
records are exactly what the pipeline reported. Models are never downloaded unless the application was
started with downloads allowed (POLICYLENS_ALLOW_MODEL_DOWNLOAD=1, scripts/run_app.py
--allow-model-downloads).

Freshness (`freshness`): results are stale when comments were added after the latest sentiment/stance
pass, when the latest clustering run does not cover the current comments, or when a newer policy document
was processed after that clustering run (its text decides the off-topic group). A job re-clusters
automatically in the last two cases.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.models.analysis_job import AnalysisJob
from backend.app.models.comment import Comment
from backend.app.models.concern import ConcernGroup
from backend.app.models.policy import PolicyDocument
from backend.app.models.sentiment import SentimentPrediction
from backend.app.models.stance import StancePrediction
from backend.app.models.versioning import ModelVersion

log = logging.getLogger(__name__)

QUEUED, RUNNING, COMPLETED, PARTIAL, FAILED, INTERRUPTED = (
    "queued", "running", "completed", "partial", "failed", "interrupted")
ACTIVE = (QUEUED, RUNNING)
FINISHED = (COMPLETED, PARTIAL, FAILED, INTERRUPTED)
STAGES = ("validate", "sentiment", "stance", "clusters")
STAGE_TITLES = {"validate": "Validation and privacy check", "sentiment": "Sentiment (tone)",
                "stance": "Stance (provisional)", "clusters": "Concern groups and summaries"}


class JobConflict(RuntimeError):
    def __init__(self, job_id: int):
        super().__init__(f"Analysis job #{job_id} for this consultation is already queued or running.")
        self.job_id = job_id


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def downloads_allowed() -> bool:
    return os.environ.get("POLICYLENS_ALLOW_MODEL_DOWNLOAD", "").strip().lower() in ("1", "true", "yes")


def _real_analyze(db: Session, policy_id: int, *, recluster: bool, progress: Callable[..., None]) -> None:
    from ml.pipeline.analyze_policy import analyze

    analyze(db, policy_id, allow_download=downloads_allowed(), recluster=recluster, progress=progress)


def final_status(stages: list[dict]) -> str:
    states = [s.get("status") for s in stages]
    if states and all(s == "completed" for s in states):
        return COMPLETED
    if any(s == "completed" for s in states):
        return PARTIAL
    return FAILED


class AnalysisJobRunner:
    def __init__(self, session_factory: sessionmaker, analyze_fn: Callable[..., None] | None = None):
        self._sessions = session_factory
        self._analyze = analyze_fn or _real_analyze
        self._queue: "queue.Queue[int | None]" = queue.Queue()
        self._lock = threading.Lock()  # serialises the "one active job per consultation" check
        self._thread: threading.Thread | None = None
        self.worker_id = f"pid{os.getpid()}"

    # ---- lifecycle ---------------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="policylens-analysis", daemon=True)
                self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout)

    def recover_interrupted(self) -> int:
        """Marks every job left queued or running by an earlier process as interrupted. Call once at
        start-up, before the worker takes new jobs."""
        with self._sessions() as db:
            jobs = db.execute(select(AnalysisJob).where(AnalysisJob.status.in_(ACTIVE))).scalars().all()
            for job in jobs:
                was = job.status
                job.status = INTERRUPTED
                job.finished_at = _now()
                job.error = (f"The application stopped while this job was {was}. Results committed before the "
                             "stop are kept; run the analysis again to finish (completed work is not repeated).")
                job.stages = [dict(s, status="interrupted") if s.get("status") in ("running", "pending") else s
                              for s in (job.stages or [])]
            db.commit()
            return len(jobs)

    # ---- requests ----------------------------------------------------------------

    def submit(self, policy_id: int, requested_by: str, *, force_recluster: bool = False) -> int:
        with self._lock, self._sessions() as db:
            active = db.execute(
                select(AnalysisJob.id).where(AnalysisJob.policy_document_id == policy_id,
                                             AnalysisJob.status.in_(ACTIVE))
            ).scalars().first()
            if active is not None:
                raise JobConflict(active)
            job = AnalysisJob(
                policy_document_id=policy_id, status=QUEUED, requested_by=requested_by[:200],
                options={"force_recluster": force_recluster, "allow_model_download": downloads_allowed()},
                stages=[{"name": n, "title": STAGE_TITLES[n], "status": "pending"} for n in STAGES],
                result={},
            )
            db.add(job)
            db.commit()
            job_id = job.id
        self.start()
        self._queue.put(job_id)
        return job_id

    # ---- worker ------------------------------------------------------------------

    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            if job_id is None:
                return
            try:
                self.run_job(job_id)
            except BaseException:  # noqa: BLE001 -- the worker must survive any one job; run_job already
                # recorded the failure on the job, so nothing stays queued or running
                log.exception("analysis job %s crashed outside the pipeline", job_id)

    def _update(self, job_id: int, fn: Callable[[AnalysisJob], None], attempts: int = 4) -> None:
        """Applies `fn` to the job and commits; retried when the database is briefly locked (an import
        or a burst of portal submissions writing at the same moment)."""
        import time

        from sqlalchemy.exc import OperationalError

        for attempt in range(1, attempts + 1):
            try:
                with self._sessions() as db:
                    job = db.get(AnalysisJob, job_id)
                    fn(job)
                    db.commit()
                    return
            except OperationalError:
                if attempt == attempts:
                    raise
                time.sleep(0.25 * attempt)

    def run_job(self, job_id: int) -> None:
        """Runs one job. Whatever goes wrong -- in the pipeline, or around it (reading freshness, saving
        progress, the database being locked) -- the job ends in a finished state: it never stays queued
        or running while the application is up."""
        try:
            self._run_job(job_id)
        except BaseException as e:  # noqa: BLE001 -- recorded on the job below
            log.warning("analysis job %s failed outside the pipeline: %s", job_id, type(e).__name__)
            self._force_finish(job_id, f"{type(e).__name__}: {e}"[:1000])
            if not isinstance(e, Exception):
                raise

    def _force_finish(self, job_id: int, error: str, attempts: int = 5) -> None:
        """Marks a job that is still queued or running as failed, in a fresh session, retrying if the
        database is briefly locked. If even that fails, the next start-up marks it interrupted."""
        import time

        for attempt in range(1, attempts + 1):
            try:
                with self._sessions() as db:
                    job = db.get(AnalysisJob, job_id)
                    if job is None or job.status not in ACTIVE:
                        return
                    job.stages = [dict(s, status="failed", message=s.get("message") or "not run because the job stopped")
                                  if s.get("status") in ("pending", "running") else s for s in (job.stages or [])]
                    job.status = FAILED
                    job.error = error
                    job.finished_at = _now()
                    db.commit()  # the state first: nothing below may leave the job active
                    try:
                        job.result = freshness(db, job.policy_document_id)
                        db.commit()
                    except Exception:  # noqa: BLE001 -- the result is optional
                        db.rollback()
                    return
            except Exception:  # noqa: BLE001
                log.exception("could not record the failure of analysis job %s (attempt %s)", job_id, attempt)
                time.sleep(0.2 * attempt)

    def _run_job(self, job_id: int) -> None:
        with self._sessions() as db:
            job = db.get(AnalysisJob, job_id)
            if job is None or job.status != QUEUED:
                return
            policy_id = job.policy_document_id
            fresh = freshness(db, policy_id)
            recluster = bool(job.options.get("force_recluster")) or fresh["document_changed_since_clustering"]
            job.status = RUNNING
            job.started_at = _now()
            job.worker = self.worker_id
            job.comment_count = fresh["comment_count"]
            job.options = dict(job.options, recluster=recluster)
            db.commit()

        stage_state: dict[str, dict] = {}

        def progress(stage: str, status: str, message: str | None = None, **info) -> None:
            def apply(job: AnalysisJob) -> None:
                stages = [dict(s) for s in job.stages]
                for s in stages:
                    if s["name"] != stage:
                        continue
                    if status == "progress":
                        s["done"], s["total"] = info.get("done"), info.get("total")
                    else:
                        s["status"] = status
                        if status == "running":
                            s["started_at"] = _now().isoformat()
                        else:
                            s["finished_at"] = _now().isoformat()
                        if message:
                            s["message"] = message
                    stage_state[stage] = s
                job.stages = stages
            self._update(job_id, apply)

        error = None
        try:
            with self._sessions() as db:
                self._analyze(db, policy_id, recluster=recluster, progress=progress)
        except BaseException as e:  # noqa: BLE001 -- recorded on the job; SystemExit from the pipeline included
            error = f"{type(e).__name__}: {e}"[:1000]
            log.warning("analysis job %s failed: %s", job_id, type(e).__name__)

        try:
            with self._sessions() as db:
                result = freshness(db, policy_id)
        except Exception as e:  # noqa: BLE001 -- the stages' outcome stands; the summary is optional
            result = {"error": f"could not measure the results: {type(e).__name__}"}

        def finish(job: AnalysisJob) -> None:
            stages = [dict(s) for s in job.stages]
            for s in stages:
                if s.get("status") in ("pending", "running"):
                    s["status"] = "failed" if error else "skipped"
                    s.setdefault("message", "not run because the job stopped" if error else "not run")
            job.stages = stages
            job.status = FAILED if error else final_status(stages)
            job.error = error
            job.finished_at = _now()
            job.result = result
        self._update(job_id, finish)


# ---- read side -------------------------------------------------------------------------

def job_dict(job: AnalysisJob) -> dict:
    return {
        "id": job.id, "policy_document_id": job.policy_document_id, "status": job.status,
        "requested_by": job.requested_by, "options": job.options or {}, "stages": job.stages or [],
        "result": job.result or {}, "error": job.error, "comment_count": job.comment_count,
        "created_at": job.created_at, "started_at": job.started_at, "finished_at": job.finished_at,
    }


def latest_jobs(db: Session, policy_id: int, limit: int = 20) -> list[AnalysisJob]:
    return list(db.execute(
        select(AnalysisJob).where(AnalysisJob.policy_document_id == policy_id)
        .order_by(AnalysisJob.id.desc()).limit(limit)
    ).scalars())


def configured_models() -> dict[str, str]:
    """The model names the next analysis run will use (the same settings ml/pipeline reads), without
    loading any model: the sentiment model's name, and the stance model's name as stored on its
    predictions (the TF-IDF artifact directory's name, or the zero-shot model's name)."""
    from ml.pipeline.sentiment import DEFAULT_SENTIMENT_MODEL
    from ml.pipeline.stance import DEFAULT_STANCE_MODEL, DEFAULT_STANCE_MODEL_DIR, DEFAULT_ZEROSHOT_MODEL

    kind = (os.environ.get("POLICYLENS_STANCE_MODEL") or DEFAULT_STANCE_MODEL).lower()
    if kind == "zeroshot":
        stance = os.environ.get("POLICYLENS_ZEROSHOT_MODEL") or DEFAULT_ZEROSHOT_MODEL
    elif kind == "ollama":  # experimental local LLM; the name stored on its predictions
        from ml.pipeline.ollama_stance import DEFAULT_OLLAMA_MODEL

        stance = "ollama:" + (os.environ.get("POLICYLENS_OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL)
    else:
        stance = os.path.basename(os.path.normpath(os.environ.get("POLICYLENS_STANCE_MODEL_DIR", str(DEFAULT_STANCE_MODEL_DIR))))
    return {"sentiment": os.environ.get("POLICYLENS_SENTIMENT_MODEL", DEFAULT_SENTIMENT_MODEL), "stance": stance}


def freshness(db: Session, policy_id: int) -> dict:
    """What the stored results cover, measured from the database (no estimates).

    A comment counts as covered for sentiment when the configured sentiment model scored it, and for
    stance when a person labelled it or the configured stance model predicted it. Results from another
    model (the configuration changed since) are *outdated*: still shown, but the next run replaces them.
    Concern groups are *missing* when there are at least MIN_TO_CLUSTER comments and no clustering run
    (the step was skipped or failed), and not applicable below that. `stale_reasons` says, in words, why
    the results are stale; the dashboard and the analysis screen show them."""
    from backend.app.models.enums import PredictionSource
    from backend.app.services import consultations as lifecycle
    from backend.app.services.review import group_memberships, latest_clustering_run
    from ml.pipeline.analyze_policy import MIN_TO_CLUSTER

    models = configured_models()
    comment_ids = set(db.execute(select(Comment.id).where(Comment.policy_document_id == policy_id)).scalars())
    sentiment_rows = db.execute(
        select(SentimentPrediction.comment_id, ModelVersion.name)
        .join(Comment, Comment.id == SentimentPrediction.comment_id)
        .join(ModelVersion, ModelVersion.id == SentimentPrediction.model_version_id)
        .where(Comment.policy_document_id == policy_id)
    ).all()
    sentiment_ids = {cid for cid, _ in sentiment_rows} & comment_ids
    sentiment_current = {cid for cid, name in sentiment_rows if name == models["sentiment"]} & comment_ids
    stance_rows = db.execute(
        select(StancePrediction.comment_id, StancePrediction.source, ModelVersion.name)
        .join(Comment, Comment.id == StancePrediction.comment_id)
        .outerjoin(ModelVersion, ModelVersion.id == StancePrediction.model_version_id)
        .where(Comment.policy_document_id == policy_id)
    ).all()
    stance_ids = {cid for cid, _, _ in stance_rows} & comment_ids
    human_ids = {cid for cid, src, _ in stance_rows if src == PredictionSource.HUMAN} & comment_ids
    model_stance_ids = {cid for cid, src, _ in stance_rows if src == PredictionSource.MODEL} & comment_ids
    stance_current = ({cid for cid, src, name in stance_rows if src == PredictionSource.MODEL and name == models["stance"]}
                      & comment_ids) | human_ids

    clustered = set(group_memberships(db, policy_id))
    run = latest_clustering_run(db, policy_id)
    clustered_at = None
    if run is not None:
        clustered_at = _aware(db.execute(select(ModelVersion.created_at).where(ModelVersion.id == run)).scalar_one())
    doc = lifecycle.latest_processed_version(db, policy_id)
    doc_changed = bool(run is not None and doc is not None and clustered_at is not None
                       and _aware(doc.ingested_at) > clustered_at)
    n = len(comment_ids)
    applicable = n >= MIN_TO_CLUSTER
    out = {
        "comment_count": n,
        "sentiment_scored": len(sentiment_ids),
        "stance_predicted": len(stance_ids),
        "clustered": len(clustered & comment_ids),
        "unclustered_comments": len(comment_ids - clustered) if run is not None else n,
        "clustering_run_at": clustered_at.isoformat() if clustered_at else None,
        "document_changed_since_clustering": doc_changed,
        "group_count": db.execute(
            select(func.count(ConcernGroup.id)).where(ConcernGroup.policy_document_id == policy_id,
                                                      ConcernGroup.model_version_id == run,
                                                      ConcernGroup.is_noise.is_(False),
                                                      ConcernGroup.is_off_topic.is_(False))
        ).scalar_one() if run is not None else 0,
        "configured_models": models,
        "sentiment_current_model": len(sentiment_current),
        "sentiment_missing": n - len(sentiment_ids),
        "sentiment_outdated": len(sentiment_ids - sentiment_current),
        "stance_human_labelled": len(human_ids),
        "stance_current_model": len(stance_current - human_ids),
        "stance_missing": n - len(stance_ids),
        "stance_outdated": len(stance_ids - stance_current),
        "clustering_applicable": applicable,
        "clustering_missing": applicable and run is None,
    }
    reasons = []
    if out["sentiment_missing"]:
        reasons.append(f"{out['sentiment_missing']} comment(s) have no sentiment yet.")
    if out["sentiment_outdated"]:
        reasons.append(f"{out['sentiment_outdated']} comment(s) have sentiment from a model other than the configured "
                       f"one ({models['sentiment']}).")
    if out["stance_missing"]:
        reasons.append(f"{out['stance_missing']} comment(s) have no stance yet.")
    if out["stance_outdated"]:
        reasons.append(f"{out['stance_outdated']} comment(s) have stance from a model other than the configured one "
                       f"({models['stance']}) and no human label.")
    if out["clustering_missing"]:
        reasons.append("There are no concern groups yet (the grouping step has not completed).")
    elif run is not None and out["unclustered_comments"]:
        reasons.append(f"{out['unclustered_comments']} comment(s) were added after the latest grouping.")
    if doc_changed:
        reasons.append("A newer policy document was processed after the latest grouping.")
    out["stale_reasons"] = reasons if n else []
    out["stale"] = bool(n) and bool(reasons)
    out["never_analysed"] = not sentiment_ids and not model_stance_ids and run is None
    last = db.execute(
        select(AnalysisJob).where(AnalysisJob.policy_document_id == policy_id, AnalysisJob.status.in_(FINISHED))
        .order_by(AnalysisJob.id.desc()).limit(1)
    ).scalar_one_or_none()
    out["last_job_status"] = last.status if last else None
    return out


def policy_exists(db: Session, policy_id: int) -> bool:
    return db.get(PolicyDocument, policy_id) is not None
