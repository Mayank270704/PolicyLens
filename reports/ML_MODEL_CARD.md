# Model card — PolicyLens MyGov stance classifier

**Status: NOT TRAINED.** This card describes the model the pipeline will produce. The bracketed fields are filled from `model_metadata.json` and the test report once a run on genuine human labels exists. No figure here describes a trained model.

## Model details

| | |
|---|---|
| Version | [`model_version` from `model_metadata.json`; format `<config>.<model>.<data-hash prefix>`] |
| Type | TF-IDF features with a linear classifier: Logistic Regression or LinearSVC, whichever has the higher validation macro-F1 |
| Inputs | One comment's redacted text, as the annotators saw it |
| Outputs | Support / Oppose / Neutral / Unclear; `needs_review`; calibrated `confidence` only if calibration was applied |
| Training code | `ml/indian_stance/train.py`, config `configs/indian_stance/baseline_v2.json`, code commit [from metadata] |
| Hardware | CPU only; trains in seconds to minutes; no GPU or external API |

## Intended use

- **For:** research on automatic stance detection in public consultations. The output supports human analysts.
- **Use it to:** triage and summarise comments on the **2016 MyGov draft "Government Open Data Use License – India"** consultation, with flagged items reviewed by a person.
- **Out of scope:**
  - other consultations or policies;
  - tweets or other platforms;
  - decisions about individuals;
  - any official or government-endorsed reading of public opinion;
  - producing labels for training other models.

## Training data

- **Content:** [N] human-adjudicated MyGov comments. Each has two independent annotators, and an adjudicator where they disagreed. Exclusions (off-topic, non-substantive, attachment-only, unreadable, withheld) are removed.
- **Source:** 541 de-duplicated items from one 2016 consultation; about 48.6% of the displayed submissions (the most recent half).
- **Training-data SHA-256:** [from metadata].
- **Label distribution by split:** [from `run_manifest.json`].
- **Agreement:** [Cohen's κ (decisions) with 95% CI, from the `agreement` outputs].
- **Rights:** MyGov's permission for non-commercial academic research, with conditions (see `docs/annotation/MYGOV_PERMISSION_CLEARANCE.md`), plus [institutional ethics reference].

## Evaluation

- **Selection:** validation macro-F1 [value].
- **Locked test, evaluated once:** macro-F1 [value]; accuracy [value]; weighted F1 [value]; per-class F1 [values].
- **Calibration:** [applied or not; expected calibration error].
- **Review policy:** [rule, and flag rate on validation].
- **Data-sufficiency warnings:** [copy from the run].

## Known limitations and risks

- **One consultation, one draft text.** Vocabulary cues are specific to this policy. Expect performance to drop elsewhere.
- **Small data.** Per-class F1 for rare classes, and Unclear especially, will be imprecise.
- **Lexical model.** TF-IDF misses sarcasm, implicit stance and long-range negation, and can latch onto topic words. The codebook's Unclear class absorbs some of this, but not all.
- **Truncation.** About 49 source comments look cut off at the platform's length limit.
- **Redaction.** The model sees placeholders such as `[NAME]` and `[EMAIL]`; organisations named in comments may have been removed.
- **Not sentiment.** Do not read Support as "positive feeling" or Oppose as "negative feeling".

## Ethical and privacy notes

- **Storage:** the model file embeds vocabulary from private comments. It is kept out of git and must not be shared with third parties (MyGov condition 5).
- **Publication:** aggregate figures only, with MyGov/NIC attribution and no implied government endorsement.
- **Changes:** any change of scope, such as releasing the model or using it on new data, needs MyGov's prior written approval.
