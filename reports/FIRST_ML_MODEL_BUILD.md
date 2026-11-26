# First ML model build — MyGov stance classifier

**Date:** 2026-11-26.

**Outcome:** the engine is built and tested, but **no research model was trained**. No approved, human-adjudicated MyGov labels exist yet. Every result referred to below comes from **synthetic** fixtures and is not a research result.

## 1. Data readiness (checked by counts only; no comment text was read out)

| Data | Rows | Labels | Usable for training? |
|---|---|---|---|
| MyGov batch sheets A and B (`data/annotations/indian/mygov_batch_v2/`) | 541 each | 0 | No: blank, and text not yet materialised |
| MyGov pilot sheet for B (`mygov_pilot_50_B_v1/`) | 49 | 0 | No: blank |
| MyGov pilot labels in the steward workbenches (`%LOCALAPPDATA%\PolicyLens\steward_review\…`) | 49 + 49 | A: Support 24, Unclear 14, Neutral 8, Oppose 3. B: Support 29, Neutral 9, Unclear 9, Oppose 2. | **No.** Old protocol; steward review 0/49 approved; no annotator IDs; not adjudicated. The trainer refuses them: they lack `label_source`, `adjudication_status` and `annotator_ids`. |
| Adjudicated label file from `agreement build-labels` | — | — | **Does not exist** |
| Tweets batch sheets | 1,500 each | 0 | No: blank; rights not cleared |
| Canadian consultation files (`data/annotations/new_experiment/`, `previous_research/`, `data/processed/…`) | 250 / 600 / 400 / 10,043 | Four-class labels | **Out of scope.** A different country, consultation, target and protocol. The 250-item Canadian test split was already used in Experiments 1–3. |

- **Agreement and adjudication:** the pilot's agreement was measured (κ = 0.576). **No adjudication has been done.**
- **Gates for MyGov text:**
  - no institutional ethics record;
  - the MyGov email date is still `NOT_SUPPLIED`;
  - no steward export exists.

## 2. What was implemented

The existing modules in `ml/indian_stance/` were extended; nothing was duplicated.

| Step | Where |
|---|---|
| Load the adjudicated label CSV; refuse sentiment, weak or AI labels, single-annotator rows, unknown labels and empty text | `data_loader.py` (existing) |
| **Provenance gate (new):** with `require_label_manifest`, only the unedited output of `agreement build-labels` is accepted, checked by hash and row count | `train.py` |
| **Old-protocol pilot excluded (new):** `exclude_annotation_phases: ["pilot_50"]`; the excluded count is recorded | `train.py` |
| Class distribution, leakage components and the excluded counts are reported by `--check-only` and stored in the run manifest | `train.py` |
| Group-aware, stratified, seeded train / validation / locked-test split | `splits.py` (existing) |
| **Near-duplicate prevention (new):** texts with token Jaccard ≥ 0.8 are joined into one split group. The leakage check now also covers validation vs train. | `splits.py` |
| Light preprocessing: Unicode normalisation, lower-casing, whitespace; negations kept; no stop words or stemming | `preprocess.py` (existing) |
| **Model A:** TF-IDF word 1–2-grams + LogisticRegression (balanced, C ∈ {0.3, 1, 3}). **Model B:** TF-IDF word 1–2-grams + LinearSVC (balanced, C ∈ {0.1, 0.3, 1}). Selection on validation macro-F1. | `configs/indian_stance/first_model_v1.json` (new), `train.py` |
| Metrics: accuracy, macro-F1, weighted-F1, per-class precision, recall and F1, confusion matrix, classification report. The locked test is used **once**, after selection. | `evaluate.py` (existing) |
| Saved run: pipeline (`model.joblib`), metadata, class labels, config with its hash, label-file SHA-256, model version. **The default folder (new)** is `models/stance/<config_version>.<label-file hash>`. | `train.py` |
| **Batch prediction CLI.** Output: `comment_id` (**new:** or `row_number` when the input has no ID; `--id-col` and `--text-col` options), `predicted_stance`, `confidence` (blank unless calibrated), `needs_review`. No comment text in the terminal. | `predict.py` |

