# PolicyLens

PolicyLens is an AI/ML-based public policy feedback analysis system. It allows
the public to submit comments on uploaded government policy documents, and
processes those comments at scale to surface structured, analyzable insight
for policymakers and researchers.

## Objective

Given thousands to hundreds of thousands of public comments on a policy
document, PolicyLens aims to:

1. Classify each comment into one of four stance categories: **Support**,
   **Oppose**, **Neutral**, or **Unclear**.
2. Group semantically similar comments that express the same underlying
   concern or idea.
3. Generate a representative summary for each group.
4. Preserve all original comments alongside their individual stance
   predictions.
5. Generate statistics and analytical outputs for each policy.

## Intended ML workflow

```
raw comments -> preprocessing -> embeddings -> stance classification
                                             -> semantic grouping -> summarization
                                             -> evaluation & statistics
```

Each stage is being developed as an independent, testable module under `ml/`,
orchestrated eventually by `ml/pipeline/`.

## Project structure

- `ml/` — ML pipeline modules (preprocessing, embeddings, stance
  classification, semantic grouping, summarization, evaluation, pipeline
  orchestration).
- `data/` — raw, processed, annotated, and sample datasets (raw/processed are
  git-ignored; see `.gitignore`).
- `research/` — literature review, methodology notes, identified research
  gaps, and experiment write-ups.
- `models/` — trained model artifacts (embeddings, stance, clustering);
  weights are git-ignored.
- `notebooks/` — exploratory analysis notebooks.
- `tests/` — unit, integration, and evaluation tests.
- `configs/` — configuration files for pipeline stages.
- `docs/` — architecture, dataset, and experiment documentation.
- `backend/` — FastAPI + SQLAlchemy backend (`backend/app/`).
- `frontend/` — Streamlit clients of the API: the application (`frontend/app/`: citizen portal and staff
  workspace) and the earlier read-only reviewer dashboard (`frontend/dashboard/`, used by the demo).
- `scripts/` — utility and automation scripts.

## Running the application

**Install** (Python 3.13 on Windows, Linux or macOS; CPU and about 16 GB RAM are enough):

```bash
python -m pip install -r requirements.txt
```

**Start** (from the repository root):

```bash
python scripts/run_app.py
```

The launcher opens (or creates, empty) the application database `backend/policylens_app.db` and migrates it to the
current schema (backing an older file up first), starts the API and the web interface on `127.0.0.1` only, waits until
both answer and opens <http://127.0.0.1:8501>. **Ctrl+C** stops both; the data stays in the database. Nothing is
seeded: a new installation has no consultation, no comment and no result.

**First run.** The launcher prints a one-time **setup code**. In the browser choose *Staff sign-in*, enter the code and
create the first administrator (or run `python scripts/manage_users.py create-admin <username>` instead). The code is
only valid while no account exists. Administrators add further accounts under *Settings → Staff accounts*.

**Who sees what.**

| Role | Can |
|---|---|
| Citizen (no account) | Browse published consultations, read the policy document, submit feedback (optionally with contact details, only with consent), get a receipt reference. Never sees anyone else's feedback. |
| Reviewer | Everything a citizen can, plus the dashboard, comment explorer, documents, analysis status and reports. |
| Administrator | Everything a reviewer can, plus creating, editing, publishing and closing consultations, uploading documents, importing datasets, starting analysis runs and managing staff accounts. |

Permissions are enforced by the API on every request, not only hidden in the interface.

**Typical workflow.** *Consultations* → create a draft (title, description, jurisdiction, source, feedback dates) →
*Documents* → upload the policy text (PDF with a text layer, TXT or HTML) and check the extracted sections → back in
*Consultations*, **Publish** → citizens respond on the portal; historical or offline responses are added under
*Data imports* (any CSV: you map its columns) → *Analysis* → **Run analysis** and watch each stage → *Dashboard*,
*Feedback* and *Reports* → **Close** the consultation when the period ends (closing is final).

**Models** are used from the local Hugging Face cache only (`HF_HOME`). Pass `--allow-model-downloads` once to fetch
missing ones (about 1 GB in all). A step whose model is not available is skipped and shown as such; nothing is
substituted for it, except the documented TF-IDF + SVD fallback for embeddings, which the dashboard labels.

