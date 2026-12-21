# Backend Developer Guide

## Layout

```
backend/app/
  config.py           # Settings from environment variables, no hardcoded secrets
  database.py         # SQLAlchemy engine/session, init_db()
  main.py             # FastAPI app, lifespan, exception handlers, router registration
  models/             # SQLAlchemy ORM models -- see docs/backend/DATABASE_SCHEMA.md
  schemas/             # Pydantic request/response schemas
  services/
    auth.py / authz.py  # scrypt passwords, hashed session tokens, roles and the require_* dependencies
    audit.py            # audit_events writer (short scalar details only)
    consultations.py    # lifecycle (draft/published/closed), feedback window, current document
    feedback.py         # citizen portal submissions (validation, consent, idempotency, rate limit)
    dataset_import.py   # universal CSV import: parse, suggest mapping, map rows, run_import
    bulk_import.py      # the import engine (dedup, aliases, ImportRun) used by both CSV imports
    analysis_jobs.py    # background worker, job states/stages, freshness, restart recovery
    review.py           # canonical aggregation for dashboard, explorer and reports
    reporting.py        # report building, PDF/HTML/JSON/CSV rendering, csv_safe
    section_analysis.py # explicit vs inferred (BM25) section links
    pagination.py      # Shared LIMIT/OFFSET pagination helper
    privacy.py          # PII-flagging heuristic (not a certified anonymizer)
    validation.py        # Text normalization, exclusion-code heuristic, traceability integrity check
  ml_interfaces/        # Abstract ML contracts -- see docs/backend/ML_INTEGRATION_GUIDE.md
  documents/             # Policy-document ingestion: extraction.py, sections.py, ingestion.py
  routers/                # FastAPI endpoint definitions, one file per resource group
```

## Running tests

```
python -m pytest tests/
```

The `client` fixture runs the API in dev access mode (no sign-in; `POLICYLENS_AUTH_MODE=dev`); the `app_client`
fixture runs it as the application does (authentication enforced, a setup token, a real job runner on the test
database) and is used by `tests/unit/test_app_*.py`.

Backend tests (`tests/unit/test_backend_models.py`,
`test_ml_interfaces.py`, `test_document_ingestion.py`,
`test_privacy_and_validation.py`, `tests/integration/test_backend_api.py`)
use the `db_session`/`client` fixtures in `tests/conftest.py`: an
**in-memory SQLite database per test**, with the app's `get_db`
dependency overridden. These tests never touch the real default database
file (`backend/policylens_dev.db`) and never trigger the app's
`lifespan`/`init_db` against it. Every fixture in every backend test is
synthetic, constructed in the test itself — none of this reads from or
writes to `data/annotations/`.

## Security and privacy

- **File upload validation**: extension allowlist + size cap, checked
  *before* any file content is read into an extractor
  (`documents/ingestion.py::validate_upload`).
- **Request validation**: Pydantic schemas reject blank/oversized/
  malformed input before it reaches any handler logic.
- **Secure configuration handling**: no secret or credential is
  hardcoded anywhere in `backend/`; everything configurable comes from
  environment variables with safe defaults (`config.py`).
- **Authentication and access control**: staff accounts with scrypt password hashes and hashed, expiring bearer
  tokens; every endpoint declares its minimum role (`require_reviewer` / `require_admin`, or public). A new
  endpoint must do the same and be added to the permission matrix in `tests/unit/test_app_auth_and_access.py`.
  See `PRIVACY_AND_ACCESS_CONTROL.md`.
- **PII detection integration point**: `services/privacy.py::scan_for_pii`.
  **This is a regex heuristic, not a certified anonymization system** —
  its own `PiiScanResult.DISCLAIMER` states explicitly that a clean scan
  does not mean the text is anonymous. Comment validation
  (`POST /comments/{id}/validate`) surfaces this flag for human review;
  nothing in this backend treats it as a guarantee.
- **Logging**: comment text is never logged by default
  (`LOG_COMMENT_TEXT=false` in `.env.example`) — an operator must
  explicitly opt in, and even then it's intended for local debugging
  only, never a default-on behavior.

## Known limitations

- **Authentication is for one machine.** No TLS, MFA or single sign-on; the throttle and rate limiter are kept
  in memory. `POLICYLENS_AUTH_MODE=dev` (demo, tests) turns enforcement off and must never be used with real data.
- **PII detection is a narrow heuristic** (email/phone/SSN-shaped
  patterns only) — see `services/privacy.py`'s own docstring. It will
  miss names, locations, and other re-identifying but unstructured
  content.
- **Section identification is a heuristic**, not a robust document
  parser (`documents/sections.py`) — real policy documents vary too much
  in structure for a general solution; it falls back to a single
  whole-document section when it finds nothing more specific.
- **Migrations run at startup.** `init_db()` migrates the database to
  the Alembic head (with a backup copy of a SQLite file before any
  upgrade); see `MIGRATIONS_GUIDE.md`. A model change therefore needs a
  migration: `tests/unit/test_database_migration.py` fails if the
  migration chain and the models disagree.
- **Models run through `ml/pipeline/analyze_policy.py`** (pretrained sentiment, provisional stance, embeddings,
  clustering, extractive summaries), started by the analysis job worker or from the command line. It uses the
  `ml_interfaces/` contracts it needs (embedding provider, concern grouper, representative selector); an abstract
  base class used directly still raises `MLComponentNotImplemented` (see `ML_INTEGRATION_GUIDE.md`).

## Relationship to other parts of this project

- **`scripts/annotation/`** — the single-annotator CSV-based research
  tool. Separate storage, separate purpose. Shares only
  `ml.stance_classification.dataset_prep.normalize_text` with this
  backend (one normalization implementation, reused rather than
  duplicated).
- **`ml/stance_classification/`** — dataset preparation for training a
  real classifier. This backend's `ml_interfaces.StanceClassifier` is
  the contract a model trained via that pipeline would eventually
  implement.
- **`docs/architecture/`** — the design this backend implements a subset
  of. `SYSTEM_ARCHITECTURE.md` and `DATA_MODEL.md` describe components
  (clustering, summarization, backend, database, frontend) at a design
  level; this backend phase made the database and API real, and the ML
  components explicit-but-not-yet-implemented contracts.
