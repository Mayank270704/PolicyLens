"""Importing an administrator's own comment dataset (CSV) with a column mapping.

The uploaded file may use any column names: the administrator picks which column holds the comment
text and, optionally, the record id, language, date and policy section. Rows are mapped into the
bulk-import schema of services/bulk_import.py, which does the actual, idempotent import (source-id
de-duplication, identical-text merging, per-row savepoints, ImportRun audit row).

- Encoding: UTF-8 (with or without BOM), else Windows-1252, else Latin-1; the one used is reported.
- Delimiter: comma, semicolon, tab or pipe, sniffed from the first lines.
- Header: must be present, non-empty and without duplicate names.
- Record ids: taken from the mapped column; when none is mapped, a stable id is derived from the text
  ("txt-" + SHA-256 of the normalised text + occurrence number within the file), so re-importing the
  same file, even with rows in a different order, skips every row as already imported.
- Rows are rejected (never silently dropped) for blank text, text over MAX_TEXT_CHARS, a blank or
  repeated record id, an over-long date, or a section that is not in the consultation's current document.
- Error reports quote at most a short snippet of a rejected row, never whole comments.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from backend.app.services import consultations as lifecycle
from backend.app.services.bulk_import import TEXT_SNIPPET_LEN, BulkImportReport, RowError, import_comments_csv
from backend.app.services.validation import normalize_text

MAX_CSV_BYTES = 25 * 1024 * 1024
MAX_ROWS = 100_000
MAX_TEXT_CHARS = 20_000
PREVIEW_ROWS = 5
PREVIEW_CELL_CHARS = 160
_DELIMITERS = ",;\t|"
# Header names suggested for each mapping field, compared after lowercasing and removing non-letters.
_SUGGEST = {
    "text_column": ("comment", "comments", "commenttext", "text", "feedback", "response", "body", "message",
                    "originaltext", "submission", "remarks", "suggestion", "suggestions"),
    "record_id_column": ("id", "commentid", "recordid", "responseid", "submissionid", "sourcerecordid", "uid", "serial",
                         "refno", "ref", "reference", "referenceno", "referencenumber", "srno", "sno"),
    "language_column": ("language", "lang", "languagecode"),
    "date_column": ("date", "submittedat", "submissiondate", "createdat", "timestamp", "datetime", "submitted",
                    "receivedon", "received", "receiveddate"),
    "section_column": ("section", "clause", "sectionlabel", "policysection", "chapter", "article"),
}
# Second pass, for headers no exact name matched: a header containing one of these words (e.g. "Feedback Text",
# "Date of receipt"). A column is never suggested for two fields; exact matches always win.
_SUGGEST_CONTAINS = {
    "text_column": ("comment", "feedback", "text", "response", "remark", "suggestion", "opinion"),
    "record_id_column": (),  # only headers ending in "id" (see suggest_mapping)
    "language_column": ("lang",),
    "date_column": ("date", "time", "received", "submitted"),
    "section_column": ("section", "clause", "chapter", "article"),
}


class DatasetError(ValueError):
    """The file as a whole cannot be used; the message says what to fix."""


@dataclass
class ParsedCsv:
    encoding: str
    delimiter: str
    columns: list[str]
    rows: list[dict]  # each row also carries "_row_number": its line in the file (header = line 1)


@dataclass
class ColumnMapping:
    text_column: str
    record_id_column: Optional[str] = None
    language_column: Optional[str] = None
    date_column: Optional[str] = None
    section_column: Optional[str] = None
    dataset_label: Optional[str] = None

    def used_columns(self) -> list[str]:
        return [c for c in (self.text_column, self.record_id_column, self.language_column, self.date_column,
                            self.section_column) if c]


def _key(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())


def decode(raw: bytes) -> tuple[str, str]:
    """(text, encoding label shown to the user)."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        if enc == "utf-8-sig":
            return text, "utf-8 (with BOM)" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        return text, enc
    raise DatasetError("The file could not be decoded as text.")  # latin-1 decodes anything; kept for clarity


