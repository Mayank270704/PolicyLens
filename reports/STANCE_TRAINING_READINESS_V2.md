# Stance training readiness, version 2

Indian data, 2026-12-20. For the external datasets, see [DATASET_TRAINING_READINESS.md](DATASET_TRAINING_READINESS.md).

## Verdict: BLOCKED for four-class training and evaluation

| Requirement | Status | Evidence |
|---|---|---|
| Source and file integrity | Met | 250 of 250 items match the source; no invalid rows |
| Identifiers removed before annotation | **In doubt** | 191 steward approvals recorded in 43 seconds; 10 comments later flagged for privacy |
| Two independent annotators | **Not met** | 0 of 178 stance labels have a second annotator |
| AI assistance recorded | **Not met** | Unknown for all 250 |
| Enough examples per class | **Not met** | Support 90, Oppose 1, Neutral 83, Unclear 4 |
| Independent evaluation set | **Prepared, not annotated** | 120 blank items, separate from training |
| More than one consultation | **Not met** | One, from 2016 |
| Tools and machine | Met | Local models run; MuRIL can be fine-tuned on the CPU |

Two of the blockers cannot be solved with code or a better model: people must do the reading and labelling, and Oppose examples must come from new
consultations. A Support-vs-Neutral rehearsal becomes possible after steps 1–5 below.

Details: [audit](INDIAN_STANCE_DATASET_AUDIT.md) · [imbalance](STANCE_CLASS_IMBALANCE_ANALYSIS.md) ·
[data plan](ADDITIONAL_DATA_COLLECTION_PLAN.md) · [model plan](STANCE_MODEL_EXPERIMENT_PLAN.md)

## Workflow for people

Run the commands from the repository root in PowerShell. `$A` is `data/annotations/indian` and `$R` is `$A/mygov_sprint_250_review_v1`:

```
$A = "data/annotations/indian"; $R = "$A/mygov_sprint_250_review_v1"; $S = "$env:LOCALAPPDATA\PolicyLens\steward_review"
```

**1. Settle the steward review.** The steward states whether each text was read in full. If not, review all 250 again, ideally with a person other than
annotator A. Nothing is approved automatically.

```
# only the 10 flagged items:
python -m ml.indian_stance.steward_review prepare --sheet $R/privacy_recheck_sheet.csv --subset all --out-dir $A/mygov_privacy_recheck_workbench_v1
# or all 250:
python -m ml.indian_stance.steward_review prepare --sheet $A/mygov_sprint_250_v1/mygov_sprint_250_annotator_A.csv --subset all --out-dir $A/mygov_sprint_250_recheck_workbench_v1

python -m ml.indian_stance.steward_review review --workbench <workbench folder> --steward <initials>
python -m ml.indian_stance.steward_review export --workbench <workbench folder>
```

Then make corrected versions. The original files stay as they are:

```
python -m ml.indian_stance.annotation_review apply-corrections --export <workbench folder>/steward_redactions.csv --out-dir $A/mygov_sprint_250_A_v2
python -m ml.indian_stance.labelling_sprint merge-steward --exports "$S\mygov_main_01_review_v3\steward_redactions.csv" "$S\mygov_sprint_191_review_v1\steward_redactions.csv" --corrections <workbench folder>/steward_redactions.csv --out-dir $A/mygov_sprint_250_merged_v2
```

**2. Record how each label was made.** Annotator A fills in `annotation_provenance.csv`: `HUMAN_INDEPENDENT`, `AI_ASSISTED` or `UNKNOWN`, the tool used, and
their own ID. If unsure, use `UNKNOWN`. Also settle whether comment text was sent to an outside service.

**3. Annotator B labels all 250 independently.** B must be a different person, read Hindi, and not see A's sheet, the review queue or any model
output. Give B the corrected text from step 1:

```
python -m ml.indian_stance.materialize_text --sheet $A/mygov_sprint_250_v1/mygov_sprint_250_annotator_B.csv --out-dir $A/mygov_sprint_250_B_v1 --steward-redactions $A/mygov_sprint_250_merged_v2/steward_redactions.csv
```

**4. Re-annotate AI-assisted items.** These need two people who worked without AI. B counts as one. A third person, or A after at least two weeks and
without seeing the old labels, provides the other. Keep the old labels; save new ones in a new file.

**5. Measure agreement, then adjudicate.**

```
python -m ml.indian_stance.validate_annotations <B sheet>
python -m ml.indian_stance.labelling_sprint agree --a <A sheet> --b <B sheet>
```

This gives Cohen's κ and `adjudication_sheet.csv`, which lists disagreements and everything either annotator flagged, including borderline items. The
adjudicator should be neither A nor B. If κ is below 0.6, revise the codebook and label a new sample first; the pilot reached 0.58. The adjudicator should
also decide the 23 items whose label changed since the earlier round, and all five Oppose and Unclear items.

**6. Build the final dataset.** Unresolved items are refused. With `--provenance`, items not recorded as `HUMAN_INDEPENDENT` are left out;
**without it, AI-assisted labels would be stored as human ones.** `labelling_sprint finetune` takes the same option. Use the provenance form that belongs to the A sheet you pass in, and add B's if there is one.

```
python -m ml.indian_stance.agreement build-labels --a <A sheet> --b <B sheet> --adjudication <filled sheet> --provenance $R/annotation_provenance.csv --out $A/mygov_sprint_250_labels_v1/labels.csv
python -m ml.indian_stance.stance_audit --sheet <A sheet> --b <B sheet> --provenance $R/annotation_provenance.csv --out reports/indian_stance_dataset_audit_v2.json
```

**7. Annotate the evaluation set** (`mygov_next_v1`, 120 items) the same way, without AI. Steward review comes first: 97 of the 120 have no approved text,
and the other 23 depend on step 1.

**8. Collect other consultations** following the [data plan](ADDITIONAL_DATA_COLLECTION_PLAN.md).

## When to assess again

- **Support vs Neutral rehearsal:** after step 6.
- **First fair comparison of the existing models:** after step 7. It will say little about Oppose or Unclear.
- **Four-class training:** when every class has at least 30 evaluation and 63 training items from at least three consultations.

## Changes in this phase

New:
- `ml/indian_stance/stance_audit.py`, `annotation_review.py`, `stance_sampling.py` and `model_timing.py`
- `tests/unit/test_stance_dataset_audit.py`
- the five reports of this phase, `indian_stance_dataset_audit_v1.json` and `indian_stance_sampling_v1.json`
- two private folders under `data/annotations/indian/`: `mygov_sprint_250_review_v1` and `mygov_next_v1`

Changed:
- `ml/indian_stance/labelling_sprint.py`: `merge-steward --corrections`, `finetune --provenance`, and a warning when a class has fewer items than folds
- `ml/indian_stance/agreement.py`: `build-labels --provenance`
- `PROJECT_STATUS.md` and `reports/ML_IMPROVEMENT_PROGRESS.md`

Tests: 944 passed, 0 failed (37 new).
