from __future__ import annotations

import csv
import io
import json
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.import_log import ImportRun
from backend.app.models.policy import PolicyDocument
from backend.app.schemas.bulk import AnnotationImportResponse, BulkImportResponse, ImportRunOut
from backend.app.schemas.common import PaginatedResponse
from backend.app.services.annotation_import import import_finalized_annotations
from backend.app.services import audit
from backend.app.services import dataset_import as ds
from backend.app.services.authz import CurrentUser, require_admin, require_reviewer
from backend.app.services.bulk_export import export_comments_csv
from backend.app.services.bulk_import import REQUIRED_COLUMNS, import_comments_csv
from backend.app.services.pagination import paginate

router = APIRouter(tags=["bulk"])


def _read_csv_rows(raw_bytes: bytes, required: tuple[str, ...] = ()) -> list[dict]:
    """Rows of an uploaded CSV. Raises 422 when the header lacks a `required` column: without this check a
    binary or non-CSV upload decoded as latin-1 produced a junk header, zero rows and a "successful"
    import of nothing."""
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    header = [h for h in (reader.fieldnames or []) if h is not None]  # exact: rows are read by these keys
    missing = [c for c in required if c not in header]
    if missing:
        shown = ", ".join(repr(h[:40]) for h in header[:8]) or "none"
        raise HTTPException(status_code=422, detail=f"CSV header is missing required column(s) {missing}; "
                                                    f"found columns: {shown}. Is this a UTF-8 or Latin-1 CSV file?")
    return list(reader)


@router.post("/policies/{policy_id}/comments/bulk-import", response_model=BulkImportResponse, status_code=201)
async def bulk_import_comments(
    policy_id: int,
    file: UploadFile,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_admin),
):
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Uploaded CSV file is empty.")
    rows = _read_csv_rows(raw, REQUIRED_COLUMNS)
    report = import_comments_csv(db, policy_id, rows, source_label=file.filename or "upload.csv",
                                 requested_by=user.actor)
    return BulkImportResponse(
        import_run_id=report.import_run_id,
        total_rows=report.total_rows,
        created_count=report.created_count,
        incremented_count=report.incremented_count,
        skipped_already_imported_count=report.skipped_already_imported_count,
        error_count=report.error_count,
        errors=[e.to_dict() for e in report.errors],
    )


@router.get("/policies/{policy_id}/comments/export", response_class=PlainTextResponse)
def export_comments(
    policy_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_admin)
) -> str:
    """Raw export (original, unredacted text): administrators only, and refused for a consultation whose
    text is export-restricted. Reviewers use the redacted analysis export in routers/reports.py."""
    policy = db.get(PolicyDocument, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    if policy.text_export_restricted:
        raise HTTPException(status_code=403, detail="Comment text of this consultation is export-restricted "
                                                    "(local-only data); download the analysis export instead.")
    audit.record(db, user.actor, "export.raw_comments", policy_id)
    db.commit()
    return export_comments_csv(db, policy_id)


@router.post(
    "/policies/{policy_id}/annotations/import", response_model=AnnotationImportResponse, status_code=201
)
async def import_annotations(
    policy_id: int,
    file: UploadFile,
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(require_admin),
):
    """Consumes a CSV in EXACTLY scripts/annotation/finalize.py's output
    schema. Never generates, fabricates, or infers a label -- every
    annotator_label/exclusion_code value in the uploaded file must already
    be a genuine human decision; this endpoint only moves it into the
    backend database."""
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Uploaded CSV file is empty.")
    rows = _read_csv_rows(raw)
    report = import_finalized_annotations(db, policy_id, rows, source_label=file.filename or "upload.csv")
    return AnnotationImportResponse(
        import_run_id=report.import_run_id,
        total_rows=report.total_rows,
        comments_created=report.comments_created,
        comments_reused=report.comments_reused,
        predictions_created=report.predictions_created,
        skipped_already_imported_count=report.skipped_already_imported_count,
        error_count=report.error_count,
        errors=[e.to_dict() for e in report.errors],
    )


@router.get("/policies/{policy_id}/import-runs", response_model=PaginatedResponse[ImportRunOut])
def list_import_runs(policy_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200), db: Session = Depends(get_db),
                     _user: CurrentUser = Depends(require_reviewer)):
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    stmt = (
        select(ImportRun)
        .where(ImportRun.policy_document_id == policy_id)
        .order_by(ImportRun.started_at.desc())
    )
    return paginate(db, stmt, page, page_size, ImportRun, ImportRunOut)


# ---- dataset upload with column mapping (services/dataset_import.py) --------------------

async def _read_upload(file: UploadFile) -> bytes:
    if file.size is not None and file.size > ds.MAX_CSV_BYTES:
        raise HTTPException(status_code=422, detail=f"The file is larger than {ds.MAX_CSV_BYTES // (1024 * 1024)} MB.")
    raw = await file.read(ds.MAX_CSV_BYTES + 1)
    if not (file.filename or "").lower().endswith((".csv", ".tsv", ".txt")):
        raise HTTPException(status_code=422, detail="Upload a .csv file (Excel: File > Save As > CSV UTF-8).")
    return raw


@router.post("/policies/{policy_id}/imports/preview")
async def preview_dataset(policy_id: int, file: UploadFile, db: Session = Depends(get_db),
                          _user: CurrentUser = Depends(require_admin)):
    """Header, row count, blank counts per column, five sample rows (cells truncated) and a suggested
    column mapping. Writes nothing."""
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    raw = await _read_upload(file)
    try:
        return ds.preview(raw)
    except ds.DatasetError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/policies/{policy_id}/imports", response_model=BulkImportResponse, status_code=201)
async def import_dataset(
    policy_id: int,
    file: UploadFile,
    text_column: str = Form(..., min_length=1, max_length=200),
    record_id_column: Optional[str] = Form(default=None, max_length=200),
    language_column: Optional[str] = Form(default=None, max_length=200),
    date_column: Optional[str] = Form(default=None, max_length=200),
    section_column: Optional[str] = Form(default=None, max_length=200),
    dataset_label: Optional[str] = Form(default=None, max_length=200),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_admin),
):
    if db.get(PolicyDocument, policy_id) is None:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
    raw = await _read_upload(file)
    mapping = ds.ColumnMapping(text_column=text_column, record_id_column=record_id_column or None,
                               language_column=language_column or None, date_column=date_column or None,
                               section_column=section_column or None, dataset_label=dataset_label)
    try:
        report, options = ds.run_import(db, policy_id, raw, file.filename or "upload.csv", mapping, user.actor)
    except ds.DatasetError as e:
        raise HTTPException(status_code=422, detail=str(e))
    audit.record(db, user.actor, "dataset.imported", policy_id, import_run_id=report.import_run_id,
                 rows=report.total_rows, created=report.created_count, merged=report.incremented_count,
                 skipped=report.skipped_already_imported_count, rejected=report.error_count,
                 dataset_label=options["dataset_label"])
    db.commit()
    return BulkImportResponse(
        import_run_id=report.import_run_id,
        total_rows=report.total_rows,
        created_count=report.created_count,
        incremented_count=report.incremented_count,
        skipped_already_imported_count=report.skipped_already_imported_count,
        error_count=report.error_count,
        errors=[e.to_dict() for e in report.errors],
    )
