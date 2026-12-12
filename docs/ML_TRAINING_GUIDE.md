# ML training guide: from blank annotation sheets to a trained stance model

All commands are Windows PowerShell, run from the repository root:

```powershell
cd "C:\Users\MAYANK SWAROOP\OneDrive\Desktop\PolicyLens"
```

**Current state (2026-11-25):**
- **No human stance labels exist.** All 541 MyGov items are blank in both annotator sheets.
- The pipeline is built and has been tested on synthetic data only.
- Training on real data starts at Step 6, once labels exist.

## 1. How many labels are needed

| Level | Requirement | What it means for MyGov |
|---|---|---|
| **The code will run** | ≥ 5 training examples per class, and at least 1 per class in validation and in test | About **8 stance-labelled items per class** (32 in all). This only proves the plumbing; it is not a usable model. |
| **Stable training + calibration** | ≥ 30 training examples per class (`recommended.min_per_class_train`) | About **43 per class** overall, because training is 70% of the data |
| **Interpretable per-class test F1** | ≥ 10 test examples per class (`recommended.min_per_class_test`) | About **67 per class** overall, because test is 15% of the data |
| **Plan** | **Annotate all 541 items**: the 49-item pilot plus 492 main items, by **two people** each | 1,082 independent annotations plus adjudication. Median comment length is 52 words, so allow roughly **9–14 hours per annotator**. |

All 541 is the most this consultation can provide. Comments that get an exclusion code (off-topic, non-substantive, attachment-only) don't become stance examples.

If the rarest class ends up below the recommended levels, the pipeline still trains. It records a data-sufficiency warning in the run and the report, rather than hiding the problem. The pilot gives the first estimate of the class proportions.

## 2. Who does what

| Role | Who | Rule |
|---|---|---|
| Annotator A | The researcher | Annotates every batch independently |
| Annotator B | **A second trained person** (mentor or colleague under a confidentiality undertaking) | Annotates the same items independently. Never sees A's sheet. |
| Adjudicator | Preferably a third person; otherwise A and B by recorded discussion | Resolves disagreements and items either annotator flagged `needs_review = yes` |
| Data steward | A named person | Removes identifiers before any annotator sees text |

The training loader requires **two different annotator IDs** on every label, and `agreement` refuses the same ID on both sides. If no second person is available, you need to decide how to handle that. One option is a delayed blind re-annotation by the same person, measuring intra-annotator reliability. The code does not do this automatically.

## 3. The four classes (summary of [ANNOTATOR_DECISION_GUIDE.md](annotation/ANNOTATOR_DECISION_GUIDE.md))

> **Post-pilot revision (2026-11-25, pending adoption D6):** [STANCE_CODEBOOK_v2.md](annotation/STANCE_CODEBOOK_v2.md) and its ten-question [decision tree](annotation/STANCE_DECISION_TREE_v2.md) refine this summary. Their main changes:
> - Only verdicts on the proposal set the stance. A suggestion or clause criticism without one is Neutral.
> - Conditions are decided from the comment's own wording.
> - A rationale is required for every item.

The target is the 2016 draft licence. Ask, in order:

1. **Readable, with content?** If not, use an exclusion: `UNREADABLE`, `ATTACHMENT_ONLY` or `NON_SUBSTANTIVE`.
2. **About the draft licence at all?** If not, use `OFF_TOPIC`. This is an exclusion, not Neutral.
3. **Does it take a position on the draft?** If not, it is **Neutral**: questions, information, or distrust without a position.
4. **Can the direction be resolved?**
   - For the draft → **Support**. This includes "keep it, but fix clause 3".
   - Against the draft as written → **Oppose**.
   - Unresolvable → **Unclear**, with one `unclear_reason`: `MIXED`, `CONDITIONAL_UNRESOLVED`, `AMBIGUOUS_TARGET`, `MISSING_CONTEXT`, `TRUNCATED` or `SARCASM_UNRESOLVED`.

**Never label by tone.** Set `confidence` (1–3) for how clear your decision is, and set `needs_review` separately when someone else should look. A rationale of at least 3 words is required for Oppose, Unclear, exclusions and `needs_review = yes`.

> The codebook is still **PROPOSED**. Decisions D1–D6 in [INDIAN_STANCE_CODEBOOK_REVIEW.md](annotation/INDIAN_STANCE_CODEBOOK_REVIEW.md) must be taken before annotation; D6 = adopt after the pilot.

## 4. Batches

| Batch | Items | `--subset` |
|---|---|---|
| Pilot | 49 | `pilot_50` |
| Main 1–4 | 100 each | `main_01` … `main_04` |
| Main 5 | 92 | `main_05` |

Batches follow the fixed `annotation_order`.

## 5. Step by step

### Step 0 — codebook decisions (one-off)
- Take codebook decisions D1–D6.

### Step 1 — steward review of a batch
The pilot workbench already exists.

```powershell
$B = "pilot_50"     # later: main_01 ... main_05
$WB = "$env:LOCALAPPDATA\PolicyLens\steward_review\mygov_${B}_review_v1"
python -m ml.indian_stance.steward_review prepare --subset $B          # skip for pilot_50: already prepared
python -m ml.indian_stance.steward_review review --workbench $WB --steward "<steward name>"
python -m ml.indian_stance.steward_review status --workbench $WB
python -m ml.indian_stance.steward_review export --workbench $WB
```

