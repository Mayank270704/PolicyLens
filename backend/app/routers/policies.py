"""Consultations (stored as policy_documents) and their policy documents. Staff only: reviewers read,
administrators change. The public portal has its own read-only endpoints (routers/public.py)."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_db
from backend.app.documents.ingestion import DocumentValidationError, ingest_policy_document
from backend.app.models.comment import Comment
from backend.app.models.policy import PolicyDocument, PolicyDocumentVersion, PolicySection
from backend.app.schemas.common import PaginatedResponse
from backend.app.schemas.policy import (
    ConsultationOut,
    DocumentUploadOut,
    DocumentVersionDetailOut,
    DocumentVersionOut,
    LifecycleOut,
    PolicyDocumentCreate,
    PolicyDocumentOut,
    PolicyDocumentUpdate,
    PolicySectionOut,
)
from backend.app.services import audit
from backend.app.services import consultations as lifecycle
from backend.app.services.authz import CurrentUser, require_admin, require_reviewer
from backend.app.services.pagination import paginate

router = APIRouter(tags=["policies"])


def _policy_or_404(db: Session, policy_id: int) -> PolicyDocument:
    policy = db.get(PolicyDocument, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    return policy


@router.post("/policies", response_model=PolicyDocumentOut, status_code=201)
def create_policy(payload: PolicyDocumentCreate, db: Session = Depends(get_db),
                  admin: CurrentUser = Depends(require_admin)) -> PolicyDocument:
    try:
        lifecycle.check_window(payload.opens_at, payload.closes_at)
    except lifecycle.LifecycleError as e:
        raise HTTPException(status_code=422, detail=str(e))
    policy = PolicyDocument(
        title=payload.title, description=payload.description,
        jurisdiction=payload.jurisdiction, source_url=payload.source_url,
        opens_at=payload.opens_at, closes_at=payload.closes_at, status=lifecycle.DRAFT,
        text_export_restricted=payload.text_export_restricted,
    )
    db.add(policy)
    db.flush()
    audit.record(db, admin.actor, "consultation.created", policy.id)
    db.commit()
    db.refresh(policy)
    return policy


@router.get("/policies", response_model=PaginatedResponse[PolicyDocumentOut])
def list_policies(page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=200),
                  q: Optional[str] = Query(default=None, max_length=200),
                  status: Optional[Literal["draft", "published", "closed"]] = None,
                  db: Session = Depends(get_db), _user: CurrentUser = Depends(require_reviewer)):
    stmt = select(PolicyDocument)
    for term in (q or "").split():
        like = f"%{term}%"
        stmt = stmt.where(or_(PolicyDocument.title.ilike(like), PolicyDocument.description.ilike(like),
                              PolicyDocument.jurisdiction.ilike(like)))
    if status:
        stmt = stmt.where(PolicyDocument.status == status)
    return paginate(db, stmt.order_by(PolicyDocument.id), page, page_size, PolicyDocument, PolicyDocumentOut)


def consultation_out(db: Session, policy: PolicyDocument) -> ConsultationOut:
    counts = db.execute(
        select(func.count(Comment.id), func.coalesce(func.sum(Comment.multiplicity), 0))
        .where(Comment.policy_document_id == policy.id)
    ).one()
    versions = db.execute(
        select(PolicyDocumentVersion.status).where(PolicyDocumentVersion.policy_document_id == policy.id)
        .order_by(PolicyDocumentVersion.version_number.desc())
    ).scalars().all()
    window = lifecycle.feedback_window(policy)
    return ConsultationOut(
        **PolicyDocumentOut.model_validate(policy).model_dump(),
        accepting_feedback=window.accepting, feedback_status=window.reason,
        comment_count=counts[0], submission_count=int(counts[1]), document_count=len(versions),
        latest_document_status=(versions[0].value if hasattr(versions[0], "value") else versions[0]) if versions else None,
    )


@router.get("/policies/{policy_id}", response_model=PolicyDocumentOut)
def get_policy(policy_id: int, db: Session = Depends(get_db),
               _user: CurrentUser = Depends(require_reviewer)) -> PolicyDocument:
    return _policy_or_404(db, policy_id)


@router.get("/consultations/{policy_id}", response_model=ConsultationOut)
def get_consultation(policy_id: int, db: Session = Depends(get_db), _user: CurrentUser = Depends(require_reviewer)):
    return consultation_out(db, _policy_or_404(db, policy_id))


@router.patch("/policies/{policy_id}", response_model=ConsultationOut)
def update_policy(policy_id: int, payload: PolicyDocumentUpdate, db: Session = Depends(get_db),
                  admin: CurrentUser = Depends(require_admin)):
    policy = _policy_or_404(db, policy_id)
    changes = payload.model_dump(exclude_unset=True)
    if "title" in changes and changes["title"] is None:
        raise HTTPException(status_code=422, detail="title cannot be removed")
    if policy.status == lifecycle.CLOSED and {"opens_at", "closes_at"} & set(changes):
        raise HTTPException(status_code=409, detail="The dates of a closed consultation cannot be changed.")
    new_close = changes.get("closes_at")
    if (policy.status == lifecycle.PUBLISHED and new_close is not None
            and lifecycle.aware(new_close) != lifecycle.aware(policy.closes_at)
            and lifecycle.aware(new_close) <= lifecycle.now()):
        # Moving the closing date into the past would stop feedback while the consultation still shows
        # as published; ending it early is what Close is for (it records who closed it, and when).
        raise HTTPException(status_code=422, detail="The closing date of a published consultation cannot be "
                                                    "moved into the past; use Close to end feedback now.")
    opens = changes.get("opens_at", policy.opens_at)
    closes = changes.get("closes_at", policy.closes_at)
    try:
        lifecycle.check_window(opens, closes)
    except lifecycle.LifecycleError as e:
        raise HTTPException(status_code=422, detail=str(e))
    for field, value in changes.items():
        setattr(policy, field, value)
    policy.updated_at = lifecycle.now()
    audit.record(db, admin.actor, "consultation.updated", policy.id, fields=sorted(changes))
    db.commit()
    db.refresh(policy)
    return consultation_out(db, policy)


@router.post("/policies/{policy_id}/publish", response_model=LifecycleOut)
def publish_policy(policy_id: int, db: Session = Depends(get_db), admin: CurrentUser = Depends(require_admin)):
    policy = _policy_or_404(db, policy_id)
    try:
        warnings = lifecycle.publish(db, policy)
    except lifecycle.LifecycleError as e:
        raise HTTPException(status_code=409, detail=str(e))
    audit.record(db, admin.actor, "consultation.published", policy.id)
    db.commit()
    db.refresh(policy)
    return LifecycleOut(consultation=consultation_out(db, policy), warnings=warnings)


@router.post("/policies/{policy_id}/close", response_model=LifecycleOut)
def close_policy(policy_id: int, db: Session = Depends(get_db), admin: CurrentUser = Depends(require_admin)):
    policy = _policy_or_404(db, policy_id)
    try:
        lifecycle.close(db, policy)
    except lifecycle.LifecycleError as e:
        raise HTTPException(status_code=409, detail=str(e))
    audit.record(db, admin.actor, "consultation.closed", policy.id)
    db.commit()
    db.refresh(policy)
    return LifecycleOut(consultation=consultation_out(db, policy))


# ---- documents ---------------------------------------------------------------------

@router.post("/policies/{policy_id}/documents", status_code=201, response_model=DocumentUploadOut)
async def upload_policy_document(policy_id: int, file: UploadFile, db: Session = Depends(get_db),
                                 admin: CurrentUser = Depends(require_admin)):
    _policy_or_404(db, policy_id)
    limit = get_settings().max_upload_size_bytes
    if file.size is not None and file.size > limit:
        raise HTTPException(status_code=422, detail=f"File exceeds the {limit // (1024 * 1024)} MB limit.")
    raw_bytes = await file.read(limit + 1)
    try:
        result = ingest_policy_document(db, policy_id, file.filename or "upload", raw_bytes)
    except DocumentValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    audit.record(db, admin.actor, "document.uploaded", policy_id, version=result.version.version_number,
                 status=result.status.value, sections=result.sections_created, file_format=result.version.file_format)
    db.commit()
    return DocumentUploadOut(
        version_id=result.version.id, version_number=result.version.version_number, status=result.status.value,
        sections_created=result.sections_created, error=result.error,
        character_count=len(result.version.raw_text or ""),
    )


def _version_out(v: PolicyDocumentVersion, n_sections: int) -> dict:
    return {
        "id": v.id, "version_number": v.version_number, "original_filename": v.original_filename,
        "file_format": v.file_format, "status": v.status.value if hasattr(v.status, "value") else v.status,
        "processing_error": v.processing_error, "ingested_at": v.ingested_at,
        "character_count": len(v.raw_text or ""), "section_count": n_sections,
    }


@router.get("/policies/{policy_id}/documents", response_model=list[DocumentVersionOut])
def list_document_versions(policy_id: int, db: Session = Depends(get_db),
                           _user: CurrentUser = Depends(require_reviewer)):
    _policy_or_404(db, policy_id)
    versions = db.execute(
        select(PolicyDocumentVersion).where(PolicyDocumentVersion.policy_document_id == policy_id)
        .order_by(PolicyDocumentVersion.version_number.desc())
    ).scalars().all()
    counts = lifecycle.section_counts(db, [v.id for v in versions])
    return [_version_out(v, counts.get(v.id, 0)) for v in versions]


@router.get("/policies/{policy_id}/documents/{version_id}", response_model=DocumentVersionDetailOut)
def get_document_version(policy_id: int, version_id: int, db: Session = Depends(get_db),
                         _user: CurrentUser = Depends(require_reviewer)):
    v = db.get(PolicyDocumentVersion, version_id)
    if v is None or v.policy_document_id != policy_id:
        raise HTTPException(status_code=404, detail=f"Document version {version_id} not found under policy {policy_id}")
    sections = lifecycle.sections_of(db, v.id)
    return {**_version_out(v, len(sections)), "text": v.raw_text or "",
            "sections": [PolicySectionOut.model_validate(s) for s in sections]}


@router.get("/policies/{policy_id}/sections", response_model=PaginatedResponse[PolicySectionOut])
def list_sections(policy_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                  latest_only: bool = Query(default=False, description="only the newest processed document version"),
                  db: Session = Depends(get_db), _user: CurrentUser = Depends(require_reviewer)):
    _policy_or_404(db, policy_id)
    stmt = select(PolicySection).where(PolicySection.policy_document_id == policy_id)
    if latest_only:
        latest = lifecycle.latest_processed_version(db, policy_id)
        stmt = stmt.where(PolicySection.policy_document_version_id == (latest.id if latest else -1))
    stmt = stmt.order_by(PolicySection.policy_document_version_id, PolicySection.order_index)
    return paginate(db, stmt, page, page_size, PolicySection, PolicySectionOut)


@router.get("/policies/{policy_id}/sections/{section_id}", response_model=PolicySectionOut)
def get_section(policy_id: int, section_id: int, db: Session = Depends(get_db),
                _user: CurrentUser = Depends(require_reviewer)) -> PolicySection:
    section = db.get(PolicySection, section_id)
    if section is None or section.policy_document_id != policy_id:
        raise HTTPException(status_code=404, detail=f"Section {section_id} not found under policy {policy_id}")
    return section
