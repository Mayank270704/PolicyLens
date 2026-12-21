# ML improvement – progress (resume here)

Rules in force: no training, no model downloads, no database or app changes, no commits, nothing written to C:, no
dataset text in chat/logs/reports, third-party data stays outside Git.

## Phase 1 – external dataset foundation: DONE (2026-12-20), verdict PARTIAL
- Work: ingestion, validation, duplicate/leakage audit and preparation of SemEval-2016, Hinglish and X-Stance.
- Files: `ml/external_datasets/`, `configs/external_datasets/audit_v1.json`, `tests/unit/test_external_datasets.py`,
  `docs/EXTERNAL_DATASET_GUIDE.md`, `reports/EXTERNAL_DATASET_AUDIT.md`, `reports/DATASET_LABEL_COMPATIBILITY.md`,
  `reports/DATASET_TRAINING_READINESS.md`, `reports/external_dataset_audit_stats.json`. All uncommitted.
- Output: `<workspace>/dataset/processed_external/external_audit_v1/` (contains third-party text; never commit).
- Verified: 4,870 / 3,545 / 67,271 records, 0 invalid, counts as previously reported; `--verify` reproduced every output;
  sources unchanged; full suite 907 passed.
- Candidates: SemEval 2,795 train; X-Stance 42,392 train; Hinglish 3,531 without a split.

## Phase 2 – Indian stance data quality, coverage and readiness: DONE (2026-12-20), verdict BLOCKED for four classes
- Code in `ml/indian_stance/`: new `stance_audit.py`, `annotation_review.py`, `stance_sampling.py`, `model_timing.py`; additions to
  `labelling_sprint.py` (`merge-steward --corrections`, class warnings, `finetune --provenance`) and `agreement.py` (`build-labels --provenance`).
- Tests: `tests/unit/test_stance_dataset_audit.py`, synthetic only. Full suite: 944 passed, 0 failed (37 new).
- Reports: `INDIAN_STANCE_DATASET_AUDIT.md`, `STANCE_CLASS_IMBALANCE_ANALYSIS.md`, `ADDITIONAL_DATA_COLLECTION_PLAN.md`,
  `STANCE_MODEL_EXPERIMENT_PLAN.md`, `STANCE_TRAINING_READINESS_V2.md`, `indian_stance_dataset_audit_v1.json`, `indian_stance_sampling_v1.json`.
- Private, ignored by Git: `data/annotations/indian/mygov_sprint_250_review_v1/` (queues) and `mygov_next_v1/` (120 evaluation + 60 enrichment, blank).
- Findings: 250 items valid and unchanged against the source; 0 independently verified labels; 191 steward approvals in 43 seconds;
  23 of 59 comments changed label since an earlier round; 242 items remain, 238 of them independent.

## Remaining (all need people)
1. Steward: confirm or redo the review. Annotator A: fill in `annotation_provenance.csv`. Annotator B: label the 250.
2. Adjudicate, build the labels, then annotate the 120 evaluation items.
3. Permission and collection for other consultations with real opposition.
4. Owner decisions: Hinglish rights; combining datasets; downloads (XLM-RoBERTa, IndicBERT, CUDA PyTorch).

Exact next step: step 1 of `reports/STANCE_TRAINING_READINESS_V2.md`. Afterwards, re-run `python -m ml.indian_stance.stance_audit` with `--b` and `--provenance`.

## Carried over from the application hardening task
`reports/FINAL_FUNCTIONAL_HARDENING_REPORT.md` was never written. The code and its verification are done (uncommitted):
full suite 865 passed at the time; app_acceptance 155/155; browser check 26/26; e2e_acceptance 74/74; launcher 25/25;
ML edge cases 20/20.