| Option | Effect |
|---|---|
| `--database-url URL` | Use another database (default `sqlite:///backend/policylens_app.db`). |
| `--api-port`, `--ui-port` | Default 8000 and 8501. If a port is taken the launcher says so and exits with status 2. |
| `--no-browser` | Do not open a browser. |
| `--allow-model-downloads` | Let the analysis download a missing model from Hugging Face. |
| `--access-log` | Log every API request path (off by default: search terms appear in paths). |

Step-by-step workflows, the architecture and the privacy rules are in
[`docs/APPLICATION_GUIDE.md`](docs/APPLICATION_GUIDE.md). Accounts from the command line:
`python scripts/manage_users.py {create-admin,create-reviewer,reset-password,list}`.

**Back up** the database with the application stopped or running: `python scripts/backup_db.py` makes a consistent
copy with SQLite's online backup API (copying the file while the API writes to it can produce a corrupt copy).

## The synthetic reviewer demo

`scripts/run_demo.py` is a separate, self-contained demonstration: its own database, a fictional policy with 65
synthetic comments, the analysis run from the command line, and the earlier read-only reviewer dashboard. It runs
the API in *dev* access mode (every request is treated as an administrator, no sign-in), which is acceptable only
because it binds to `127.0.0.1` and holds synthetic data. Use `run_app.py` for real consultations.

**One command** (from the repository root):

```bash
python scripts/run_demo.py
```

This will:

1. Create a separate demo database, `backend/policylens_demo.db`, so your dev database is not touched.
2. On first run, load a fictional policy and 65 **synthetic** comments from
   [`data/sample/demo_policy_comments.csv`](data/sample/demo_policy_comments.csv).
3. Run the analysis pipeline (`python -m ml.pipeline.analyze_policy`): a PII check, pretrained sentiment, provisional
   stance, clustering, and extractive summaries. **The first run downloads the pretrained sentiment model (about
   500 MB)** from Hugging Face. Later runs reuse it and skip work that is already stored.
4. Start the API at <http://127.0.0.1:8000> (interactive docs at `/docs`) and the dashboard at
   <http://127.0.0.1:8501>, and open the dashboard in your browser. Press **Ctrl+C** to stop both.

Useful options:

| Option | Effect |
|---|---|
| `--reset` | Delete the demo database and start over. |
| `--offline` | Never download a model (also sets `HF_HUB_OFFLINE=1`); a step whose model is not cached is skipped and shown as unavailable. |
| `--skip-analysis` | Start the servers with whatever is already stored. |
| `--csv FILE --title "..."` | Load your own comments (`original_text`, `source_dataset`, `source_record_id`, optional `language`) as a new policy. |
| `--mygov [--mygov-root DIR]` | Load the real MyGov GODL consultation comments instead of the synthetic CSV (see below). |
| `--api-port`, `--ui-port`, `--no-browser` | Change ports, or do not open a browser. |

**What the numbers mean (read before showing the demo):**

- **Stance is provisional.** Human stance labels are not ready yet, so stance comes from the local TF-IDF + Logistic
  Regression run in `models/stance/tfidf_logreg_v1`, which was trained on 175 single-annotator, non-adjudicated
  comments. The API flags every model prediction `provisional: true`, and the dashboard says so wherever stance
  appears. When a human label exists for a comment it replaces the model prediction automatically. On the synthetic
  demo comments the model is often wrong (it finds very few Oppose), which is the point of the label. The stance run
  is git-ignored; on a fresh clone without it the stance step is skipped and the dashboard shows stance as unavailable.