def parse_csv(raw: bytes) -> ParsedCsv:
    if not raw or not raw.strip():
        raise DatasetError("The uploaded file is empty.")
    if len(raw) > MAX_CSV_BYTES:
        raise DatasetError(f"The file is larger than {MAX_CSV_BYTES // (1024 * 1024)} MB; split it into smaller files.")
    if b"\x00" in raw[:4096]:
        raise DatasetError("This does not look like a CSV file (it contains binary data). Save the data as CSV "
                           "(for Excel: File > Save As > CSV UTF-8) and upload that file.")
    text, encoding = decode(raw)
    sample = text[:20_000]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=_DELIMITERS).delimiter
    except csv.Error:
        first = sample.splitlines()[0] if sample.splitlines() else ""
        delimiter = max(_DELIMITERS, key=first.count) if any(d in first for d in _DELIMITERS) else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        raise DatasetError("The file has no header row.")
    columns = [h.strip() for h in header]
    if not any(columns):
        raise DatasetError("The first row (the header) is empty; the first row must name the columns.")
    if any(not c for c in columns):
        blanks = [str(i + 1) for i, c in enumerate(columns) if not c]
        raise DatasetError(f"Column(s) {', '.join(blanks)} have no name in the header row; name every column.")
    dupes = sorted({c for c in columns if columns.count(c) > 1})
    if dupes:
        raise DatasetError(f"The header repeats column name(s) {dupes}; every column needs a distinct name.")
    rows = []
    try:
        for line_no, values in enumerate(reader, start=2):
            if not any(v.strip() for v in values):
                continue  # blank line
            if len(rows) >= MAX_ROWS:
                raise DatasetError(f"The file has more than {MAX_ROWS:,} rows; split it into smaller files.")
            row = {col: (values[i] if i < len(values) else "") for i, col in enumerate(columns)}
            if len(values) > len(columns):
                row["_extra_values"] = len(values) - len(columns)
            row["_row_number"] = line_no
            rows.append(row)
    except csv.Error as e:
        raise DatasetError(f"The CSV is malformed near line {reader.line_num}: {e}. Check for unbalanced quotes.")
    return ParsedCsv(encoding=encoding, delimiter=delimiter, columns=columns, rows=rows)


def suggest_mapping(columns: list[str]) -> dict[str, Optional[str]]:
    """A starting point for the column mapping; the user confirms or changes every field."""
    keys = {_key(c): c for c in columns}
    out: dict[str, Optional[str]] = {}
    used: set[str] = set()
    for field_name, candidates in _SUGGEST.items():
        col = next((keys[k] for k in candidates if k in keys and keys[k] not in used), None)
        out[field_name] = col
        if col:
            used.add(col)
    for field_name, words in _SUGGEST_CONTAINS.items():
        if out[field_name]:
            continue
        for k, col in keys.items():
            if col in used or not k:
                continue
            if any(w in k for w in words) or (field_name == "record_id_column" and k.endswith("id")):
                out[field_name] = col
                used.add(col)
                break
    return out


def preview(raw: bytes) -> dict:
    parsed = parse_csv(raw)
    blanks = {c: sum(1 for r in parsed.rows if not str(r.get(c, "")).strip()) for c in parsed.columns}
    sample = [{c: str(r.get(c, ""))[:PREVIEW_CELL_CHARS] for c in parsed.columns} for r in parsed.rows[:PREVIEW_ROWS]]
    return {
        "encoding": parsed.encoding,
        "delimiter": {"\t": "tab"}.get(parsed.delimiter, parsed.delimiter),
        "columns": parsed.columns,
        "row_count": len(parsed.rows),
        "blank_counts": blanks,
        "sample_rows": sample,
        "suggested_mapping": suggest_mapping(parsed.columns),
    }


def _snippet(text: str) -> str:
    return " ".join(text.split())[:TEXT_SNIPPET_LEN]


def _section_lookup(db: Session, policy_id: int) -> dict[str, int]:
    """Section label (case-insensitive) or position number -> section id, for the current document."""
    version = lifecycle.latest_processed_version(db, policy_id)
    if version is None:
        return {}
    out: dict[str, int] = {}
    for i, s in enumerate(lifecycle.sections_of(db, version.id), start=1):
        out[s.section_label.strip().lower()] = s.id
        out.setdefault(str(i), s.id)
        m = re.match(r"^(?:section|article|clause|part)?\s*(\d+(?:\.\d+)*)", s.section_label.strip(), re.I)
        if m:
            out.setdefault(m.group(1).lower(), s.id)
    return out


def default_dataset_label(filename: str) -> str:
    stem = Path(filename or "upload.csv").stem
    return re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_")[:100] or "uploaded_dataset"


@dataclass
class MappedRows:
    rows: list[dict] = field(default_factory=list)
    rejected: list[RowError] = field(default_factory=list)


