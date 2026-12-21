# PolicyLens — complete application verification

Date: 2026-12-20. Branch `feature/reviewer-demo` (base commit `9c1f8f8`), uncommitted working tree.
Machine: Windows 11, Python 3.13, CPU only, 16 GB RAM; models from the local Hugging Face cache, offline.

All data used here is synthetic (`tests/fixtures/app/`: an invented policy, invented comments, an invented issuing
body). No real consultation comment was read, used or quoted. Every number below comes from a run whose evidence
file is named next to it; nothing is estimated.

## 1. Result

| Check | Result | Evidence |
|---|---|---|
| Test suite (`python -m pytest tests -q`) | **823 passed**, 0 failed (685 before this work) | §7 |
| 28-step product scenario through the UI, real models, fresh empty database (`app_acceptance.py`) | **134/134 checks passed** | §8, `evidence.json` |
| Every page in headless Chrome (`app_browser_check.py`) | **20/20 checks passed**, no exception, no console error, 17 screenshots | §8.3 |
| Pipeline/demo regression (`e2e_acceptance.py`, demo API over HTTP, dev mode) | **74/74** | §8.4 |
| Demo launcher (`launcher_check.py`) | **OK** | §8.4 |
| Demo dashboard AppTest (`analysed`, `api_down`) | **OK, OK** | §8.4 |

The application is operational end to end: an administrator can start it on an empty database, set it up, create and
publish consultations with documents, collect citizen feedback, import any CSV, run the real analysis from the
interface, read the results, download reports, and stop and restart it without losing anything. The limits are in §9
and §10.

## 2. Starting it

```bash
python -m pip install -r requirements.txt
python scripts/run_app.py                     # API 127.0.0.1:8000, web 127.0.0.1:8501, opens the browser
```

First run: the launcher prints a one-time setup code; choose *Staff sign-in* and create the first administrator
(or `python scripts/manage_users.py create-admin <name>`). Models are used from the local cache only; add
`--allow-model-downloads` once on a machine without them. Workflows: [`docs/APPLICATION_GUIDE.md`](../docs/APPLICATION_GUIDE.md).
Backups: `python scripts/backup_db.py`.

## 3. What was implemented

| Brief section | Implemented |
|---|---|
| §2 Launcher | `scripts/run_app.py`: creates/migrates `backend/policylens_app.db` (backup before any upgrade), no seeding; busy port → message and exit 2; enforced authentication; offline models unless `--allow-model-downloads`; waits for both servers, opens the browser; Ctrl+C, Ctrl+Break or a terminate request stops both servers (new: the launcher catches Ctrl+Break/SIGTERM, which previously would have left the servers running). Independent of `run_demo.py`. |
| §3 Architecture | Streamlit web app `frontend/app/` (citizen portal + staff workspace), a pure API client; FastAPI with new routers (auth, public, analysis, system) and services; a background analysis worker in the API process running the existing pipeline. |
| §4 Roles | Public / reviewer / admin enforced per endpoint; scrypt hashing; hashed expiring session tokens; sign-in throttle; one-time setup code or CLI for the first admin; no hardcoded password; `127.0.0.1` only; `POLICYLENS_AUTH_MODE=dev` kept for the demo and tests only. |
| §5 Consultations | Create/edit (title, description, jurisdiction, source, dates, export restriction), draft → published → closed, search and status filter, selection, document versions, import history; public submissions respect status and dates. |
| §6 Documents | PDF/TXT/HTML, 20 MB, binary/encrypted/empty detection, extraction, sections, preview, versions with status and error; a synthetic text PDF tested end to end; scanned PDFs reported as unsupported (no OCR); the latest processed version is the analysis context. |
| §7 Citizen portal | Browse, read by section, section choice, submit, receipt; validation (length, unintelligible text, foreign section), idempotent double-submit, consent-gated contact details stored apart, privacy notice; nobody sees other people's feedback. |
| §8 Universal CSV import | Preview; encoding (UTF-8 with/without BOM, Windows-1252, Latin-1) and separator detection; header validation; mapping (text required; ID, language, date, section optional) with suggestions; stable IDs when absent; per-line errors; duplicate handling; re-import adds nothing; audit history. MyGov stays the separate, local-only `run_demo.py --mygov` path. |
| §9 Analysis jobs | `POST/GET` job API; queued/running/completed/partial/failed/interrupted persisted (migration); per-stage progress; one active job per consultation (409); one worker thread (one model set in memory); restart recovery; freshness/staleness; incremental, idempotent processing. *Run analysis* button with a live 2-second panel. |
| §10 ML | The existing pipeline, unchanged in method: sentiment (Positive/Neutral/Negative) kept apart from stance (Support/Oppose/Neutral/Unclear, provisional); human labels take precedence; missing models reported as skipped with the reason; only the documented TF-IDF+SVD embedding fallback; nothing trained, nothing fabricated. |
| §11 Dashboard | Overview, Sentiment, Stance, Concerns (groups, summaries, evidence, explore), Keywords (cloud + coverage note for languages), Policy sections (explicit vs inferred, labelled), Feedback explorer (search, filters, comment detail with history); one denominator rule everywhere. |
| §12 Reports | Summary PDF/HTML/JSON, sentiment/stance CSV/JSON, concerns CSV/JSON, comment-level CSV; PII-masked text only; none for export-restricted consultations; no contact details; CSV formula neutralisation. `GET /policies/{id}/report` rewritten on the canonical aggregation (it previously counted every historical clustering run and ignored human precedence). |
| §13 UI | Original design (navy/white government-analytics style, status badges, cards); staff navigation Dashboard, Feedback, Reports, Consultations, Documents, Data imports, Analysis, Settings; citizen navigation Consultations, About & privacy, Staff sign-in. Controls that do not apply to a role are not shown (and are refused by the API). |
| §14 Data/security | Migration `f3b9d1c4a2e6`; audit trail; online SQLite backup script with integrity check; no comment text, passwords or tokens in logs (checked on the run log); the PII check documented as a heuristic, not anonymisation; verification scripts exit 1 on failure. |

