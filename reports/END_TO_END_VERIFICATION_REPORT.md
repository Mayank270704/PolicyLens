# End-to-End Verification Report

Date: 2026-12-19. Branch `feature/reviewer-demo` (base commit `9c1f8f8`), uncommitted working tree.
Evidence is aggregate only: fictional policies and synthetic comments, no MyGov comment text.

## 1. Executive summary

The application works end to end. A fictional policy went through document upload, comment submission and bulk
import, real-model analysis (sentiment, provisional stance, clustering, extractive summaries with evidence links),
dashboard display, search and filters, analytics, reports and export. It then survived a restart and repeated
analysis without duplicates. **74/74** HTTP acceptance checks, **25/25** dashboard checks on analysed data, the
launcher checks and the ML edge-case checks pass. The pytest suite went from **676 to 685 passed, 0 failed**.

One **P0** defect was found and fixed: the existing synthetic demo database made six endpoints return HTTP 500. The
cause was that startup never migrated old databases. Fixing it exposed a second schema defect (missing migrations for
two tables), and the run also found two smaller defects (silent acceptance of non-CSV uploads, and a fragile policy
selector in the dashboard). All are fixed and have regression tests or harness checks.

## 2. Initial repository condition

- 160 tracked Python files, about 22,600 lines. Working tree clean at the start.
- `python -m pytest -q`: 676 passed, 0 failed, 158 warnings (joblib/NumPy 2.5 deprecation warnings only).
- `backend/policylens_demo.db` (synthetic) lacked `concern_groups.is_off_topic`, and neither local database had an
  `alembic_version` table. Against a copy of it, `GET /policies/1/concern-groups`, `/report`, `/analytics`,
  `/review/overview`, `/review/clusters` and `/review/comments/{id}` returned **500**.
- A stray tracked file named `cripts,tests,docs,research -Recurse -File |` (the help text of `less`, left by a mistyped
  shell command) is in the repository. It is harmless and was left untouched; remove it with `git rm` when convenient.

## 3. Environment and dependencies

- Windows 11, Python 3.13.7 (system interpreter, no venv), CPU only.
- Pinned packages in `requirements.txt` match the installed versions used here (fastapi 0.121.0, sqlalchemy 2.0.43,
  alembic 1.19.1, streamlit 1.57.0, transformers 4.57.1, torch 2.8.0, scikit-learn 1.9.0, pandas 3.0.5).
- `pip check` reports three conflicts in packages PolicyLens does not use (google-ai-generativelanguage and
  grpcio-status want protobuf < 6; httpcore2 wants h11 >= 0.16). No action taken.
- Hugging Face cache at `HF_HOME=M:\hf_cache` holds every model the pipeline uses; all runs here were offline
  (`HF_HUB_OFFLINE=1`). No model was downloaded or trained.

## 4. Confirmed defects and root causes

| # | Pri | Defect | Root cause |
|---|---|---|---|
| D1 | P0 | Old demo DB: 6 endpoints return 500 (`no such column concern_groups.is_off_topic`) | `init_db()` only called `Base.metadata.create_all`, which never alters existing tables. The Alembic migrations existed but nothing ran them. |
| D2 | P1 | A database built from the migration chain lacks `import_runs` and `submitter_contacts` | Both tables were added to the models without a migration. Found by the new chain-vs-models test. |
| D3 | P2 | Bulk import of a binary or non-CSV file returns 201 with 0 rows and 0 errors | No header check: the latin-1 fallback decodes anything into a junk header with no data rows, which looked like a successful empty import. |
| D4 | P2 | Dashboard policy selector used whole policy dicts as options | A dict option stops matching when any field of the policy changes, and the selection falls back to the first policy. It also blocked automated testing of policy switching. |
| D5 | P3 | `--offline` did not set the Hub offline switches | Loaders already use `local_files_only`, so no download happened, but nothing guaranteed it for library-internal Hub calls. |

## 5. Repairs implemented

- **D1/D2:** `backend/app/database.py` gains `migrate()`, called by `init_db()` (API startup, launcher, pipeline):
  - empty database: create the tables and stamp the head revision;
  - database with an `alembic_version`: upgrade to head;
  - legacy `create_all` database: detect the matching revision from the schema features each migration adds, stamp
    it, back up the SQLite file to `<name>.pre-migration-<rev>-<timestamp>.db`, then upgrade.

  `backend/migrations/env.py` accepts the app's connection and leaves logging alone in that case (`fileConfig` would
  disable uvicorn's loggers). The new migration `e8f2a6b41c07` creates `import_runs` / `submitter_contacts` only when
  they are missing.
- **D3:** `backend/app/routers/bulk.py` checks the comment-import CSV header and returns 422 with the missing and found
  column names. The annotation import's behaviour is unchanged.
