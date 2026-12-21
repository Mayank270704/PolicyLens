"""Citizen portal API: no sign-in. Lists published and closed consultations (never drafts), serves their
current policy document, and accepts feedback while a consultation is open. Never returns any comment:
citizens see only their own receipt."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.policy import PolicyDocument
from backend.app.services import consultations as lifecycle
from backend.app.services import feedback as svc

router = APIRouter(prefix="/public", tags=["public"])

PRIVACY_NOTICE = (
    "Your feedback is stored by the consultation team and analysed with automated tools (sentiment, stance and "
    "topic grouping) to help staff read all responses. Staff reviewers can read the text you submit; other members "
    "of the public cannot. Do not include personal information in the feedback text: an automatic check masks email "
    "addresses and phone numbers for reviewers, but it cannot find every personal detail. Contact details are "
    "optional, kept separately from your feedback, used only to contact you about this consultation, and stored only "
    "if you agree."
)


class PublicSectionOut(BaseModel):
    id: int
    label: str
    text: str


class PublicDocumentOut(BaseModel):
    version_number: int
    filename: str
    uploaded_at: datetime
    text: str
    sections: list[PublicSectionOut]


class PublicConsultationSummary(BaseModel):
    id: int
    title: str
    description: Optional[str]
    jurisdiction: Optional[str]
    source_url: Optional[str]
    status: Literal["published", "closed"]
    opens_at: Optional[datetime]
    closes_at: Optional[datetime]
    accepting_feedback: bool
    feedback_status: str
    has_document: bool


class PublicConsultationOut(PublicConsultationSummary):
    document: Optional[PublicDocumentOut]
    privacy_notice: str = PRIVACY_NOTICE


class FeedbackIn(BaseModel):
    text: str = Field(min_length=1, max_length=svc.MAX_CHARS + 500)
    submission_token: str = Field(min_length=16, max_length=64)
    section_id: Optional[int] = None
    language: Optional[str] = Field(default=None, max_length=20)
    contact_name: Optional[str] = Field(default=None, max_length=200)
    contact_email: Optional[str] = Field(default=None, max_length=320)
    consent_to_contact: bool = False


class FeedbackReceiptOut(BaseModel):
    reference: str
    received_at: str
    duplicate_request: bool
    message: str


def _public_policy(db: Session, policy_id: int) -> PolicyDocument:
    policy = db.get(PolicyDocument, policy_id)
    if policy is None or policy.status not in lifecycle.PUBLIC_STATUSES:
        raise HTTPException(status_code=404, detail="Consultation not found")
    return policy


def _summary(db: Session, p: PolicyDocument) -> dict:
    w = lifecycle.feedback_window(p)
    return {
        "id": p.id, "title": p.title, "description": p.description, "jurisdiction": p.jurisdiction,
        "source_url": p.source_url, "status": p.status, "opens_at": p.opens_at, "closes_at": p.closes_at,
        "accepting_feedback": w.accepting, "feedback_status": w.reason,
        "has_document": lifecycle.latest_processed_version(db, p.id) is not None,
    }


@router.get("/consultations", response_model=list[PublicConsultationSummary])
def list_public_consultations(db: Session = Depends(get_db)):
    policies = db.execute(
        select(PolicyDocument).where(PolicyDocument.status.in_(lifecycle.PUBLIC_STATUSES))
        .order_by(PolicyDocument.status.desc(), PolicyDocument.closes_at, PolicyDocument.id.desc())
    ).scalars().all()
    return [_summary(db, p) for p in policies]


@router.get("/consultations/{policy_id}", response_model=PublicConsultationOut)
def get_public_consultation(policy_id: int, db: Session = Depends(get_db)):
    policy = _public_policy(db, policy_id)
    version = lifecycle.latest_processed_version(db, policy.id)
    document = None
    if version is not None:
        document = PublicDocumentOut(
            version_number=version.version_number, filename=version.original_filename, uploaded_at=version.ingested_at,
            text=version.raw_text,
            sections=[PublicSectionOut(id=s.id, label=s.section_label, text=s.section_text)
                      for s in lifecycle.sections_of(db, version.id)],
        )
    return {**_summary(db, policy), "document": document}


@router.post("/consultations/{policy_id}/feedback", response_model=FeedbackReceiptOut, status_code=201)
def submit_feedback(policy_id: int, payload: FeedbackIn, request: Request, db: Session = Depends(get_db)):
    policy = _public_policy(db, policy_id)
    client = request.client.host if request.client else "unknown"
    if not svc.rate_limiter.allow(client):
        raise HTTPException(status_code=429, detail="Too many submissions from this device in a short time. "
                                                    "Please wait a minute and try again.")
    try:
        receipt = svc.submit(
            db, policy, text=payload.text, token=payload.submission_token, section_id=payload.section_id,
            language=payload.language, contact_name=payload.contact_name, contact_email=payload.contact_email,
            consent_to_contact=payload.consent_to_contact,
        )
    except svc.FeedbackRejected as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    message = ("We already received this submission; it was not counted twice." if receipt.duplicate_request
               else "Thank you. Your feedback has been received.")
    return FeedbackReceiptOut(reference=receipt.reference, received_at=receipt.received_at,
                              duplicate_request=receipt.duplicate_request, message=message)