## 4. Architecture decisions

- **Kept Streamlit + FastAPI and the existing services/models.** The web app is a second API client; the demo's
  read-only dashboard is unchanged apart from moving its chart helpers into `frontend/dashboard/charts.py` for reuse.
- **Rules live in the API**, so the interface cannot be the only guard: every permission, lifecycle rule, validation
  and aggregation is enforced server-side and tested there.
- **One background worker thread per API process.** On a 16 GB CPU machine this guarantees at most one set of models
  in memory while keeping the API responsive. The launcher runs a single API process.
- **Canonical aggregation** (`services/review.py`) is shared by the dashboard, explorer, `/report`, analytics and every
  download, so the same question always gets the same number.
- **Standard-library scrypt** for passwords and opaque hashed tokens for sessions: no new dependency, nothing secret
  stored in clear. The token lives only in the server-side Streamlit session.
- **SQLite with the online backup API** for pre-migration backups and `scripts/backup_db.py`.

## 5. Files

New (application): `backend/app/models/{user,analysis_job,audit}.py`; `backend/app/routers/{auth,public,analysis,system}.py`;
`backend/app/schemas/auth.py`; `backend/app/services/{auth,audit,consultations,feedback,dataset_import,analysis_jobs,reporting,section_analysis}.py`;
migration `backend/migrations/versions/f3b9d1c4a2e6_consultation_lifecycle_auth_and_jobs.py`; `frontend/app/`
(`main.py`, `nav.py`, `state.py`, `ui.py`, `screens/*.py`, `views/*.py`); `frontend/dashboard/charts.py`;
`scripts/{run_app,manage_users,backup_db}.py`; `scripts/verification/{app_acceptance,app_browser_check}.py`;
`tests/fixtures/app/` (generator + generated PDF/CSVs); `tests/unit/test_app_{auth_and_access,consultations_and_portal,imports_jobs_reports}.py`,
`tests/unit/test_backup_script.py`; `docs/APPLICATION_GUIDE.md`; this report.

Changed: `backend/app/{database,main}.py`; `documents/extraction.py`; models `policy`, `import_log`, `contact`,
`__init__`; routers `policies`, `bulk`, `reports`, `review`, `analytics`, `comments`, `concerns`, `stance`,
`retrieval`; schemas `policy`, `bulk`, `report`, `review`; services `authz`, `bulk_import`, `analytics`, `review`,
`retrieval`; `ml/pipeline/analyze_policy.py` (progress callback, chunked commits; methods and log messages
unchanged); `frontend/dashboard/{api_client,app}.py`; `scripts/run_demo.py` (dev access mode, export restriction for
`--mygov`); `scripts/verification/{e2e_acceptance,launcher_check,ml_edge_cases}.py` (non-zero exit; dev mode for the
API-level script) and its README; `tests/conftest.py`; `tests/unit/test_authz_and_retention.py`,
`tests/unit/test_database_migration.py`; `requirements.txt` (declares the already-installed `matplotlib`, used by
the PDF report, and the verification-only `psutil` and `websocket-client`; nothing new to download); README,
PROJECT_STATUS and the backend/architecture docs.