### Step 2 — give each annotator their own sheet

```powershell
foreach ($S in "A", "B") {
  python -m ml.indian_stance.materialize_text `
    --sheet "data\annotations\indian\mygov_batch_v2\mygov_batch_v2_annotator_$S.csv" `
    --subset $B --steward-redactions "$WB\steward_redactions.csv" `
    --out-dir "data\annotations\indian\mygov_${B}_${S}_v1"
}
```

Give A only the `_A_` folder and B only the `_B_` folder.

These folders are gitignored but sit inside OneDrive. Whether OneDrive storage is acceptable is still an open ethics item, so follow the institution's decision.

### Step 3 — annotate and validate
- Fill **only** the label columns. Never edit the ID or provenance columns.
- In Excel, open the file through *Data → From Text/CSV* with UTF-8, and save as *CSV UTF-8*; otherwise Hindi text can be corrupted.

Before handing a sheet in, run:

```powershell
python -m ml.indian_stance.validate_annotations "data\annotations\indian\mygov_${B}_A_v1\mygov_batch_v2_annotator_A_${B}_with_text.csv"
```

Fix every error it reports. Both annotators do this for their own sheet.

### Step 4 — agreement and adjudication (after **both** sheets are finished)

```powershell
$A_SHEET = "data\annotations\indian\mygov_${B}_A_v1\mygov_batch_v2_annotator_A_${B}_with_text.csv"
$B_SHEET = "data\annotations\indian\mygov_${B}_B_v1\mygov_batch_v2_annotator_B_${B}_with_text.csv"
python -m ml.indian_stance.agreement measure --a $A_SHEET --b $B_SHEET --out-dir "data\annotations\indian\agreement_${B}_v1"
```

This writes:
- `agreement.md` and `agreement.json`: Cohen's κ with a bootstrap 95% CI, per-class agreement, and the A×B confusion matrix;
- `adjudication_sheet.csv`: every disagreement and every flagged item.

The adjudicator fills `adjudicated_stance` **or** `adjudicated_exclusion_code`, plus `adjudicated_unclear_reason` for Unclear and `adjudicator_id`, and saves the file under a new name (for example `adjudication_${B}_done.csv`).

**After the pilot:**
- Read the disagreements and revise the codebook. Log every change in `ANNOTATION_CHANGELOG.md`.
- A suggested rule of thumb: continue when κ ≥ 0.6; below that, revise the codebook and re-pilot.
- A 49-item κ has a wide interval. It is a check on the **process**, not a final reliability figure.

### Step 5 — repeat Steps 1–4 for `main_01` … `main_05`

### Step 6 — build the verified label file

```powershell
$LABELS = "data\annotations\indian\mygov_labels_v1.csv"
python -m ml.indian_stance.agreement build-labels `
  --a (Get-ChildItem data\annotations\indian\mygov_*_A_v1\*_with_text.csv).FullName `
  --b (Get-ChildItem data\annotations\indian\mygov_*_B_v1\*_with_text.csv).FullName `
  --adjudication (Get-ChildItem data\annotations\indian\agreement_*_v1\adjudication_*_done.csv).FullName `
  --out $LABELS
```

`build-labels`:
- keeps **agreed** items and **adjudicated** items;
- drops exclusions;
- refuses if any disagreement is unadjudicated;
- re-checks the file with the same loader that training uses.

Add `--exclude-phase pilot_50` if the codebook changed after the pilot and the pilot items weren't re-checked under the revised rules.

### Step 7 — readiness check, train, evaluate once, report

```powershell
python -m ml.indian_stance.train --data $LABELS --config configs\indian_stance\baseline_v2.json --check-only
python -m ml.indian_stance.train --data $LABELS --config configs\indian_stance\baseline_v2.json --out-dir models\stance\indian_mygov_v1
python -m ml.indian_stance.evaluate --model models\stance\indian_mygov_v1\model.joblib --data $LABELS --report reports\ML_TEST_EVALUATION_indian_mygov_v1.md
```

- **`--check-only`** prints label counts per split, the leakage report, blockers and warnings, and fits nothing. Exit codes: 0 = ready, 3 = blocked.
- **`train`** compares every LogReg and LinearSVC configuration on **validation** macro-F1, calibrates only if every class has ≥ 30 training examples, and saves the run.
- **`evaluate`** scores the locked test **once**. Run it only after you have stopped changing the model. A second run is refused.

Then copy the actual figures into `reports/ML_EXPERIMENT_RESULTS.md` and `reports/ML_MODEL_CARD.md`.

## 6. Messages you may see

| Message | Meaning |
|---|---|
| `missing required columns ... a blank annotation template is not a label file` | You passed an annotator sheet. Use the output of `build-labels`. |
| `N rows have no stance label (genuine human labels are absent)` | Labels are missing |
| `label_source other than 'human_adjudicated'` | Weak, AI, pseudo or sentiment labels are refused |
| `fewer than two distinct annotator_ids` | Every label needs two independent annotators |
| `too few training examples per class` / `split lacks a class` | Annotate more items of the named class |
| `not gitignored` | Choose a folder under `models\stance\` or `data\annotations\` |
