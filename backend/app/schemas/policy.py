from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PolicyDocumentCreate(BaseModel):
    # Unknown fields (a misspelt field, or `status`, which only publish/close change) are rejected with
    # 422 instead of being silently ignored.
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=500)
    description: Optional[str] = Field(default=None, max_length=10000)
    jurisdiction: Optional[str] = Field(default=None, max_length=200)
    source_url: Optional[str] = Field(default=None, max_length=2000)
    opens_at: Optional[datetime] = None
    closes_at: Optional[datetime] = None
    text_export_restricted: bool = False

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("title must not be blank")
        return v.strip()


class PolicyDocumentUpdate(BaseModel):
    """Every field optional; only the fields sent are changed. Send null for opens_at/closes_at (or the
    free-text fields) to clear them; `title` and `text_export_restricted` cannot be null."""

    model_config = ConfigDict(extra="forbid")
    title: Optional[str] = Field(default=None, min_length=1, max_length=500)
    description: Optional[str] = Field(default=None, max_length=10000)
    jurisdiction: Optional[str] = Field(default=None, max_length=200)
    source_url: Optional[str] = Field(default=None, max_length=2000)
    opens_at: Optional[datetime] = None
    closes_at: Optional[datetime] = None
    text_export_restricted: Optional[bool] = None

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("title must not be blank")
        return v.strip() if v else v

    @model_validator(mode="after")
    def no_null_for_required(self) -> "PolicyDocumentUpdate":
        for name in ("title", "text_export_restricted"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class PolicyDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: Optional[str]
    jurisdiction: Optional[str]
    source_url: Optional[str]
    created_at: datetime
    status: str = "draft"
    opens_at: Optional[datetime] = None
    closes_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    text_export_restricted: bool = False


class ConsultationOut(PolicyDocumentOut):
    """A consultation as staff see it: metadata plus counts and the feedback-window state."""

    accepting_feedback: bool
    feedback_status: str
    comment_count: int
    submission_count: int
    document_count: int
    latest_document_status: Optional[str]


class LifecycleOut(BaseModel):
    consultation: ConsultationOut
    warnings: list[str] = []


class PolicySectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    policy_document_id: int
    section_label: str
    section_text: str
    order_index: int


class DocumentVersionOut(BaseModel):
    id: int
    version_number: int
    original_filename: str
    file_format: str
    status: str
    processing_error: Optional[str]
    ingested_at: datetime
    character_count: int
    section_count: int


class DocumentVersionDetailOut(DocumentVersionOut):
    text: str
    sections: list[PolicySectionOut]


class DocumentUploadOut(BaseModel):
    version_id: int
    version_number: int
    status: str
    sections_created: int
    error: Optional[str]
    character_count: int = 0
