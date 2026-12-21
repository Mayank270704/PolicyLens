# Privacy and Access Control

States plainly, for every control in this section, whether it is
**implemented**, **an interface only (not enforced everywhere)**, or
**requires deployment configuration** — per the explicit instruction to
document exactly this distinction.

## Authentication

**Implemented.** Staff accounts live in `users` (`backend/app/models/user.py`), with roles `reviewer` and `admin`.
Citizens have no account.

- Passwords are hashed with scrypt (`hashlib.scrypt`, N=2^14, r=8, p=1, 16-byte random salt; `services/auth.py`);
  verification is constant-time, and an unknown username still costs one hash so timing does not reveal which
  accounts exist. Policy: 10–256 characters, at least 4 distinct characters, not containing the username.
- Signing in returns a random bearer token (`secrets.token_urlsafe(32)`); only its SHA-256 is stored
  (`auth_sessions`). Sessions expire after 12 hours and are revoked on sign-out, password change, password reset and
  deactivation. The web interface keeps the token in the server-side Streamlit session only (never in a URL, cookie or
  browser storage).
- Failed sign-ins: a generic message, an audit event, and a throttle of 5 failures per username per
  15 minutes (in memory, so it resets when the API restarts).
- No password is hardcoded anywhere. The first administrator is created either with a one-time setup code that
  `scripts/run_app.py` prints (valid only while no account exists; compared in constant time) or with
  `scripts/manage_users.py create-admin`. The last active administrator cannot be disabled or demoted.
- Not implemented: multi-factor authentication, password expiry, account lockout persisted across restarts,
  single sign-on. Transport is plain HTTP: the application binds to `127.0.0.1` and is meant for one machine. A
  networked deployment needs a TLS-terminating reverse proxy in front of it and a review of these controls first.

## Role-based authorization

**Implemented and enforced by the API** (`services/authz.py`), not only by hiding controls in the interface.

| Role | Rank | Access |
|---|---|---|
| `public` (no token) | 0 | `/public/*` (published and closed consultations, feedback submission), `/auth/*`, `/health` |
| `reviewer` | 1 | plus read-only staff endpoints: consultations, documents, sections, review/dashboard, analytics, concerns, stance, retrieval, reports and downloads, import history, analysis status |
| `admin` | 2 | plus every write: consultations (create/edit/publish/close), documents, imports, raw comment endpoints, raw text export, annotation import, analysis jobs, user management |

A request with no token is `public`; a staff endpoint answers 401 (with `WWW-Authenticate: Bearer`), a role too low
answers 403, an invalid or expired token answers 401. The permission matrix is tested endpoint by endpoint in
`tests/unit/test_app_auth_and_access.py`.

**Dev mode.** `POLICYLENS_AUTH_MODE=dev` restores the earlier behaviour (a request without a token is treated as an
administrator). Only `scripts/run_demo.py` (synthetic data, `127.0.0.1`) and the test fixtures set it. The default,
and what `scripts/run_app.py` sets explicitly, is `enforced`.

## Audit trail

**Implemented.** `audit_events` (`services/audit.py`) records who did what and when: sign-in successes and failures,
setup, account changes, consultation create/update/publish/close, document uploads, imports, analysis job requests,
raw exports and report downloads. Details are short scalars only (ids, counts, filenames, formats); comment text,
passwords, tokens and contact details are never written to it. Import runs and analysis jobs keep their own history
(`import_runs`, `analysis_jobs`) with the requesting user.

## Secure file handling

**Implemented.** `documents/ingestion.py::validate_upload` checks
extension and size *before* any content is read into an extractor.
Uploaded file bytes are never written to a shared or predictable
filesystem path — extraction happens entirely in memory
(`io.BytesIO`/direct string decode), and the only persisted artifact is
the extracted text stored in the database. The original filename is
never used to construct a filesystem path (it's stored only as a
metadata string), so there is no path-traversal surface from a malicious
filename.

## Import audit logs

**Implemented.** Every bulk comment import and annotation import creates
an `ImportRun` row (`backend/app/models/import_log.py`) — append-only,
recording `source_label`, timing, per-outcome counts, and up to 200
detailed row-level errors (with `error_count` always reporting the true
total, never silently truncated). Queryable via
`GET /policies/{id}/import-runs`.

## Data retention configuration

**Interface implemented; no automated deletion.**
`RETENTION_POLICY_DAYS` (unset by default — indefinite retention) and
`services/retention.py::find_retention_candidates()` identify comments
older than the configured threshold. **This function only ever reads and
reports; it never deletes anything.** Deleting real submitted public
comments is a records-retention/legal decision this codebase deliberately
does not automate — an actual deletion operation, if ever built, should
be a separate, explicitly-invoked, individually-audited action, not a
side effect of a reporting query.