- **Zero-shot stance (option).** `python -m ml.pipeline.analyze_policy --policy-id N --stance-model zeroshot`
  (or `POLICYLENS_STANCE_MODEL=zeroshot`) uses the multilingual NLI model
  `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`, with no stance training data. It scores three fixed
  hypotheses ("The writer is in favour of / is against / neither supports nor opposes {policy}") and returns
  Unclear when no hypothesis reaches probability 0.5. The policy name comes from the title (override with
  `--stance-target`); the first run downloads about 560 MB. It is the default for `--mygov` only:
  `python -m ml.pipeline.evaluate_stance_pilot` compares both models with the two MyGov pilot annotators. Zero-shot
  agrees with them more than TF-IDF does (Cohen's kappa 0.25 against each, vs 0.06 and 0.16) and, being
  multilingual, gives the Hindi (Devanagari) comments a label where TF-IDF marks them all Unclear. But on the 36
  items the annotators agree on, its accuracy only ties the always-Support baseline (0.583 each; TF-IDF 0.417).
  Either way, stance stays provisional.
- **Sentiment is tone, not stance.** It uses the pretrained `cardiffnlp/twitter-roberta-base-sentiment-latest`
  model (Positive / Neutral / Negative). It was trained on English tweets, so long, formal or Hindi/Hinglish
  comments are outside its domain. Set `POLICYLENS_SENTIMENT_MODEL` to use a different Hugging Face sentiment model;
  a newer model's scores replace older ones in the dashboard, and the older scores stay in each comment's history.
- **Clusters** come from `all-MiniLM-L6-v2` embeddings (multilingual MiniLM with `--mygov`). HDBSCAN runs first; on
  small or weakly structured sets it falls back to K-Means with k ≈ √(n/2) (override with `POLICYLENS_CLUSTER_K`).
  Summaries are extractive: they quote the comments nearest each cluster's centre. Stance is never an input to
  clustering.
- **Off-topic group.** When the policy has an uploaded document, each comment is compared with every paragraph of it.
  A comment whose best cosine similarity is below a threshold is put in a separate *Off-topic* group before
  clustering, so it does not pull the clusters around. The threshold is 0.20 for the multilingual model and
  **uncalibrated**: it was chosen from aggregate counts because no human off-topic labels exist yet. Set it with
  `--offtopic-threshold` or `POLICYLENS_OFFTOPIC_THRESHOLD` (`0` turns it off); other embedding models have no
  default. Only comments in the policy text's script are checked: Hindi comments score lower against an English
  policy text whatever their topic, so they are never flagged.
- Comments flagged by the PII heuristic are shown redacted.

**Real data: MyGov GODL consultation (local use only).**
`python scripts/run_demo.py --mygov` loads the public comments from the 2016 MyGov consultation on the draft
Government Open Data Use License – India. It reads `processed/mygov_comments_clean.csv` from the Indian source root
(`--mygov-root`, or `POLICYLENS_INDIAN_SOURCE_ROOT`) and writes to a separate database,
`backend/policylens_mygov.db`, which is git-ignored. MyGov allowed non-commercial academic research under conditions
([`docs/annotation/MYGOV_PERMISSION_CLEARANCE.md`](docs/annotation/MYGOV_PERMISSION_CLEARANCE.md)), so the loader:

- reads only the comment ID and text (the clean file has no usernames);
- redacts emails, phone numbers, URLs and ID-like numbers;
- leaves out the 14 comments flagged for a named sign-off or mention, because names in running text cannot be removed
  automatically (other names may still appear);
- shows the MyGov/NIC attribution and non-endorsement notice on the policy;
- stores the consultation description from the archived MyGov page (the government's text, not a comment) as the
  policy document, for the off-topic check. The draft licence itself was not archived.

Keep it local: publish aggregate figures only, and do not share comment text, screenshots of comment views, or the
database. With `--mygov` the demo uses zero-shot stance (unless `POLICYLENS_STANCE_MODEL` is set; `--offline` skips
stance if that model is not cached) and `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` embeddings
unless `POLICYLENS_EMBEDDING_MODEL` is set: it groups the Hindi (Devanagari) comments by topic instead of putting them all in
one cluster of their own.

To run the pieces separately against your own database:

```bash
uvicorn backend.app.main:app                                   # API (DATABASE_URL selects the database)
python -m ml.pipeline.analyze_policy --policy-id 1 --allow-download
streamlit run frontend/dashboard/app.py                        # set POLICYLENS_API_URL if the API is not on :8000
```

Review endpoints are documented in [`docs/backend/API_DOCUMENTATION.md`](docs/backend/API_DOCUMENTATION.md).

**Demo dashboard vs application.** The demo's dashboard (`frontend/dashboard/`) is read-only. Managing
consultations, documents, imports, analysis runs, reports and accounts is done in the application
(`scripts/run_app.py`) or through the API (`/docs`).

**Existing databases are migrated automatically.** On startup the API, the launcher and the analysis pipeline bring
the database to the current schema with Alembic. Before upgrading a SQLite file they copy it next to itself as
`<name>.pre-migration-<revision>-<timestamp>.db`. See
[`docs/backend/MIGRATIONS_GUIDE.md`](docs/backend/MIGRATIONS_GUIDE.md).

**Models used** (cached under `HF_HOME`; downloaded once with `--allow-download`, or by the demo without `--offline`):
`cardiffnlp/twitter-roberta-base-sentiment-latest` (sentiment), `sentence-transformers/all-MiniLM-L6-v2` and
`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (embeddings),
`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` (zero-shot stance), and the local, git-ignored
`models/stance/tfidf_logreg_v1` (provisional TF-IDF stance). A missing model is reported as `SKIPPED` and nothing is
stored for it; missing embedding weights fall back to TF-IDF + SVD vectors, and the clustering run records that.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `port 8000 is already in use` | Another API is running; stop it or pass `--api-port` / `--ui-port`. |
| `sentiment: SKIPPED ... not in the local cache` | Run once without `--offline` (or `analyze_policy --allow-download`), or set `HF_HOME` to the folder that holds the cache. |
| `stance: SKIPPED -- No stance model at ...` | `models/stance/tfidf_logreg_v1` is git-ignored and absent on a fresh clone; use `--stance-model zeroshot` or train it (`docs/ML_TRAINING_GUIDE.md`). |
| Bulk import returns 422 "CSV header is missing required column(s)" | The file needs the columns `original_text`, `source_dataset`, `source_record_id` (UTF-8 or Latin-1). |
| `--mygov`: `mygov_comments_clean.csv not found` | Pass `--mygov-root` or set `POLICYLENS_INDIAN_SOURCE_ROOT` to the Indian source root. |
| Dashboard says the API is not reachable | Start the API first, or set `POLICYLENS_API_URL`. |
| `run_app.py`: no setup code printed, nobody can sign in | An account already exists in that database. Reset a password with `python scripts/manage_users.py reset-password <username>` (add `--database-url` for another database). |
| Analysis stage shows *skipped: model not in the local cache* | Restart once with `--allow-model-downloads`, or set `HF_HOME` to the folder that holds the cache. |
| PDF upload fails with "probably a scanned/image-only PDF" | The PDF has no text layer. OCR is not implemented: upload a text PDF, or the text as TXT. |
| CSV import rejects rows | The import result lists each rejected row by its line number in the file, with the reason. Fix those lines and import the same file again; rows already imported are skipped, never duplicated. |
| `API 401` / "Your session has ended" | Sessions last 12 hours and end on restart of the browser tab; sign in again. |

### Tests and verification

```bash
python -m pytest -q                                                       # unit + integration (no servers, stub models)
python scripts/verification/app_acceptance.py <empty folder>              # the full product scenario through the UI, real models
python scripts/verification/app_browser_check.py <empty folder> <app.db>  # the same pages in headless Chrome, with screenshots
```

The verification scripts exit with status 1 on any failed check; see
[`scripts/verification/README.md`](scripts/verification/README.md) and
[`reports/COMPLETE_APPLICATION_VERIFICATION.md`](reports/COMPLETE_APPLICATION_VERIFICATION.md).

## Current development stage

A working consultation application: staff sign-in with roles, consultation lifecycle, document versions, a citizen
portal, universal CSV import, background analysis jobs with live progress, dashboard, comment explorer and
downloadable reports (PDF, HTML, JSON, CSV), on an API with migrations and audit logging. Stance is provisional: model
accuracy work (human-adjudicated labels, MuRIL fine-tuning) is the next phase. Verification evidence:
[`reports/COMPLETE_APPLICATION_VERIFICATION.md`](reports/COMPLETE_APPLICATION_VERIFICATION.md) (application) and
[`reports/END_TO_END_VERIFICATION_REPORT.md`](reports/END_TO_END_VERIFICATION_REPORT.md) (pipeline and demo). Status of
each workstream: [`PROJECT_STATUS.md`](PROJECT_STATUS.md).

## Development constraints

- Python is the primary ML language.
- Developed primarily on Windows, with CPU execution as the baseline and
  optional GPU acceleration where available.
- Local development machine has 16 GB RAM, with CPU execution as the baseline and
  optional GPU acceleration; dependencies and models are chosen to respect that
  constraint.
- Prefer free and open-source tools; avoid unnecessary dependencies.
