# ML prediction guide

## Input

A UTF-8 CSV with these columns (other columns are ignored and not copied):

| Column | Required | Notes |
|---|---|---|
| `comment_id` | yes | Must be unique. A duplicate is refused. |
| `comment_text` | yes | Use the same redacted form the model was trained on |

## Command (PowerShell)

```powershell
python -m ml.indian_stance.predict --model models\stance\indian_mygov_v1\model.joblib `
  --input data\annotations\indian\new_comments.csv --output data\annotations\indian\new_comments_predictions_v1.csv
# add --include-text to copy comment_text into the output (local use only; refused where git could track it)
```

`--run-dir models\stance\indian_mygov_v1` works in place of `--model`.

## Output

| Column | Meaning |
|---|---|
| `comment_id` | As given |
| `comment_text` | Only with `--include-text` |
| `predicted_stance` | Support / Oppose / Neutral / Unclear. Blank if the row was unusable. |
| `confidence` | Calibrated top probability, **only if the model was calibrated** (every class ≥ 30 training examples). Otherwise blank: raw SVM or LogReg scores are not probabilities. |
| `needs_review` | `yes` if the **model** is unsure or the row is unusable; `no` otherwise |
| `review_reason` | `LOW_MODEL_CERTAINTY`, `EMPTY_TEXT` or `MISSING_ID` |
| `model_version` | For example `indian_stance_baseline_v2.tfidf_word_logreg.<data hash>` |

**`needs_review` is not `Unclear`.** `Unclear` is a stance class: the model thinks the comment's position can't be determined, and it may be confident about that. `needs_review` says the model's own decision is uncertain, and it can apply to any class. Treat flagged rows as "a human should label this".

## Behaviour

- **Rows are kept:** no row is dropped. Empty or missing text, or a missing ID, gives no prediction and `needs_review = yes`.
- **Memory:** input is read in chunks of 5,000 rows (`--chunksize`), so memory stays low (the baseline is a 16 GB RAM, CPU-only machine).
- **Write-once output:** an existing output file is refused, and a failed run leaves no partial file.
- **Integrity:** the model's SHA-256 must match the value recorded at training, or prediction is refused.
- **Clear errors** are given for a missing file, missing columns or duplicate IDs; the exit code is 2.

## Use limits

- **What the model knows:** it was trained on **one consultation's** comments about one draft licence. It does not transfer to other policies, tweets or other languages without new labelled data.
- **Not ground truth:** predictions must never be used as labels for training, or presented as human annotations.
- **MyGov conditions** apply to any publication of results: aggregate-only, attribution, no implied endorsement.
