# Backend API Documentation

**Live, interactive, auto-generated reference:** run the server
(`uvicorn backend.app.main:app --reload`) and visit `/docs` (Swagger UI)
or `/redoc`. This document is a static, readable overview for when the
server isn't running.

## Conventions

- **Pagination:** any list endpoint accepts `?page=1&page_size=25`
  (`page` ≥ 1, `page_size` 1–200; anything else is a 422) and returns
  `{"items": [...], "total": N, "page": N, "page_size": N, "total_pages": N}`.
- **Errors:** every error response has the shape
  `{"error": {"code": "<http status>", "message": "..."}}`; validation
  errors (422) additionally include a `"details"` array with per-field
  messages.
- **No endpoint here fabricates a stance prediction, concern group, or
  summary.** Endpoints that retrieve these return exactly what's in the
  database — if nothing has been predicted/clustered/summarized yet, the
  response correctly reflects that (empty list, or `completeness_flags`
  on the report endpoint), per the project's standing restriction against
  fabricating model output.

- **Authentication:** staff endpoints need `Authorization: Bearer <token>` from `POST /auth/login`. The *Access*
  column below gives the minimum role: **public** (no token), **reviewer**, **admin**. No token on a staff endpoint →
  401 with `WWW-Authenticate: Bearer`; a role too low → 403; an invalid or expired token → 401. With
  `POLICYLENS_AUTH_MODE=dev` (demo and tests only) a request without a token is treated as an admin.

## Endpoints

### Authentication and accounts

| Method & path | Access | Purpose |
|---|---|---|
| `GET /auth/status` | public | Whether first-administrator setup is required and enabled. |
| `POST /auth/setup` | public | Create the first administrator with the one-time setup code (409 once any account exists, 403 for a wrong code). |
| `POST /auth/login` | public | Username + password → `{token, expires_at, user}`; 401 with a generic message on failure; throttled. |
| `POST /auth/logout` | any token | Revoke this session (204). |
| `GET /auth/me` | reviewer | The signed-in user. |
| `POST /auth/change-password` | reviewer | Change own password (204); revokes every session. |
| `GET /users`, `POST /users` | admin | List / create staff accounts. |
| `PATCH /users/{id}` | admin | Change role, display name or active flag (the last active admin is protected: 409). `role`/`is_active` cannot be null and unknown fields are rejected (422); a null `display_name` clears it. |
| `POST /users/{id}/reset-password` | admin | Set a new password and revoke the account's sessions. |

### Public portal

| Method & path | Access | Purpose |
|---|---|---|
| `GET /public/consultations` | public | Published and closed consultations, with `accepting_feedback` and the reason. |
| `GET /public/consultations/{id}` | public | One consultation (404 for drafts) with its current document and sections, and the privacy notice. |
| `POST /public/consultations/{id}/feedback` | public | Submit feedback: `text`, `submission_token` (16–64 chars, makes retries idempotent), optional `section_id`, `language`, `contact_name`, `contact_email`, `consent_to_contact`. 201 → receipt `{reference, received_at, message, duplicate_request}`; 409 when not accepting feedback; 422 on invalid input; 429 over 20/min per address; 503 only if the database stays locked through every retry. Concurrent submissions are safe: identical texts sent at the same moment are all counted, and the same token sent at the same moment is stored once. |

### Consultations (policy documents)

| Method & path | Access | Purpose |
|---|---|---|
| `POST /policies` | admin | Create a consultation (always `draft`): title, description, jurisdiction, source_url, opens_at, closes_at, text_export_restricted. |
| `GET /policies` | reviewer | List (paginated); `q` searches title/description/jurisdiction, `status` filters. |
| `GET /policies/{id}` | reviewer | One consultation. |
| `GET /consultations/{id}` | reviewer | One consultation with counts, feedback window state and latest document status. |
| `PATCH /policies/{id}` | admin | Edit details; dates cannot change once closed (409). Unknown fields (including `status`, which only publish/close change) and null `title`/`text_export_restricted` are rejected (422); a published consultation's closing date cannot be moved into the past (422: use close). |
| `POST /policies/{id}/publish`, `/close` | admin | Lifecycle transitions (409 when not allowed); publish returns warnings (e.g. no document). |
| `POST /policies/{id}/documents` | admin | Upload a file (`.txt`/`.html`/`.htm`/`.pdf`, ≤20 MB) — a new `PolicyDocumentVersion`; never overwrites. A file that cannot be extracted is stored as a `failed` version with the reason. |
| `GET /policies/{id}/documents` | reviewer | Version history with status, size and section count. |
| `GET /policies/{id}/documents/{version_id}` | reviewer | One version's extracted text and sections. |
| `GET /policies/{id}/sections` | reviewer | Sections (paginated; `latest_only=true` for the current document). |
| `GET /policies/{id}/sections/{section_id}` | reviewer | One section. |

