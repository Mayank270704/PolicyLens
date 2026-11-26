# ML experiment results — Indian (MyGov) stance classifier

**Status (2026-11-25): NO GENUINE MODEL HAS BEEN TRAINED. There are no real performance figures.**

## 1. Why there are no results yet

A check of every annotation sheet on 2026-11-25 found:

| Sheet | Items | Stance labels | Exclusion codes |
|---|---|---|---|
| MyGov `mygov_batch_v2`, annotator A | 541 | **0** | 0 |
| MyGov `mygov_batch_v2`, annotator B | 541 | **0** | 0 |
| Tweets `tweets_batch_v2`, A and B (not a training source; rights not cleared) | 1,500 each | 0 | 0 |

The steward review of the 49 pilot items has started: 49 items are still pending.

Training refuses unlabelled data, sentiment labels, AI/weak labels and single-annotator labels. No model was fitted on MyGov data, and no metric below describes MyGov comments.

## 2. Pipeline verification (SYNTHETIC data; NOT a result)

To confirm the commands work end to end, the full v2 grid was run on **160 synthetic rows**. Each class was cued by its own invented words, so the classes are trivially separable. The run was outside the repository and OneDrive.

| Check | Outcome |
|---|---|
| `train --check-only` | Ready (exit 0) |
| `train`, full `baseline_v2` grid | 120 configurations (4 model families: word LogReg, char LogReg, word LinearSVC, word+char LinearSVC), about 16 s on CPU |
| Calibration gate | Correctly **skipped**: 28 training examples per class, below 30 |
| Review policy | Margin threshold fixed on validation; 20.8% of validation items flagged |
| Data-sufficiency warnings | Raised correctly: below 30 training examples and below 10 test examples per class |
| `evaluate --report` | Single-use test evaluation and an aggregate report were written |
| `predict` | 21 rows in, 20 predicted, 1 empty row kept and flagged; all four classes produced |

The synthetic scores (macro-F1 1.00) only show that the code runs. **They must not be cited as model performance.**

Automated tests: see the final report of this work. The full suite passes, and the new tests are listed in §4.

## 3. Experiments that will be run when labels exist

All on `configs/indian_stance/baseline_v2.json`, seed 20261114:

| ID | Model | Features | Grid |
|---|---|---|---|
| A1 | TF-IDF + Logistic Regression | word 1–2-grams | C ∈ {0.3, 1, 3, 10}; min_df ∈ {1, 2}; max_features ∈ {all, 20k}; class_weight ∈ {none, balanced} |
| A2 | TF-IDF + Logistic Regression | char_wb 2–5-grams | C ∈ {1, 3, 10}; min_df ∈ {1, 2}; max_features ∈ {all, 50k}; class_weight as above |
| B1 | TF-IDF + LinearSVC | word 1–2-grams | C ∈ {0.1, 0.3, 1, 3}; the rest as A1 |
| B2 | TF-IDF + LinearSVC | word 1–2 + char_wb 2–5 | C ∈ {0.1, 0.3, 1, 3}; max_features ∈ {all, 50k} |

- **Selection:** validation macro-F1; ties keep the earlier, simpler configuration.
- **Locked test:** evaluated once.

The results table to fill in from the run:

| | Validation macro-F1 | Test macro-F1 | Accuracy | Weighted F1 | Support F1 | Oppose F1 | Neutral F1 | Unclear F1 |
|---|---|---|---|---|---|---|---|---|
| Selected model | — | — | — | — | — | — | — | — |

Error analysis (counts per confusion pattern, no text) will be added after the test evaluation.

## 4. What is needed to produce real results

**Genuine human stance labels:** two independent annotators on all 541 MyGov items, then adjudication. The route and the exact commands are in [docs/ML_TRAINING_GUIDE.md](../docs/ML_TRAINING_GUIDE.md).

Getting there requires the gates already documented:
- the institutional ethics record;
- the date of the MyGov email;
- the steward identifier review;
- codebook decisions D1–D6;
- a second annotator.
