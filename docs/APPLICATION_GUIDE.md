# PolicyLens application guide

How the consultation application works, who can do what, and the rules behind every figure it shows. To
install and start it, see the [README](../README.md#running-the-application). Verification evidence is in
[`reports/COMPLETE_APPLICATION_VERIFICATION.md`](../reports/COMPLETE_APPLICATION_VERIFICATION.md).

## 1. Architecture

```
 browser ──HTTP──▶ Streamlit web app (frontend/app/)          one process, 127.0.0.1:8501
                     │  calls the API only (bearer token), never the database or a shell
                     ▼
                   FastAPI (backend/app/)                      one process, 127.0.0.1:8000
                     ├─ routers/   auth, public, policies, bulk, analysis, review, reports, system …
                     ├─ services/  auth, authz, consultations, feedback, dataset_import, analysis_jobs,
                     │             review (canonical aggregation), reporting, audit …
                     ├─ analysis worker thread ──▶ ml/pipeline/analyze_policy.py (the same pipeline as the CLI)
                     └─ SQLite (backend/policylens_app.db), Alembic migrations at startup
```

Decisions and why:

- **Streamlit + FastAPI kept.** The existing API, services and ML modules are reused; the new web app is a
  second client of the same API (the demo's read-only dashboard, `frontend/dashboard/`, is the first).
- **Every rule lives in the API.** Permissions, lifecycle, validation, de-duplication and aggregation are enforced
  server-side, so the API is safe to call directly and the interface cannot drift from it.
- **One analysis worker per API process.** Jobs run one at a time in a background thread: on a CPU-only machine with
  about 16 GB RAM only one set of models (about 1 GB) is ever loaded, and the API stays responsive while a job runs.
  A consultation cannot have two active jobs (409). Run one API process (`--workers 1`, as the launcher does).
- **One aggregation for every view.** Dashboard, explorer, reports and downloads use `services/review.py`: human
  stance labels take precedence over model predictions, only the latest clustering run counts, and every percentage
  states its denominator. The numbers in a report are therefore the numbers on the dashboard.
- **SQLite** with WAL-safe online backups; PostgreSQL remains possible (see `docs/backend/DATABASE_COMPATIBILITY.md`).

## 2. Accounts and roles

| Role | Signs in | Can |
|---|---|---|
| Citizen | no | Read published consultations and their documents; submit feedback; get a receipt. |
| Reviewer | yes | Dashboard, Feedback explorer, Reports, read-only Consultations / Documents / Analysis. |
| Administrator | yes | Everything, including creating and publishing consultations, uploading documents, data imports, running analysis and managing accounts. |

**First administrator.** `python scripts/run_app.py` prints a one-time setup code while the database has no account.
Open *Staff sign-in*, enter the code, a username (3–64 characters: lowercase letters, digits, `.`, `_`, `-`) and a
password (at least 10 characters, not containing the username). Alternatively:
`python scripts/manage_users.py create-admin <username>` (prompts for the password).

**More accounts.** *Settings → Staff accounts*: add reviewers or administrators, switch a role, disable or re-enable
an account, reset a password (the account is signed out everywhere). The last active administrator cannot be
disabled or demoted. Everyone can change their own password under *Settings → My account*.

**Sessions** last 12 hours. Reloading the browser tab signs you out, because the session token is kept only in the
server-side web session, never in the browser. Five wrong passwords for one username lock sign-in for that username
for 15 minutes.

## 3. Consultations

A consultation is a policy put out for comment: title, description (shown to citizens), jurisdiction / issuing body,
source reference, optional feedback opening and closing dates, and an *export-restricted* switch.

```
 Draft ──Publish──▶ Published ──Close──▶ Closed
 (staff only)       (public; accepts feedback       (public, read-only;
                     between its dates)              final: cannot be reopened)
```

- New consultations are always drafts. A draft is invisible to the public (the API answers 404).
- *Publish* refuses a consultation whose closing date has passed, and warns when no document has been uploaded.
- A published consultation accepts feedback from `opens_at` (if set) until 23:59:59 UTC of the closing day (if set).
- *Close* is final, so the set of comments stays stable for reporting. Dates cannot be edited once closed.
- Administrators can import datasets into a consultation in any state (historical data).
- *Export-restricted* keeps comment text out of every report and download. Consultations holding MyGov comments are
  restricted by the migration.

Select the consultation to work on in the sidebar (or by clicking a row on *Consultations*); every staff page follows
that selection.

## 4. Policy documents

*Documents* → upload PDF (with a text layer), TXT or HTML, up to 20 MB. Each upload is a new version; nothing is
overwritten. The text is extracted in memory and split into sections by a heading heuristic (`Section 3.`,
`Clause 4`, `2.1 Title`, markdown headings); a document without headings becomes one *Whole document* section.

The **current document** is the latest version that was processed successfully. Citizens see it, they can point
their feedback at one of its sections, imports can map a section column onto it, and the analysis uses it for the
off-topic check and section inference.

Failures are kept as failed versions with the reason: not a PDF, an encrypted PDF, an empty or binary text file, and
"No text could be extracted. This is probably a scanned/image-only PDF…". **Scanned PDFs are not supported** (no OCR).

## 5. Citizen portal

Citizens open the application without signing in. They see published consultations (open ones first, then those not
accepting feedback, with the reason), read the document section by section, and submit:

- feedback text, 10–5,000 characters; optionally the section it is about and its language;
- optionally a name and e-mail **with the consent box ticked** (details without consent, or consent without details,
  are refused with a message). Contact details are stored apart from the comment and never appear in any analysis,
  report or download.

They get a receipt with a reference (`PL-…`). Pressing *Submit* twice stores the response once. Nobody can see
anyone else's feedback, and a citizen does not see their own after submitting. The privacy notice is shown next to
the form and on *About & privacy*.

## 6. Data imports (any CSV)

*Data imports* (administrators) → choose a CSV file (UTF-8 with or without BOM, or Windows-1252/Latin-1; comma,
semicolon, tab or pipe separated; first row = column names; up to 25 MB and 100,000 rows).

1. **Preview**: row and column counts, the detected encoding and separator, the first rows, blank cells per column.
   Nothing is written.
2. **Map columns**: comment text (required); record ID, language, submission date and policy section (optional).
   Column names are suggested from common spellings. The dataset name is recorded as each comment's source.
3. **Import**: the result shows rows read, new comments, rows merged into an identical existing comment, rows already
   imported, and rejected rows, each rejected row with its line number in the file and the reason (blank text, text
   over 20,000 characters, a record ID repeated in the file, an over-long language or date, a section not in the
   current document).

**Re-importing is safe.** A row is identified by dataset name + record ID; without a record ID column a stable ID is
derived from the text, so the same file imported again adds nothing. Keep the same dataset name when re-importing
the same data. Every import is listed in the import history with who ran it and the column mapping used.

## 7. Analysis

*Analysis* → **Run analysis** (administrators). The job runs in the background on the server, in four stages, and the
page updates every 2 seconds; you can leave the page.

| Stage | What it does | Model |
|---|---|---|
| Validation and privacy check | flags e-mail/phone patterns for masking; marks trivial text | rules |
| Sentiment (tone) | Positive / Neutral / Negative | `cardiffnlp/twitter-roberta-base-sentiment-latest` |
| Stance (provisional) | Support / Oppose / Neutral / Unclear | `models/stance/tfidf_logreg_v1` (or zero-shot mDeBERTa if configured) |
| Concern groups and summaries | off-topic check against the document, grouping, extractive summaries with evidence | `all-MiniLM-L6-v2` + HDBSCAN, K-Means fallback |

- **Incremental.** Sentiment and stance are computed only for comments that have none from the current model; a
  re-run after new feedback scores only the new comments. Concern groups are rebuilt (a new clustering run) when
  comments are missing from the latest run, when a newer document was uploaded, or when *Rebuild concern groups* is
  ticked; older runs stay in the database but only the latest is shown and counted.
- **Job states.** queued → running → completed (every stage completed), partial (some stage skipped or failed),
  failed (nothing completed, with the error). A job that was running when the application stopped is marked
  *interrupted* at the next start; the work it committed is kept and a new run completes the rest.
- **Out of date.** The page and the dashboard say when results are stale and list why: comments without sentiment
  or stance, results from a model other than the configured one (the next run replaces them), no concern groups
  although there are at least 6 comments (the grouping step was skipped or failed), comments outside the latest
  groups, or a newer document. With fewer than 6 comments no groups are formed and that is not "out of date".
- **Models come from the local cache only** unless the launcher was started with `--allow-model-downloads`. A stage
  whose model is missing is *skipped* with the reason; nothing is substituted, except that grouping falls back to
  TF-IDF + SVD vectors when the embedding model is missing, which the dashboard states. *Models used by this
  installation* (bottom of the page) shows what is available.
- **Stance is provisional**: the stance models have not been validated against adjudicated human labels. Human
  labels (imported with the annotation import API) always take precedence and are marked as human.
- **Sentiment is tone, not stance.** "I welcome this" and "I oppose this" can both be polite (Neutral tone).

## 8. Dashboard and Feedback explorer

The **Dashboard** has six tabs:

- *Overview*: distinct comments (identical texts once) and total submissions (every copy); coverage of each model;
  the latest run.
- *Sentiment* and *Stance*: distributions with counts and percentages, filterable by concern group, language and the
  other dimension. Percentages are of the comments that have a label; pending and excluded comments are shown
  separately. Stance separates human from provisional model labels.
- *Concerns*: one card per group with key terms, the stance and sentiment mix, the extractive summary and its
  evidence comments; then the unassigned and off-topic comments. *Explore* opens the group in the explorer.
- *Keywords*: word cloud and term table for the filtered comments. Word frequencies are computed for space-separated
  scripts; the page says how many comments contributed no terms (e.g. very short ones).
- *Policy sections*: per section of the documents, the comments linked explicitly (chosen by the citizen or mapped in
  the import) and, separately, those inferred by word overlap with the section text (BM25), with their stance and
  sentiment mix. Inferred links are suggestions, not facts.

The **Feedback** explorer searches comment text (all words must appear) and filters by stance, stance source,
sentiment, concern group and language; selecting a row opens the comment with its source (dataset, record ID,
channel), the policy section(s) its submissions named, every prediction in its history and its group. Recognised
emails, phone numbers and id numbers are always shown masked, and searching for one finds nothing.

When several people send identical text it is stored once and counted (*Identical submissions*); each submission
keeps the section it was sent against, so a comment sent against two sections counts under both on the dashboard's
*Policy sections* tab (*Submissions* counts every submission).

## 9. Reports and downloads

*Reports* → **Generate**, then **Download**. Every file is produced by the API from the same aggregation as the
dashboard.

| Download | Contents |
|---|---|
| Consultation report (PDF, HTML) | Metadata, coverage, models and versions, sentiment and stance tables with denominators, concern groups with summaries and evidence, sections, missing components, limitations. |
| Full analytical export (JSON) | Every figure of the report, machine-readable. |
| Sentiment and stance (CSV) | Distributions with counts, percentages and denominators. |
| Concern groups (CSV) | One row per group: size, key terms, stance/sentiment mix, evidence comment IDs. |
| Comment-level analysis (CSV) | One row per comment: source, section, sentiment, stance and its source, group; text in its PII-masked form. |

No download contains contact details or the unmasked original text. For an export-restricted consultation no
download contains comment text at all. CSV cells that a spreadsheet would execute as formulas are neutralised.
Downloads are recorded in the audit trail.

## 10. Operating it

| Task | How |
|---|---|
| Start / stop | `python scripts/run_app.py`; Ctrl+C. Port in use → exit status 2 with a message. |
| Back up | `python scripts/backup_db.py [--to FOLDER]` — consistent online copy, integrity-checked. |
| Reset a password | *Settings*, or `python scripts/manage_users.py reset-password <username>`. |
| Use another database | `--database-url sqlite:///path/to.db` (launcher and `manage_users.py`). |
| Allow model downloads | `--allow-model-downloads` (sets `POLICYLENS_ALLOW_MODEL_DOWNLOAD=1` for the API). |

Environment variables the launcher sets for its servers: `DATABASE_URL`, `POLICYLENS_API_URL` (where the web app finds
the API), `POLICYLENS_AUTH_MODE=enforced`, `POLICYLENS_SETUP_TOKEN` (first run only), `HF_HUB_OFFLINE=1` unless
downloads are allowed. Model choices: `POLICYLENS_SENTIMENT_MODEL`, `POLICYLENS_STANCE_MODEL` (`tfidf` or
`zeroshot`), `POLICYLENS_STANCE_MODEL_DIR`, `POLICYLENS_ZEROSHOT_MODEL`, `POLICYLENS_EMBEDDING_MODEL`,
`POLICYLENS_CLUSTER_K`, `POLICYLENS_OFFTOPIC_THRESHOLD`. `HF_HOME` selects the model cache.

## 11. Known limits

- One machine, `127.0.0.1`, plain HTTP; no TLS, no multi-factor authentication, no single sign-on.
- Scanned PDFs are not supported (no OCR). Section detection is a heuristic.
- The PII check finds e-mail addresses and phone numbers, not names or addresses: masking is not anonymisation.
- Sentiment was trained on English tweets; stance is provisional. Hindi and other non-English comments get a
  sentiment score from an English-trained model and are usually *Unclear* for the TF-IDF stance model.
- Rate limits and the sign-in throttle are kept in memory and reset when the API restarts.
- One analysis job at a time per installation; a large consultation (tens of thousands of comments) takes minutes to
  hours on a CPU.
