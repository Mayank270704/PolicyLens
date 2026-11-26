# ML evaluation guide

## Three kinds of number, and which to trust

| Data | Used for | Where it appears |
|---|---|---|
| **Validation** (≈15%) | Choosing the model and its settings, and fixing the needs-review threshold | `validation_report.json`, `selection_results.json`, and the run report |
| **Locked test** (≈15%) | **One** final, unbiased estimate after all choices are made | `test_evaluation/test_metrics.json` and `--report` |
| **Pilot** (49 items) | Checking the codebook and annotation process (agreement) | `agreement.md`. **Never** reported as model performance. |

Both splits keep duplicate and normalised-equivalent comments in one split, and refuse near-duplicates between test and the rest.

The test set is **single-use**: `evaluate` refuses a second run on the same run folder, and refuses a data file that differs from the training one. If you change the model after seeing test results, the old test figure is no longer unbiased. Record that openly.

## Metrics

- **Macro-F1** is the primary metric. It is the unweighted mean F1 over Support, Oppose, Neutral and Unclear, so a rare class counts as much as a common one.
- **Also reported:**
  - accuracy;
  - weighted F1;
  - per-class precision, recall, F1 and support;
  - a confusion matrix (rows = human label, columns = prediction);
  - a scikit-learn classification report;
  - the five most common confusions.
- **Calibration** (only when applied): expected calibration error on validation.
- **Review policy:** the share of validation items flagged, plus accuracy on flagged and unflagged items. That shows whether the flag is catching the errors.

## Commands (PowerShell)

```powershell
# validation results are written by training; summarise a run (aggregates only, safe for reports\)
python -m ml.indian_stance.report --run-dir models\stance\indian_mygov_v1 --out reports\ML_RUN_indian_mygov_v1.md

# the single locked-test evaluation, plus an aggregate report
python -m ml.indian_stance.evaluate --model models\stance\indian_mygov_v1\model.joblib `
  --data data\annotations\indian\mygov_labels_v1.csv --report reports\ML_TEST_EVALUATION_indian_mygov_v1.md
```

## Error analysis

- **Files:** `validation_errors.csv` and `test_evaluation\error_analysis.csv` hold **item IDs and labels only**. They live in the gitignored run folder.
- **To see the text:** open the item in your private annotation sheet, locally. Don't paste comment text into reports, chat or AI tools.
- **Group errors by confusion pair:**
  - **Neutral ↔ Unclear:** usually a codebook boundary problem.
  - **Support ↔ Oppose:** often negation or a conditional.
  - **Any ↔ Unclear with a `TRUNCATED` reason:** a data limitation.
- **What to write:** counts per pattern in `reports/ML_EXPERIMENT_RESULTS.md`, never verbatim comments. That is MyGov's aggregate-only condition.

## Reading small-data results honestly

- With about 80 test items, one item changes accuracy by about 1.2 points. A class with 5 test items has an F1 that can swing by 0.2 or more.
- The run's `data_sufficiency_warnings` name every class below the recommended levels. Copy them into any write-up.
- Results describe **one 2016 consultation**: 541 items, about 48.6% of the displayed submissions, the most recent half. They are not Indian public opinion in general.