- **Calibration:** applied only when every class has at least 30 training examples. Otherwise no confidence is reported.
- **needs_review:** marks model uncertainty. It is separate from the Unclear class.

## 3. Synthetic rehearsal (not research performance)

The whole chain was run from the command line on **160 synthetic items**, outside the repository:
1. synthetic A and B sheets;
2. `build-labels`;
3. `train --check-only`, then `train`;
4. `evaluate`;
5. `predict`.

What it showed:
- The provenance gate accepted the build-labels output.
- Models A and B were compared over 6 configurations in about 5.5 s on CPU.
- Calibration was correctly skipped, with 28 training examples per class.
- A second test evaluation was refused.
- Prediction without an ID column numbered the rows.

The synthetic classes are separable by construction, so **their scores mean nothing and are not reported**.

## 4. Model location

**No genuine model exists.** `models/stance/` holds only the three earlier Canadian experiment runs. A real run will be written to `models/stance/indian_stance_first_model_v1.<first 8 hex of the label file's SHA-256>/`, which is gitignored.

## 5. Commands (PowerShell, from the repository root)

```powershell
# 1. Build the label file from two finished, validated annotator sheets per batch, and the filled adjudication sheets
python -m ml.indian_stance.agreement build-labels --a <A sheets> --b <B sheets> --adjudication <adjudicated sheets> --out data\annotations\indian\mygov_labels_v1.csv

# 2. Readiness check (fits nothing): class counts, leakage, excluded pilot rows, blockers
python -m ml.indian_stance.train --data data\annotations\indian\mygov_labels_v1.csv --config configs\indian_stance\first_model_v1.json --check-only

# 3. Train Models A and B and select on validation macro-F1
python -m ml.indian_stance.train --data data\annotations\indian\mygov_labels_v1.csv --config configs\indian_stance\first_model_v1.json

# 4. Evaluate the selected model on the locked test, once
python -m ml.indian_stance.evaluate --model models\stance\<run>\model.joblib --data data\annotations\indian\mygov_labels_v1.csv --report reports\ML_TEST_EVALUATION_<run>.md

# 5. Batch prediction (comment_id is optional; without it, rows are numbered)
python -m ml.indian_stance.predict --model models\stance\<run>\model.joblib --input <comments.csv> --output <predictions.csv>
```

## 6. Tests

- **New:** `tests/unit/test_first_ml_engine.py`, with **20 tests**, all passing. They cover:
  - the four-class label checks: `Mixed`, `Undecided`, lowercase `support`, sentiment values and blank labels are all refused;
  - empty comments and missing columns;
  - the provenance gate, including a missing manifest and a label file edited after its manifest;
  - pilot exclusion;
  - near-duplicate grouping, and the validation-vs-train leakage check;
  - Model A vs Model B selection;
  - the versioned save folder, and reloading a saved model in a fresh Python process;
  - batch prediction with and without an ID column, with no text in the terminal.
- **Full suite:** `python -m pytest tests -q -p no:cacheprovider -W ignore::DeprecationWarning` → **590 passed**.
- **Integrity:** 20 protected files were hashed before and after: the pilot label files, the annotation sheets and the agreement report. **0 changed, 0 missing.**

## 7. Remaining blockers before genuine training

The **single blocker** is the **adjudicated, approved MyGov labels**. Producing them requires, in order:

1. **Institutional ethics** approval or exemption, recorded.
2. **The actual date of the MyGov email**, entered in `docs/annotation/CLEARANCE_RECORD.json`.
3. **Steward review and export** for each batch (`main_01` … `main_05`).
4. **Two different annotators** labelling each batch independently under STANCE_CODEBOOK_v2, with validated sheets.
5. **Agreement measured and every disagreement adjudicated**, then `build-labels`.

**Data volume:** all 492 main items are needed. At least 5 training examples per class is the code's floor; about 30 per class for calibration, and about 10 per class in the locked test. Oppose was about 5% in the pilot, so its test estimate will be imprecise and will be reported with that caveat.
