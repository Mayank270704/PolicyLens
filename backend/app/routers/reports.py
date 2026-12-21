"""Reports and downloads (staff only). Every figure is computed by the same functions as the reviewer
dashboard (services/review.py via services/reporting.py), so a report and the dashboard always agree."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.policy import PolicyDocument
from backend.app.schemas.report import PolicyReportOut
from backend.app.services import audit
from backend.app.services import reporting
from backend.app.services import review as rv
from backend.app.services.authz import CurrentUser, require_reviewer

router = APIRouter(tags=["reports"])


@router.get("/policies/{policy_id}/report", response_model=PolicyReportOut)
def get_policy_report(policy_id: int, db: Session = Depends(get_db),
                      _user: CurrentUser = Depends(require_reviewer)) -> PolicyReportOut:
    """Stance and concern-group totals for one policy. `completeness_flags` says which parts of the
    pipeline have produced anything, so a report generated before classification or clustering says so.

    Same rules as the reviewer dashboard: a human label takes precedence over any model prediction for
    the same comment, and only the latest clustering run is counted (earlier runs are history, not
    additional groups)."""
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    ov = rv.compute_overview(db, policy_id)
    stance, clusters, sentiment = ov["stance"], ov["clusters"], ov["sentiment"]
    with_stance = ov["total_comments"] - stance["pending_count"]
    return PolicyReportOut(
        policy_document_id=policy_id,
        generated_at=datetime.now(timezone.utc),
        total_comments=ov["total_comments"],
        total_submissions=ov["total_submissions"],
        stance_distribution=stance["distribution"],
        exclusion_distribution=stance["exclusion_distribution"],
        pending_count=stance["pending_count"],
        needs_review_count=stance.get("needs_review_count", 0),
        human_labelled_count=stance["human_labelled_count"],
        provisional_count=stance["provisional_count"],
        stance_provisional=stance["provisional"],
        sentiment_distribution=sentiment["distribution"],
        sentiment_pending_count=sentiment["pending_count"],
        concern_group_count=clusters["count"],
        noise_comment_count=clusters["noise_comment_count"],
        off_topic_comment_count=clusters["off_topic_comment_count"],
        clustering_model_version_id=clusters["clustering_model_version_id"],
        completeness_flags={
            "has_stance_predictions": with_stance > 0,
            "has_concern_groups": clusters["available"],
            "stance_complete": stance["pending_count"] == 0 and ov["total_comments"] > 0,
            "has_sentiment": sentiment["available"],
        },
    )


ReportKind = Literal["summary", "sentiment-stance", "concerns", "comments"]
ReportFormat = Literal["json", "csv", "html", "pdf"]
_ALLOWED = {
    "summary": {"json", "html", "pdf"},
    "sentiment-stance": {"csv", "json"},
    "concerns": {"csv", "json"},
    "comments": {"csv"},
}
_MEDIA = {"json": "application/json", "csv": "text/csv; charset=utf-8", "html": "text/html; charset=utf-8",
          "pdf": "application/pdf"}


def _slug(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:40] or "consultation"


@router.get("/policies/{policy_id}/reports/{kind}.{fmt}")
def download_report(policy_id: int, kind: ReportKind, fmt: ReportFormat, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(require_reviewer)):
    """summary.json|html|pdf: the consultation report. sentiment-stance.csv|json, concerns.csv|json:
    the distributions and concern groups. comments.csv: comment-level analysis export (PII-redacted text,
    omitted for export-restricted consultations)."""
    policy = db.get(PolicyDocument, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    if fmt not in _ALLOWED[kind]:
        raise HTTPException(status_code=404, detail=f"'{kind}' is available as {', '.join(sorted(_ALLOWED[kind]))}")
    if kind == "comments":
        body: bytes | str = reporting.comments_csv(db, policy_id)
    elif fmt == "csv":
        body = (reporting.sentiment_stance_csv if kind == "sentiment-stance" else reporting.concerns_csv)(db, policy_id)
    else:
        report = reporting.build_report(db, policy_id)
        if kind == "sentiment-stance":
            report = {k: report[k] for k in ("report_version", "generated_at", "consultation", "coverage", "sentiment",
                                             "stance", "missing_components", "disclaimers")}
        elif kind == "concerns":
            report = {k: report[k] for k in ("report_version", "generated_at", "consultation", "comment_text_included",
                                             "concern_groups", "disclaimers")}
        body = (json.dumps(report, indent=2, ensure_ascii=False, default=str) if fmt == "json"
                else reporting.report_html(report) if fmt == "html" else reporting.report_pdf(report))
    audit.record(db, user.actor, "report.downloaded", policy_id, kind=kind, format=fmt)
    db.commit()
    filename = f"policylens-{policy_id}-{_slug(policy.title)}-{kind}.{fmt}"
    return Response(content=body, media_type=_MEDIA[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "Cache-Control": "no-store"})