## 6. Database changes (migration `f3b9d1c4a2e6`, head)

- `policy_documents`: `status` (default `draft`), `opens_at`, `closes_at`, `updated_at`, `text_export_restricted`.
  Existing consultations become drafts (nothing becomes public by itself); those holding MyGov comments become
  export-restricted.
- `import_runs`: `options` (mapping, encoding, separator, file name), `requested_by`.
- `submitter_contacts`: rebuilt (batch mode) so a comment can have one consented contact per submission
  (`uq_contact_per_submission`); every row copied.
- New tables `users`, `auth_sessions`, `analysis_jobs`, `audit_events`.
- Verified by `tests/unit/test_database_migration.py`: fresh database = models; databases at every earlier revision
  and pre-Alembic databases upgrade to head with rows kept and a backup written; the MyGov restriction is applied.

## 7. Tests

823 passed (`python -m pytest tests -q`, 102 s). New: 81 authentication/permission tests (including an
endpoint-by-endpoint permission matrix), 21 consultation/document/portal tests (including a real text PDF made with
matplotlib), 31 import/job/report tests (jobs run the real `analyze()` with stub models: completed, partial, failed,
conflict, interrupted, incremental, document-change re-clustering; report = dashboard = analytics with human
precedence across two clustering runs; downloads, formula injection, export restriction), 3 backup tests, 1 migration
test. One existing test was changed because the brief requires the opposite behaviour: `test_default_current_user_is_admin`
asserted that a request without a token is an administrator; it was replaced by
`test_request_without_token_is_public_by_default` and `test_dev_mode_keeps_the_old_admin_default` (the old behaviour
is kept, explicitly, in dev mode). No test was weakened or skipped. The `client` fixture now sets dev mode explicitly
so the existing API tests keep exercising the same paths; the new `app_client` fixture runs the API as the
application does.

## 8. End-to-end evidence

### 8.1 How the 28 steps were driven

`scripts/verification/app_acceptance.py` starts the application with `run_app.py` exactly as a user does
(enforced authentication, offline models, a new empty database) and performs every user action on the real
Streamlit pages with Streamlit's testing harness: typing into the forms, uploading files through the uploaders,
pressing the buttons. The pages call the running API over HTTP. In parallel it reads the API and, read-only, the
SQLite file to check that what the interface shows is what the server stored. AppTest runs the page scripts
in-process rather than in a browser, so §8.3 repeats the pages in a real headless Chrome.

Definitive run: 2026-12-20 01:51:27–01:52:29 (local time), 134/134 checks, exit 0. Two earlier full runs found the defects listed in §9; the run before the last change (column suggestions) passed 133/133.

### 8.2 The 28 steps