### Analysis jobs

| Method & path | Access | Purpose |
|---|---|---|
| `POST /policies/{id}/analysis-jobs` | admin | Queue a run (`{"force_recluster": false}`); 202 with the job; 409 if one is already queued or running for this consultation. |
| `GET /policies/{id}/analysis-jobs` | reviewer | Job history, newest first. |
| `GET /analysis-jobs/{job_id}` | reviewer | One job: status, per-stage status/progress/message, result, error. |
| `GET /policies/{id}/analysis/status` | reviewer | Freshness, the active job and the last finished one. Freshness compares stored results with the configured models: `sentiment_missing`/`_outdated`, `stance_missing`/`_outdated` (human labels count as covered), `clustering_applicable`/`clustering_missing` (6+ comments and no grouping), `unclustered_comments`, `document_changed_since_clustering`, `stale`, `stale_reasons` (sentences), `last_job_status`. |
| `GET /system/info` | reviewer | Access mode, database name, model availability in the local cache, download setting. |

### Comments (raw records)

| Method & path | Purpose |
|---|---|
| `POST /policies/{policy_id}/comments` | Submit a comment. Exact-duplicate text (same policy) increments `multiplicity` on the existing comment rather than creating a new one, and records the submission (with its `policy_section_id`) as a source alias; sending the same (`source_dataset`, `source_record_id`) again changes nothing. |
| `GET /policies/{policy_id}/comments` | List comments for a policy (paginated). |
| `GET /comments/{comment_id}` | Retrieve one comment. |
| `POST /comments/{comment_id}/validate` | Run the PII-flag heuristic + exclusion-code suggestion heuristic; updates and returns `validation_status`. **Flags for human review — never a certified anonymity or exclusion decision.** |

### Stance

| Method & path | Purpose |
|---|---|
| `GET /comments/{comment_id}/stance` | List all stance-prediction records for a comment (human and/or model, across passes/versions). Empty list if none exist yet — not an error. |

### Concern groups and summaries

| Method & path | Purpose |
|---|---|
| `GET /policies/{policy_id}/concern-groups` | List concern groups for a policy (paginated). |
| `GET /concern-groups/{group_id}` | Retrieve one group, including its representative comments. |
| `GET /concern-groups/{group_id}/summary` | List summaries for a group (most recent first). |

### Reports

| Method & path | Purpose |
|---|---|
| `GET /policies/{policy_id}/report` | Aggregate stance distribution (human labels take precedence over model predictions), exclusion distribution, concern-group counts from the latest clustering run, and `completeness_flags` stating which upstream pipelines have produced anything yet. |
| `GET /policies/{policy_id}/reports/{kind}.{fmt}` | Downloads (attachment): `summary.pdf`, `summary.html`, `summary.json`, `sentiment-stance.csv` / `.json`, `concerns.csv` / `.json`, `comments.csv`. Same aggregation as the dashboard; PII-masked text only, none for export-restricted consultations; CSV formula cells neutralised; audited. |

All comment, stance, concern-group, report, retrieval, analytics and review endpoints require at least **reviewer**;
the raw comment endpoints (`/comments/*`, `/policies/{id}/comments*`), raw export and every import require **admin**.

### Bulk data (see `docs/backend/DATA_INGESTION_GUIDE.md` / `ANNOTATION_IMPORT_SPEC.md`)

