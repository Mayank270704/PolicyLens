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
- `frontend/` — Streamlit reviewer dashboard (`frontend/dashboard/`), a client of the API.
- `scripts/` — utility and automation scripts.

## Running the reviewer demo

The reviewer dashboard is a Streamlit app that reads everything through the FastAPI API. It shows stance and sentiment
breakdowns, concern clusters with their summaries, a word cloud, and a comment search with drill-down to each comment.

**One command** (from the repository root, Python 3.13 with `requirements.txt` installed):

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
| `--offline` | Never download a model; a step whose model is not cached is skipped and shown as unavailable. |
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

## Current development stage

The project is in its **initialization phase**: directory structure, git
configuration, and documentation scaffolding only. No ML models, datasets, or
frontend/backend application code have been implemented yet. See
[`PROJECT_STATUS.md`](PROJECT_STATUS.md) for the current status of each
workstream.

## Development constraints

- Python is the primary ML language.
- Developed primarily on Windows, with CPU execution as the baseline and
  optional GPU acceleration where available.
- Local development machine has 16 GB RAM, with CPU execution as the baseline and
  optional GPU acceleration; dependencies and models are chosen to respect that
  constraint.
- Prefer free and open-source tools; avoid unnecessary dependencies.