## PII flagging

**Implemented, explicitly bounded.** `services/privacy.py::scan_for_pii`
is a regex heuristic (email/phone/SSN-shaped patterns). Its own
`PiiScanResult.DISCLAIMER` states, verbatim: a clean scan does **not**
mean the text is anonymous. `POST /comments/{id}/validate` surfaces this
flag for human review; nothing in this codebase treats
`pii_flagged=False` as a certified anonymity guarantee.

## Restricted access to raw submissions

**Implemented.** Raw comment endpoints (`/comments/*`, `/policies/{id}/comments*`, including the raw-text export)
require `admin`. Reviewers see comment text through the review endpoints, which return the PII-masked display text
(`services/review.py::display_text`): the stored redacted text for comments the heuristic flagged, and for every
other comment the original masked again at the moment it is shown, so a CSV-imported comment that the analysis has
not scanned yet never shows a recognised email, phone or id number either. The same masked text is what keywords,
word counts, group labels and search use: searching for a masked value finds nothing (the database pre-filter is
confirmed on the display text), so search cannot be used to test which comment holds a given email or number.
Extractive summaries are masked again when served (`/review/clusters`, `/concern-groups/{id}/summary`, comment
detail), in case one was stored by an older version. Citizens never see any comment, including their own after submission: they get a
receipt reference only.

**Export-restricted consultations.** A consultation can be marked `text_export_restricted` (the migration sets it for
every consultation holding MyGov comments). For such a consultation the raw export answers 403, and every report and
download (PDF, HTML, JSON, CSV) leaves comment text out and keeps ids, counts and model output. Keywords are words
taken from the comments, so those downloads leave out group keywords too and name each group by its number.

**Downloads** contain PII-masked text only (never `original_text`) and never contact details. CSV cells starting
with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'` so spreadsheet programs do not execute them
(`services/reporting.py::csv_safe`).

## Separation of contact details from research records

**Implemented.** The citizen portal asks for contact details only as an option, and stores them only when the
consent box is ticked (contact details without consent, or consent without details, are rejected with a message).
They go to `submitter_contacts`, one row per submission (`submission_ref`), never into `comments`. No analysis,
report, export, analytics or retrieval code reads that table, so no download can contain a contact field. The
privacy notice shown next to the form says what is collected and how it is used.

## Citizen portal safeguards

- Only `published` consultations inside their feedback window accept submissions (409 otherwise); drafts are
  invisible (404). Closing is final.
- Each form carries a random submission token: pressing *Submit* twice stores the response once and returns the
  same receipt. An identical text submitted separately is counted as another submission of the same comment
  (`multiplicity`), with its own receipt.
- Text 10–5,000 characters; unintelligible input rejected; the section must belong to the current document.
- 20 submissions per minute per client address (in memory).
- New comments are scanned for emails and phone numbers at once and shown masked to reviewers.

## Logging

**Implemented.** Comment text is never logged by default
(`LOG_COMMENT_TEXT=false`, see `docs/backend/SETUP_GUIDE.md`). Import
error reports cap any included text to an 80-character snippet
(`bulk_import.py::TEXT_SNIPPET_LEN`), never the full comment. `scripts/run_app.py` starts the API without its
request access log (request paths carry search terms; `--access-log` turns it on). When an analysis job fails, the log
records only the exception type; the full message is stored on the job, visible to signed-in staff only.

## Limits stated plainly

- The PII check is a regular-expression heuristic. It finds e-mail addresses, phone numbers and similar patterns; it
  does **not** find names, addresses or other identifying details in running text. Masking is not anonymisation, and
  a downloaded file with masked text can still identify people.
- Backups (`scripts/backup_db.py`) and the database itself contain comment text, contact details and password
  hashes: protect them like the database.
- The rate limiter and sign-in throttle are per API process and reset on restart.

## Summary table

| Control | Status |
|---|---|
| Authentication (staff) | Implemented: scrypt hashes, hashed session tokens, expiry, revocation, throttle |
| Role-based authorization | Implemented on every endpoint; tested as a matrix |
| Secure file handling | Implemented |
| Audit trail | Implemented (`audit_events`, `import_runs`, `analysis_jobs`) |
| Import audit logs | Implemented |
| Data retention configuration | Interface implemented; no automated deletion (by design) |
| PII flagging | Implemented, explicitly bounded (regex heuristic, not a guarantee) |
| Restricted access to raw submissions | Implemented: raw text admin-only; export-restricted consultations keep text out of every download |
| Separation of contact details | Implemented and in use: portal, consent-gated, never exported |
| Logging discipline | Implemented: no comment text; access log off by default in `run_app.py` |
| Transport security / MFA | Not implemented: localhost deployment only |
