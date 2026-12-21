"""Analysis jobs: start the real pipeline from the application, follow its stages, list past runs.
See services/analysis_jobs.py."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.analysis_job import AnalysisJob
from backend.app.services import analysis_jobs as svc
from backend.app.services import audit
from backend.app.services.authz import CurrentUser, require_admin, require_reviewer

router = APIRouter(tags=["analysis"])


class AnalysisJobOut(BaseModel):
    id: int
    policy_document_id: int
    status: str
    requested_by: str
    options: dict[str, Any]
    stages: list[dict[str, Any]]
    result: dict[str, Any]
    error: Optional[str]
    comment_count: Optional[int]
    created_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]


class AnalysisStatusOut(BaseModel):
    policy_document_id: int
    freshness: dict[str, Any]
    active_job: Optional[AnalysisJobOut]
    last_finished_job: Optional[AnalysisJobOut]
    model_downloads_allowed: bool


class StartAnalysisIn(BaseModel):
    force_recluster: bool = False


def get_job_runner(request: Request) -> svc.AnalysisJobRunner:
    runner = getattr(request.app.state, "job_runner", None)
    if runner is None:
        raise HTTPException(status_code=503, detail="The analysis service is not running.")
    return runner


def _require_policy(db: Session, policy_id: int) -> None:
    if not svc.policy_exists(db, policy_id):
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")


@router.post("/policies/{policy_id}/analysis-jobs", response_model=AnalysisJobOut, status_code=202)
def start_analysis(policy_id: int, payload: StartAnalysisIn | None = None, db: Session = Depends(get_db),
                   admin: CurrentUser = Depends(require_admin), runner: svc.AnalysisJobRunner = Depends(get_job_runner)):
    _require_policy(db, policy_id)
    try:
        job_id = runner.submit(policy_id, admin.actor, force_recluster=bool(payload and payload.force_recluster))
    except svc.JobConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    audit.record(db, admin.actor, "analysis.requested", policy_id, job_id=job_id)
    db.commit()
    db.expire_all()
    return svc.job_dict(db.get(AnalysisJob, job_id))


@router.get("/policies/{policy_id}/analysis-jobs", response_model=list[AnalysisJobOut])
def list_analysis_jobs(policy_id: int, limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db),
                       _user: CurrentUser = Depends(require_reviewer)):
    _require_policy(db, policy_id)
    return [svc.job_dict(j) for j in svc.latest_jobs(db, policy_id, limit)]


@router.get("/analysis-jobs/{job_id}", response_model=AnalysisJobOut)
def get_analysis_job(job_id: int, db: Session = Depends(get_db), _user: CurrentUser = Depends(require_reviewer)):
    job = db.get(AnalysisJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Analysis job {job_id} not found")
    return svc.job_dict(job)


@router.get("/policies/{policy_id}/analysis/status", response_model=AnalysisStatusOut)
def analysis_status(policy_id: int, db: Session = Depends(get_db), _user: CurrentUser = Depends(require_reviewer)):
    _require_policy(db, policy_id)
    jobs = svc.latest_jobs(db, policy_id, 20)
    active = next((j for j in jobs if j.status in svc.ACTIVE), None)
    finished = next((j for j in jobs if j.status in svc.FINISHED), None)
    return AnalysisStatusOut(
        policy_document_id=policy_id, freshness=svc.freshness(db, policy_id),
        active_job=svc.job_dict(active) if active else None,
        last_finished_job=svc.job_dict(finished) if finished else None,
        model_downloads_allowed=svc.downloads_allowed(),
    )