- **D4:** `frontend/dashboard/app.py` uses policy IDs as selectbox options. The display is identical.
- **D5:** `scripts/run_demo.py --offline` sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` for its child
  processes.

## 6. Files modified

| File | Reason |
|---|---|
| `backend/app/database.py` | D1: migration-aware `init_db` with backup |
| `backend/migrations/env.py` | D1: run on the app's connection, keep logging |
| `backend/migrations/versions/e8f2a6b41c07_add_import_runs_and_submitter_contacts.py` (new) | D2 |
| `backend/app/routers/bulk.py` | D3 |
| `frontend/dashboard/app.py` | D4 |
| `scripts/run_demo.py` | D5 |
| `tests/unit/test_database_migration.py` (new, 5 tests) | D1/D2 regression: fresh, legacy (each revision), data preserved, backup, idempotent, chain == models |
| `tests/unit/test_bulk_import_export.py` (+4 tests) | D3 regression: binary file, wrong header, header-only, Latin-1 still imports |
| `scripts/verification/*` (new) | Reproducible end-to-end harnesses used for this report |
| `README.md`, `PROJECT_STATUS.md`, `requirements.txt` (comment), `docs/backend/{MIGRATIONS_GUIDE,DEVELOPER_GUIDE,DATABASE_SCHEMA}.md` | Documentation brought in line with the verified state |

## 7. Test results

| | Before | After |
|---|---|---|
| `python -m pytest -q` | 676 passed, 0 failed (177 s) | **685 passed, 0 failed** (208 s) |
| New tests | – | 5 migration tests, 4 bulk-upload header tests |

No test was skipped, weakened or removed.

## 8. End-to-end verification evidence

All runs used isolated databases outside `backend/`, real cached models and `HF_HUB_OFFLINE=1`.

**HTTP acceptance (`scripts/verification/e2e_acceptance.py`): 74/74 passed.** The scenario, step by step:
- **Setup:** start uvicorn; `/health` and `/docs` respond. Create the policy (201); a missing policy gives 404 and an
  invalid body 422.
- **Documents:** upload `.txt` (5 sections identified) and `.html`. `.docx` and empty uploads are rejected with 422.
  A corrupt PDF is stored as a failed version (no 500).
- **Comments:** 8 individual comments are submitted. A whitespace/case variant of the first is merged into it
  (multiplicity 2). Blank, missing-field, over-length and malformed-JSON requests return 422.
- **Bulk import:** the 65-row CSV gives 62 created and 3 merged duplicates. Re-importing it creates 0. A wrong header,
  a binary file and an empty file are each rejected with 422. In a mixed file the valid row is kept and the blank row
  reported. Import runs are audited.
- **Analysis:** 71 comments get 71 sentiment and 71 stance predictions. 6 clusters with summaries; every comment is in
  exactly one group; 18 evidence links, 0 outside their group. Integrity check `ok`, 0 FK violations.
- **Dashboard endpoints:** overview totals match the database. Stance filters partition 71/71 and sentiment filters
  71/71. A group filter returns exactly the cluster's size. Pages are disjoint. Bad filter values give 422. Comment
  detail carries stance and sentiment history and the cluster. Retrieval, analytics, report and the CSV export
  (71/71 rows) all succeed.
- **Repeat analysis:** a second run adds 0 rows of any kind, with 0 duplicate predictions.
- **Restart:** the overview and clusters are identical after restarting the API.
- **Incremental analysis:** one late comment gets exactly 1 new sentiment and 1 new stance prediction, and the latest
  clustering run covers all 72 comments once.
- **Timing:** 21 s for the first analysis, 16 s for the no-op re-run, 21 s for the incremental run.

**Dashboard (`dashboard_apptest.py`, Streamlit AppTest driving the real `app.py` against a live API):**
- **Analysed policy, 25/25:** KPIs equal API values; the provisional warning shows; there are 4 tabs and one expander
  per cluster; summary text comes from the API; the word cloud and results table render.
- **Interactions:** the stance, sentiment and text filters match API counts, and "Clear filters" resets them. "Show all"
  on a cluster sets the group filter, and the result count equals the cluster size. Pagination, "Open comment by ID"
  (metrics, stance and sentiment history, cluster summary), "Refresh data", and an unknown ID (shows the API's 404
  as an error) all work.
- **States:** API down shows the not-reachable error; an empty database shows the no-policies notice; an unanalysed
  policy shows the stance, sentiment and cluster empty states. Switching between two policies works.

**Launcher (`launcher_check.py`, on a copy of `backend/policylens_demo.db`): all passed.**
- **Occupied port:** clean error, exit 2, database untouched.
- **First run on the old-schema copy:** migrated with a backup; ready in 24 s. API, `/docs`, the dashboard health
  check and page, and the five previously failing endpoints all return 200. All 62 comments preserved. Analysis was a
  no-op (already stored).
- **Child crashes:** killing the API child makes the launcher exit 1, stop the dashboard and release both ports.
  Killing the dashboard child stops the API.
- **Second run:** identical row counts, existing policy reused, no new backup.
- **Fresh database with `--skip-analysis`:** seeded, stamped at head, no predictions.

**ML edge cases (`ml_edge_cases.py`): all passed.**
- **Inputs:** long (about 10k characters), Devanagari and punctuation-only comments are all scored with valid labels.
- **Alignment:** a batched prediction equals the single-comment prediction.
- **Small or empty sets:** fewer than 6 comments skips clustering; an empty policy stores nothing.
- **Missing models:** a missing sentiment model or stance artifact gives an explicit `SKIPPED` and no stored
  predictions. A missing embedder falls back to TF-IDF + SVD, recorded as `tfidf-svd+kmeans`.
- **Alternative models:** zero-shot mDeBERTa stance and multilingual MiniLM embeddings run offline, recorded under
  their model names and labelled provisional. Switching stance models keeps two separately versioned prediction sets.
- **Re-clustering:** `--recluster` adds a new clustering run and keeps the history.

**MyGov loader configuration:** with no source root, or a wrong one, `run_demo.py --mygov` exits with an actionable
message before opening `backend/policylens_mygov.db`; its size and timestamp were unchanged. No MyGov text was read.

## 9. Component status

| Component | Status |
|---|---|
| API startup, health, Swagger | VERIFIED WORKING |
| Database creation, migration of old databases, backup | VERIFIED WORKING |
| Policy CRUD, sections | VERIFIED WORKING (section detection is a heading heuristic) |
| Document upload: `.txt`, `.html` | VERIFIED WORKING |
| Document upload: `.pdf` | WORKING WITH LIMITATIONS: only a corrupt PDF was tested (stored as a failed version); no valid PDF fixture was exercised end to end |
| Comment submission, validation, duplicate merging | VERIFIED WORKING |
| Bulk CSV import and CSV export | VERIFIED WORKING (export carries the latest stance, not sentiment or cluster) |
| Sentiment | VERIFIED WORKING (pretrained, English-tweet domain) |
| Stance | WORKING WITH LIMITATIONS: provisional models only; TF-IDF predicts few Oppose; not human-validated |
| Embeddings, clustering, representatives, summaries, evidence | VERIFIED WORKING (K-Means chosen on these small sets; HDBSCAN path covered by unit tests) |
| Off-topic group | WORKING WITH LIMITATIONS: needs a policy document and a per-model threshold (default only for multilingual MiniLM; uncalibrated) |
| Analytics, report, retrieval | VERIFIED WORKING |
| Dashboard | VERIFIED WORKING via AppTest; visual rendering in a browser NOT TESTED |
| Launcher | VERIFIED WORKING; Ctrl+C shutdown NOT TESTED automatically |
| `--mygov` fresh load | BLOCKED: source CSV not present on this machine |

## 10. Remaining issues and blockers

- **MyGov source data absent.** `M:\dataset\indian\processed\mygov_comments_clean.csv` does not exist, so `--mygov` cannot
  build a new database here. The existing `backend/policylens_mygov.db` was not opened. It already has the current
  schema, so the first API start against it will only stamp its revision.
- **Manual checks still needed:** (1) open the dashboard in a browser and look at the charts; (2) press Ctrl+C in a
  `run_demo.py` console and confirm both servers stop; (3) upload a real text PDF.
- **Your demo database will be migrated on its next use.** The first `python scripts/run_demo.py` adds
  `is_off_topic` and writes a backup copy beside it. This was verified on a copy only.
- Stance quality, sentiment domain mismatch and the uncalibrated off-topic threshold are research limitations, not
  defects (deferred).
- The stray tracked file (section 2) and the three unrelated `pip check` conflicts remain.

## 11. Commands

```bash
python -m pip install -r requirements.txt
python scripts/run_demo.py                 # API http://127.0.0.1:8000 (/docs), dashboard http://127.0.0.1:8501
python scripts/run_demo.py --offline       # never download; uncached steps are skipped and shown as unavailable
python scripts/run_demo.py --skip-analysis # start with whatever is stored
python -m pytest -q                        # 685 tests
# separately:
uvicorn backend.app.main:app
python -m ml.pipeline.analyze_policy --policy-id 1 [--allow-download] [--recluster]
streamlit run frontend/dashboard/app.py
```

Verification scripts: `scripts/verification/README.md`.

## 12. Recommended next phase

1. Run the three manual checks in section 10.
2. Complete the steward review and the two-annotator MyGov labelling sprint. Then evaluate TF-IDF, zero-shot and
   MuRIL against adjudicated labels before stance is reported as anything but provisional.
3. Calibrate the off-topic threshold against human OFF_TOPIC labels.
4. Optionally add sentiment and cluster ID to the CSV export, and a PDF fixture test.
