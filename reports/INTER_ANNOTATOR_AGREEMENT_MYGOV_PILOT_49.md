# Inter-annotator agreement - MyGov pilot (49 items)

**Analysis only.** No label was changed, no disagreement was adjudicated, no model was trained. Aggregate figures only: no comment text, no item-level labels.

Generated 2026-11-25T11:11:44+00:00 by `python -m ml.indian_stance.agreement compare-labels`.

## 1. Inputs

| | Annotator A | Annotator B |
|---|---|---|
| File | `%LOCALAPPDATA%\PolicyLens\steward_review\mygov_pilot_50_review_v1\review_workbench_labeled.csv` | `%LOCALAPPDATA%\PolicyLens\steward_review\mygov_pilot_50_review_v2\review_workbench_filled.csv` |
| Label column | `human_label` | `stance` |
| Rows | 49 | 49 |
| SHA-256 | `074255eb250200e1e9662db2da7b9a2992656cca60fcf480e566e922c234d0d0` | `f64ab05457b1092dd9a764e93382eb3bf6bde300aff34da0897afd570dc2c569` |
| Unchanged after analysis | yes | yes |
| Columns read | `item_id`, `human_label` | `item_id`, `stance` |
| Raw label values | {'support': 24, 'unclear': 14, 'neutral': 8, 'oppose': 3} | {'support': 29, 'neutral': 9, 'unclear': 9, 'oppose': 2} |
| Rows whose letter case was normalised | 49 | 49 |

## 2. Matching (strictly by `item_id`)

- Matched items: **49**; unique IDs A 49, B 49; missing in A 0, missing in B 0; duplicates 0.
- IDs: MYG2-0001 … MYG2-0049 (contiguous, 49 IDs).
- All labels are one of Support / Oppose / Neutral / Unclear after letter-case normalisation; no other mapping was applied.

## 3. Headline agreement

| Measure | Value |
|---|---|
| Items | 49 |
| Observed agreement | **0.735** (36/49) |
| Chance agreement (from the two label distributions) | 0.375 |
| Cohen's κ | **0.576** |
| 95% CI for κ (bootstrap, 1000 resamples, seed 20261114, percentile) | **0.374 to 0.759** |
| Highest κ possible given each annotator's label frequencies (κ_max) | 0.804 |
| Mean per-class specific agreement (= macro-F1 of B against A) | 0.641 |

## 4. Confusion matrix (rows = A, columns = B)

| A \ B | Support | Oppose | Neutral | Unclear | A total |
|---|---|---|---|---|---|
| **Support** | 21 | 1 | 2 | 0 | 24 |
| **Oppose** | 0 | 1 | 2 | 0 | 3 |
| **Neutral** | 3 | 0 | 5 | 0 | 8 |
| **Unclear** | 5 | 0 | 0 | 9 | 14 |
| **B total** | 29 | 2 | 9 | 9 | 49 |

## 5. Per-class agreement

Specific agreement = 2 × agreed / (A count + B count). Precision and recall treat A as the reference (swap them to treat B as the reference); F1 equals specific agreement and is symmetric.

| Class | A count | B count | Agreed | Specific agreement | Precision (B vs A) | Recall (B vs A) | F1 |
|---|---|---|---|---|---|---|---|
| Support | 24 | 29 | 21 | 0.792 | 0.724 | 0.875 | 0.792 |
| Oppose | 3 | 2 | 1 | 0.400 | 0.500 | 0.333 | 0.400 |
| Neutral | 8 | 9 | 5 | 0.588 | 0.556 | 0.625 | 0.588 |
| Unclear | 14 | 9 | 9 | 0.783 | 1.000 | 0.643 | 0.783 |

## 6. Disagreements

Total: **13** of 49 items (26.5%). Not adjudicated.

| A said | B said | Items |
|---|---|---|
| Unclear | Support | 5 |
| Neutral | Support | 3 |
| Support | Neutral | 2 |
| Oppose | Neutral | 2 |
| Support | Oppose | 1 |

By pair, ignoring direction: Support / Neutral: 5; Support / Unclear: 5; Oppose / Neutral: 2; Support / Oppose: 1.

At least 6 of the 13 disagreements follow from the two annotators using the labels with different frequencies (the row and column totals differ); the rest come from different labels on items where the frequencies alone would allow agreement.

## 7. Interpretation

- κ = 0.576 is **moderate** agreement on the Landis & Koch (1977) descriptive scale (0.41–0.60 moderate, 0.61–0.80 substantial). These bands are conventions, not tests.
- The 95% interval runs from 0.374 (fair) to 0.759 (substantial). With 49 items the estimate is imprecise: the data are compatible with anything in that range.
- Against the threshold: the interval spans the project's suggested pilot threshold of κ ≥ 0.6, so this pilot does **not** establish that agreement meets it (the point estimate is below it).
- Observed agreement (0.735) is well above κ because chance agreement is high (0.375): both annotators used some labels far more than others, so raw percentage agreement overstates reliability.
- Use this pilot to revise the codebook at the confusion pairs in §6, then re-measure on new items. It is not a final reliability figure.

## 8. Limitations

- Small sample (49 items, one consultation). Per-class figures for rare classes rest on very few items.
- Only the four stance labels were compared. Exclusion codes, `unclear_reason`, confidence and rationale were not part of either file's label column and are not assessed.
- A's file records no annotation metadata (annotator identity, confidence, rationale, unclear reason or exclusion code). Who annotated, and whether the annotation was independent and blind to the other annotator, cannot be verified from the file.
- B's file records no annotation metadata (annotator identity, confidence, rationale, unclear reason or exclusion code). Who annotated, and whether the annotation was independent and blind to the other annotator, cannot be verified from the file.
- Both label sets were stored as an extra column in steward-review workbenches, not in annotator sheets. Neither file records annotator identity, rationale, confidence or unclear reason, so the project's full agreement check (agreement measure) could not be applied.
- When these labels were recorded, no steward approval existed for any of the 49 items (read-only audit of 25 Nov 2026: 0 approved, 49 pending). The text that was annotated had therefore not completed the steward identifier review that MyGov condition 1 requires before annotation.
- No institutional ethics approval or exemption is recorded in the project.
- B's file is byte-identical (SHA-256 f64ab054...) to review_workbench.csv.backup in the same folder, i.e. the second label set identified in the 25 Nov audit.
- Using these labels for training would additionally need two-annotator sheets with annotator IDs and adjudication of every disagreement; this analysis performs neither.