| # | Step | Result (from `evidence.json`) |
|---|---|---|
| 0 | Start on an empty database | Both servers up; one-time setup code printed; 0 consultations/comments/accounts; both ports listen on 127.0.0.1 only. |
| 1 | Sign in as administrator | Wrong setup code refused; admin created through the setup form; sign-out; wrong password refused with a generic message; signed in through the sign-in form. |
| 2 | Two consultations | Created from the form as drafts (#1 solar rules with a closing date, #2 library hours). |
| 3 | Upload a text PDF | A non-PDF upload kept as a failed version with a meaningful error; the synthetic PDF processed: 5 sections. |
| 4 | Inspect text and sections | Tabs show "Sections (5)"; headings in order; full text present; versions: v1 failed, v2 processed (current). |
| 5 | Publish | Confirmed in the UI; API status `published`. |
| 6 | Public portal | Lists the published consultation only (draft absent); no staff pages; 5 sections and the privacy notice shown. |
| 7 | Citizen feedback | Too-short text refused; contact details without consent refused; 3 submissions accepted with distinct `PL-…` references; exactly 1 contact row stored (the consented one). |
| 8 | Upload a CSV | Preview: 52 rows, 5 columns, `utf-8`, `,`; suggested mapping found all five columns (Feedback Text, Ref No, Lang, Received On, Clause). |
| 9 | Map columns | Mapping set in the five selectors and the dataset name; import button offered. |
| 10 | Import | 52 read, 46 new, 2 merged (identical text), 4 rejected; metrics shown in the UI; database 49 comments (3 portal + 46); section column mapped onto the document's sections. |
| 11 | Invalid rows | The 4 rejected rows reported with their file lines (50 blank text, 51 repeated record ID, 52 unknown section, 53 over-long language) and listed on the page. |
| 12 | Re-import (duplicates) | 0 new, 48 already imported, 4 rejected; comment and submission counts unchanged; both imports in the history. |
| 13 | Start analysis from the UI | "Not analysed yet" shown; *Run analysis* created job #1 (requested by the admin, status running); a second job for the same consultation requested meanwhile was refused with 409. |
| 14 | Observe progress | The live panel was shown while the job ran, with stage states changing (validation completed, sentiment running, stance and groups pending → all completed); the previous run also caught the groups stage running. Job completed, every stage completed, in 9.8 s wall time including page polling (49 comments). |
| 15 | Real model inference | 49/49 sentiment by `cardiffnlp/twitter-roberta-base-sentiment-latest`, 49/49 stance by `tfidf_logreg_v1` (provisional), groups embedded with `sentence-transformers/all-MiniLM-L6-v2` + HDBSCAN (not the fallback); predictions vary (sentiment Negative 15, Neutral 22, Positive 12). |
| 16 | Sentiment and stance in the dashboard | Distinct comments, submissions, coverage 100 %, provisional stance count and the sentiment table equal the API/database; sentiment and stance on separate tabs with separate label sets. |
| 17 | Groups, summaries, evidence | 2 groups in the first run: 44 comments (key terms *cooperatives, fee, rules*) and 3 comments (the Hindi ones; no key terms), 2 unassigned; every group has an extractive summary with evidence IDs from this consultation; one card per group; the latest run covers every comment once. |
| 18 | Search and filter | Text search "penalty", plus stance Oppose, and language "hi" (3 Hindi comments): counts on the page equal the API's. |
| 19 | Downloads | All six generated from the page (PDF ≥ 2 pages, HTML, JSON, 3 CSV); report numbers = dashboard numbers; comment CSV one row per comment; no contact details; the e-mail and phone number in a comment masked; the `=SUM(...)` comment neutralised to `'=SUM(...)`. Files kept in `downloads/`. |
| 20 | More feedback | 2 more via the portal; the same submission sent twice stored once (same reference, `duplicate_request`); 3 new comments. |
| 21 | Incremental re-run | "Results are out of date" shown; job #2 completed; sentiment "scored 3 comment(s) … (49 already scored)", stance "3 PROVISIONAL prediction(s) … (49 already predicted)". |
| 22 | No duplicates | One sentiment and one model stance per comment (52/52/52); no comment scored twice by a model; no duplicate texts; the new clustering run replaced the old in every view (2 runs stored, latest counted). |
| 23 | Second consultation independent | #2 published (no-document warning), its Windows-1252 semicolon CSV previewed as `cp1252`/`;`, text column suggested, 10 comments imported, "café" decoded correctly, analysed; consultation #1's counts unchanged; #2's dashboard counts only #2; searching #2 never returns #1's comments; #2's groups only #2's comments; the dashboard follows the sidebar selection. |
| 24 | Restart | Stopped with Ctrl+Break: exit 0, no server left, ports released; restarted; no setup code (an account exists); "database is up to date". |
| 25 | Persistence | Admin signs in again; every count of both consultations and the dashboard overview identical to before the restart; analysis history kept and "up to date". |
| 26 | Unauthorised users | Anonymous user sent to the public portal for all 7 staff pages; reviewer created in Settings; reviewer sees the dashboard but not Data imports, no *Run analysis*, no Publish/Close/Create; API: anonymous 401, reviewer create/analysis/import 403, bad token 401. |
| 27 | Close; submissions refused | Closed from the UI (confirm checkbox + button); portal lists it under "Not accepting feedback"; no form; API 409 for a new submission; its data still readable. |
| 28 | Clean shutdown | Launcher exit 0 after Ctrl+Break, "[app] stopped", both servers gone, ports released (2.4 s); `PRAGMA integrity_check` ok; no foreign-key violations; the server log contains no comment text, contact details or passwords. |

Audit trail of the run (counts by action): analysis.requested 3, auth.first_admin_created 1, auth.login 6, auth.login_failed 1, auth.setup_refused 1, consultation.created 2, consultation.published 2, consultation.closed 1, dataset.imported 3, document.uploaded 2, report.downloaded 6, user.created 1.

### 8.3 Browser check (headless Chrome 158)

`app_browser_check.py` on a copy of the acceptance database: portal (list, a closed consultation, About), sign-in
by typing into the real form, then every staff page through the sidebar and every dashboard tab. 20/20 checks
passed: every page rendered with no Python exception element, each titled page with its expected title; no JavaScript console error; the public
navigation shows only Consultations, About & privacy and Staff sign-in; after sign-in the eight staff entries appear.
Screenshots were reviewed visually; two cosmetic defects found that way were fixed (§9).

### 8.4 Regression of the earlier pipeline and demo

- `e2e_acceptance.py` (API over HTTP, dev mode, real models): 74/74.
- `launcher_check.py` (`run_demo.py`: ports, migration, restart, crash shutdown, on a copy of the demo database): OK.
- `dashboard_apptest.py` against the e2e database: `analysed` OK, `api_down` OK.

## 9. Defects found and fixed while verifying

| Defect | Fix |
|---|---|
| *Run analysis* raised `scope="fragment" can only be specified … during fragment reruns` when the click was handled in a full-page run. | Full rerun after starting a job. |
| Ctrl+Break or a terminate request ended the launcher without stopping the API and web servers (they run in their own process groups). | The launcher turns SIGBREAK/SIGTERM into its normal shutdown. |
| The import preview called a BOM-less UTF-8 file `utf-8-sig`. | `utf-8`, or `utf-8 (with BOM)`. |
| Column suggestions matched exact names only (missed "Feedback Text", "Ref No", "Received On"). | A second pass on contained keywords; exact matches win; no column suggested twice. |
| A consultation closed early still showed its future closing date on the portal. | The date is shown only while published. |
| A group without key terms was titled "Group #8 · · 4 comments". | "no distinctive terms". |
| The verification scripts printed FAILED but exited 0. | Exit 1 on any failure. |
| `matplotlib` (PDF report) was used but not declared. | Declared in `requirements.txt` at the installed version. |

## 10. Security and privacy: what is and is not guaranteed

- Authentication is for a single machine: `127.0.0.1`, plain HTTP, no TLS, no MFA, no SSO. A networked deployment
  needs a TLS reverse proxy and a security review first.
- The sign-in throttle and the portal rate limit are in memory and reset on restart.
- The PII check is a regular-expression heuristic (e-mail, phone and similar patterns). It does not find names or
  addresses; masked text is **not** anonymised. Downloads can still identify people.
- Contact details are stored only with consent, apart from comments, and never exported; the database and its backups
  still contain them (and password hashes) and must be protected.
- Comment text never appears in the logs written during the run (checked); a failed job's message is stored on the job
  for staff.
- `POLICYLENS_AUTH_MODE=dev` disables authentication; it is set only by the synthetic demo and the tests.

## 11. Not done, blockers and manual checks

- **Model quality is unchanged and limited**: stance is provisional (not validated against adjudicated labels);
  sentiment is an English-tweet model. On the 49-comment synthetic set HDBSCAN produced one group of 44 comments and
  one of 3 (the Hindi comments) — coarse grouping on a small set; this is the real output, not adjusted.
- **No OCR**: scanned PDFs are rejected with an explanation.
- **Performance at scale was not measured**: the acceptance set is 62 comments; the job ran in seconds. Tens of
  thousands of comments are expected to take minutes to hours on a CPU; not benchmarked here.
- **MyGov real data**: unchanged, local-only via `run_demo.py --mygov`; still blocked on this machine (source root
  absent). Not used in any check.
- **Checks still to do by hand** (not automatable here): pressing Ctrl+C in a real console window (Ctrl+Break, which
  reaches the same shutdown code, was tested); the browser opening by itself (`--no-browser` was used); choosing a
  file in a real browser's file dialog and saving a download through the browser (the same widget code was exercised
  by AppTest, and pages were rendered in Chrome); layout on narrow/mobile screens; a fresh-clone install from
  `requirements.txt` on another machine.
- **Nothing is committed.** All changes are in the working tree of `feature/reviewer-demo`.

## 12. Reproduce

```bash
python -m pytest tests -q
python scripts/verification/app_acceptance.py    <empty folder>/acc 8140 8640
python scripts/verification/app_browser_check.py <empty folder>/br <empty folder>/acc/app.db 8150 8650
python scripts/verification/e2e_acceptance.py   <empty folder>/e2e 8010
python scripts/verification/launcher_check.py   <empty folder>/launcher
```
