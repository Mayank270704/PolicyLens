# PolicyLens ML architecture — stance classification (Indian / MyGov strand)

**Task:** classify a public-consultation comment by the **author's position toward the policy proposal**:

- `Support`
- `Oppose`
- `Neutral`: no position on the proposal is expressed.
- `Unclear`: a position exists but its direction can't be determined. It always comes with an `unclear_reason`.

This is **stance, not sentiment**. An angry comment can support the proposal, and a polite one can oppose it.

**Scope:**
- **Data:** MyGov comments on one consultation, the 2016 draft "Government Open Data Use License – India". 541 de-duplicated items, so this is not "Indian public opinion".
- **Machine:** 16 GB RAM, CPU as the baseline with optional GPU; scikit-learn TF-IDF models. No transformers or paid APIs in this pipeline.
- **No user interface.** This is a pipeline of command-line modules.

## 1. Data flow

```
MyGov source (OLD workspace, read-only)
  └─ mygov_quality ─ build_batches ──► blank annotator sheets A/B (541 items, IDs only)   data/annotations/indian/
        steward_review (local, outside OneDrive): reviewer removes identifiers, types APPROVE ─► steward_redactions.csv
        materialize_text (needs MyGov + ethics clearance records) ──► A and B sheets with redacted text, per batch
        ── two people annotate independently; validate_annotations checks every sheet ──
        agreement measure ──► Cohen's kappa + adjudication_sheet.csv ──► adjudicator fills it
        agreement build-labels ──► labels.csv  (label_source = human_adjudicated; ≥ 2 annotators per row)
  train  (validation-only model selection) ──► models/stance/<run>/  (gitignored)
  evaluate (locked test, once) ──► test_evaluation/ + aggregate report in reports/
  predict  (batch CSV in → CSV out)
```

## 2. Modules (`ml/indian_stance/`)

| Module | Role | Status |
|---|---|---|
| `annotation_schema.py` | The only place allowed values are defined: 4 stance labels, unclear reasons, exclusion codes | Reused |
| `validate_annotations.py` | Row-level checks of a finished annotator sheet | Reused |
| `steward_review.py` | Human identifier review before annotation (MyGov condition 1) | Reused |
| `materialize_text.py` | Adds redacted text to blank sheets for the pilot (`pilot_50`) or main batches (`main_01`–`main_05`); clearance-gated | Extended: numbered main batches |
| `agreement.py` | Inter-annotator agreement, adjudication sheet, verified label file | **New** |
| `data_loader.py` | Refuses anything that isn't adjudicated human stance: sentiment, weak/AI/pseudo labels, single-annotator rows, context-only sources, unjustified merges | Reused |
| `preprocess.py` | Light normalisation shared by training and prediction | **New** |
| `splits.py` | Group-aware, stratified, seeded train/val/test split plus a leakage checker | Reused |
| `modeling.py` | Pipeline construction, scores, calibration, the needs-review rule | **New** |
| `train.py` | Model grid, validation selection, optional calibration, artefacts and metadata; `--check-only` readiness check | Extended |
| `evaluate.py` | Single-use locked-test evaluation, error analysis, `--report` | Extended |
| `report.py` | Aggregate-only Markdown summary of a run (no IDs, no text) | **New** |
| `predict.py` | Batch prediction from a CSV, streamed in chunks | **New** |

Configs are in `configs/indian_stance/`. `baseline_v2.json` is current; `baseline_v1.json` is kept unchanged.

## 3. Design decisions and why

| Decision | Reason |
|---|---|
| **TF-IDF + Logistic Regression** (model A) and **TF-IDF + LinearSVC** (model B): word 1–2-grams, character 2–5-grams, and word + character. Grids over `C`, `min_df`, `max_features` and `class_weight`. | Strong small-data baselines that fit in seconds on a CPU. Neither is assumed best: the grid selects on validation macro-F1. |
| No stop-word removal, stemming or lemmatisation | Removing stop words deletes "not", "no" and "never" (the lesson of the Canadian Experiment 3), and stemming damages Hindi and policy terms. Contractions are expanded ("don't" → "do not") so the negation stays a token. |
| Devanagari-aware token pattern | Python's `\w` splits Hindi words at vowel signs. |
| Leakage-safe splits | Items sharing a text group (exact or normalised duplicates) or an author form one group, and a group is never split across train/val/test. Near-duplicates (token Jaccard ≥ 0.8) between test and the rest are refused. |
| Validation-only selection; locked test used once | Test numbers stay honest. `evaluate` refuses a second run or changed data. |
| Calibration only if every class has ≥ 30 training examples | Sigmoid (Platt) scaling with group-aware folds. Below that threshold, probabilities would be noise, so **no confidence value is reported**. |
| `needs_review` ≠ `Unclear` | `needs_review` means the model is unsure: a small decision margin (uncalibrated), or top probability < 0.6 (calibrated). `Unclear` is a class a human assigns. |
| Write-once outputs with hashes | Runs, reports and predictions are never overwritten. `predict` refuses a model whose hash differs from training. |
| Private outputs stay out of git | Models embed vocabulary from private comments, so `train` refuses non-gitignored folders in the repo. `models/stance/*` and `data/annotations/**` are gitignored. Reports in `reports/` contain aggregates only. |

## 4. Saved run (`models/stance/<run>/`)

| File | Content |
|---|---|
| `model.joblib` | The scikit-learn Pipeline (`features` = TF-IDF vectoriser, `clf` = classifier), wrapped in `CalibratedClassifierCV` when calibrated. Vectoriser and classifier are kept in one object so they can't drift apart. |
| `model_metadata.json` | Model version, label mapping, training-data SHA-256, parameters, calibration, review policy, validation summary, environment, data-sufficiency warnings |
| `label_mapping.json` | The four labels and the classifier's class order |
| `run_manifest.json` | Config (with hash), seed, label counts per split, leakage report, model hash, test-use counter |
| `splits.csv`, `selection_results.json`, `validation_report.json`, `validation_errors.csv` | Split assignment, every grid point's validation macro-F1, full validation metrics, and validation errors (IDs and labels only) |
| `test_evaluation/` | Created once by `evaluate`: `test_metrics.json` and `error_analysis.csv` |

The model version is `<config_version>.<model name>.<first 8 hex of training-data SHA-256>`, for example `indian_stance_baseline_v2.tfidf_word_logreg.ad071aae` (a synthetic example).