def map_rows(db: Session, policy_id: int, parsed: ParsedCsv, mapping: ColumnMapping, dataset_label: str) -> MappedRows:
    missing = [c for c in mapping.used_columns() if c not in parsed.columns]
    if missing:
        raise DatasetError(f"Mapped column(s) {missing} are not in the file. Columns found: {parsed.columns}.")
    sections = _section_lookup(db, policy_id) if mapping.section_column else {}
    if mapping.section_column and not sections:
        raise DatasetError("A section column is mapped, but this consultation has no processed policy document "
                           "with sections. Upload the document first, or leave the section column unmapped.")
    out = MappedRows()
    seen_ids: dict[str, int] = {}
    occurrences: dict[str, int] = {}
    for row in parsed.rows:
        n = row["_row_number"]
        text = str(row.get(mapping.text_column, ""))
        if not text.strip():
            out.rejected.append(RowError(n, f"The comment text column '{mapping.text_column}' is blank."))
            continue
        if len(text) > MAX_TEXT_CHARS:
            out.rejected.append(RowError(n, f"The comment is longer than {MAX_TEXT_CHARS:,} characters.", _snippet(text)))
            continue
        if mapping.record_id_column:
            record_id = str(row.get(mapping.record_id_column, "")).strip()
            if not record_id:
                out.rejected.append(RowError(n, f"The record ID column '{mapping.record_id_column}' is blank.",
                                             _snippet(text)))
                continue
            if len(record_id) > 200:
                out.rejected.append(RowError(n, "The record ID is longer than 200 characters.", _snippet(text)))
                continue
            if record_id in seen_ids:
                out.rejected.append(RowError(n, f"Record ID '{record_id[:40]}' already appears on line "
                                                f"{seen_ids[record_id]} of this file.", _snippet(text)))
                continue
            seen_ids[record_id] = n
        else:
            digest = hashlib.sha256(normalize_text(text).lower().encode("utf-8")).hexdigest()[:20]
            occurrences[digest] = occurrences.get(digest, 0) + 1
            record_id = f"txt-{digest}-{occurrences[digest]}"
        mapped = {"original_text": text, "source_dataset": dataset_label, "source_record_id": record_id,
                  "collection_channel": "dataset_import", "_row_number": n}
        if mapping.language_column:
            lang = str(row.get(mapping.language_column, "")).strip()
            if len(lang) > 20:
                out.rejected.append(RowError(n, "The language value is longer than 20 characters.", _snippet(text)))
                continue
            mapped["language"] = lang or "unknown"
        if mapping.date_column:
            date = str(row.get(mapping.date_column, "")).strip()
            if len(date) > 50:
                out.rejected.append(RowError(n, "The date value is longer than 50 characters.", _snippet(text)))
                continue
            mapped["submitted_at"] = date
        if mapping.section_column:
            raw_section = str(row.get(mapping.section_column, "")).strip()
            if raw_section:
                sid = sections.get(raw_section.lower())
                if sid is None:
                    m = re.match(r"^(?:section|article|clause|part)?\s*(\d+(?:\.\d+)*)", raw_section, re.I)
                    sid = sections.get(m.group(1).lower()) if m else None
                if sid is None:
                    out.rejected.append(RowError(n, f"Section '{raw_section[:60]}' is not in the current policy "
                                                    "document. Use a section heading or number from the Documents page.",
                                                 _snippet(text)))
                    continue
                mapped["policy_section_id"] = sid
        out.rows.append(mapped)
    return out


def run_import(db: Session, policy_id: int, raw: bytes, filename: str, mapping: ColumnMapping,
               requested_by: str) -> tuple[BulkImportReport, dict]:
    parsed = parse_csv(raw)
    if not mapping.text_column:
        raise DatasetError("Choose the column that contains the comment text.")
    label = (mapping.dataset_label or "").strip() or default_dataset_label(filename)
    if len(label) > 200:
        raise DatasetError("The dataset name is longer than 200 characters.")
    mapped = map_rows(db, policy_id, parsed, mapping, label)
    options = {"filename": (filename or "")[:200], "encoding": parsed.encoding, "delimiter": parsed.delimiter,
               "dataset_label": label, "mapping": {k: v for k, v in mapping.__dict__.items() if k != "dataset_label"},
               "rows_in_file": len(parsed.rows)}
    report = import_comments_csv(db, policy_id, mapped.rows, source_label=(filename or "upload.csv")[:500],
                                 import_type="comment_csv_mapped", options=options, requested_by=requested_by,
                                 prior_errors=sorted(mapped.rejected, key=lambda e: e.row_number))
    return report, options