| Method & path | Purpose | Access |
|---|---|---|
| `POST /policies/{policy_id}/imports/preview` | Any CSV (multipart `file`): encoding, separator, columns, row count, sample rows, blank cells, suggested mapping. Writes nothing. | admin |
| `POST /policies/{policy_id}/imports` | Import any CSV with a column mapping (form fields `text_column` required; `record_id_column`, `language_column`, `date_column`, `section_column`, `dataset_label` optional). Returns the import run with per-row errors (file line numbers). Idempotent per dataset + record ID. | admin |
| `POST /policies/{policy_id}/comments/bulk-import` | Import comments from a CSV with the fixed columns `original_text`, `source_dataset`, `source_record_id`. | admin |
| `GET /policies/{policy_id}/comments/export` | Export all comments (+ latest stance, if any) as CSV, with original text. 403 for export-restricted consultations; audited. | admin |
| `POST /policies/{policy_id}/annotations/import` | Import a `finalize.py`-shaped finalized-annotation CSV. | admin |
| `GET /policies/{policy_id}/import-runs` | The history of every import attempt (paginated), with mapping options and the requesting user. | reviewer |

### Retrieval (see `docs/backend/RETRIEVAL_ARCHITECTURE.md`)

| Method & path | Purpose |
|---|---|
| `GET /policies/{policy_id}/retrieve?query=...&top_k=5` | BM25 lexical retrieval over the policy's sections. Response always includes an `accuracy_disclaimer` — no retrieval accuracy is claimed. |

### Analytics (see `docs/backend/ANALYTICS_API.md`)

| Method & path | Purpose |
|---|---|
| `GET /policies/{policy_id}/analytics` | Descriptive analytics: sources, languages, timeline, data quality, and stance/concern-group figures each paired with an `*_available` flag distinguishing "not run yet" from "genuinely zero." |
| `GET /analytics/summary` | Cross-policy totals. |

### Reviewer dashboard (read-only; used by `frontend/dashboard/app.py`)

Stance per comment resolves to the latest **human** label if one exists, otherwise the latest **model** prediction
with `provisional: true`. Model stance is always provisional: the only stance model was trained on single-annotator,
non-adjudicated labels. Sentiment is tone from a pretrained model, stored separately and never mapped to stance. Only the
latest clustering run per policy is shown. Comment text is the PII-redacted form when the PII heuristic flagged it.

| Method & path | Purpose |
|---|---|
| `GET /policies/{policy_id}/review/overview` | Stance breakdown (human vs provisional counts, `human_labels_ready`), sentiment breakdown, cluster counts (`count` excludes the off-topic and noise groups; `off_topic_comment_count`, `noise_comment_count`). |
| `GET /policies/{policy_id}/review/clusters` | Latest clustering run: per cluster size, keywords (class-based TF-IDF), latest extractive summary with evidence IDs, representative comments, stance and sentiment mix. Order: topical clusters, then the off-topic group (`is_off_topic`), then noise. |
| `GET /policies/{policy_id}/review/terms` | Word-cloud term counts (each comment counts a term once). Accepts the filters below plus `top_n` (1-500). |
| `GET /policies/{policy_id}/review/comments` | Paginated search. Filters: `q` (every word must appear, case-insensitive), `stance` (`Support`/`Oppose`/`Neutral`/`Unclear`/`excluded`/`pending`), `sentiment` (`Positive`/`Negative`/`Neutral`/`pending`), `group_id`, `provisional` (`true` model-only, `false` human-only). Matching is on the PII-masked display text: a masked email or number is not searchable. |
| `GET /review/comments/{comment_id}` | Drill-down: text, source metadata, resolved stance, full stance and sentiment history, cluster and its summary, and `sections` (every policy section its merged submissions named, with a submission count each). |
| `GET /policies/{policy_id}/review/sections` | Feedback by policy section: `explicit` (submitted or imported against the section; a comment whose identical submissions named several sections counts under each, `submissions` counts submissions) and `inferred` (BM25 word overlap, only for comments with no explicit section), reported separately; totals `explicitly_linked`/`inferred_linked`/`not_linked` count each comment once; `multi_section_comments`. |

### Health

| Method & path | Purpose |
|---|---|
| `GET /health` | Liveness check. |

## Input validation highlights

- `original_text` must be non-blank (whitespace-only is rejected, not
  silently accepted as an empty comment).
- File uploads are validated by extension and size **before** any
  processing or database write (`backend/app/documents/ingestion.py::validate_upload`).
- `policy_section_id` on comment submission is checked to actually belong
  to the stated `policy_id`.
