# Phase 3 model comparison: stance experiments on real research datasets

Date: 2026-12-21. Every number in this report is a **measured** development or cross-validation result unless it is marked as an estimate. Each task is reported on its own, because the label sets differ, and no figure combines tasks. None of these figures measures PolicyLens accuracy on MyGov or other Indian consultation comments. The production classifier is unchanged.

Machine-readable metrics are in `reports/PHASE3_METRICS.json`. Dataset details are in `reports/PHASE3_DATASET_UTILIZATION.md`, and the run log is `reports/PHASE3_EXECUTION_PROGRESS.md`.

## 1. Agents launched

Three read-only subagents ran in parallel in one round. None of them changed files, trained models or read MyGov text.

| Agent | Work done | Key findings used here |
|---|---|---|
| Dataset engineer | Canadian splits and historical corpus; reconciled Phase3A with the Phase 1 audit; VAST schema; Hinglish; licences | The historical labels agree with the pilot on 89/213 rows (42%) and are not gold. Phase3A misses 9 SemEval and 243 X-Stance near-duplicates of held-out text. VAST has no licence file. Removing type 4 leaves 25 neutral rows in dev |
| ML architect | Stance, embedding and MuRIL code; model cache | The app TF-IDF model (`ml/stance_classification/tfidf_logreg.py`, `FIXED_VECTORIZER_PARAMS`) uses `stop_words="english"`, which removes not/no/never/against. App TF-IDF ignores the target. App zero-shot has no semantic Unclear hypothesis, so Unclear is only low confidence. MuRIL uses max_len 128 with the comment only |
| Evaluation engineer | Phase3A leakage and metric review; existing tests | Phase3A unittest passed 4/4. Existing audit and external tests passed 79/79. The Canadian section is a label proxy. Phase3A macro F1 counts zero-support classes and has no weighted F1 or confidence interval. `check_examples.py` is a seen diagnostic |

## 2. Method (identical within each task)

- **Splits.** Each run records the train and dev uid hashes. Phase 3 does not read the official test labels for SemEval A/B, X-Stance or the Canadian test.
- **Leakage gate on every run.** Training rows are dropped if they share normalised text, a group (VAST post, X-Stance author, Canadian source record) or a near-duplicate (Jaccard ≥ 0.8) with any evaluation row. The run then re-checks and fails on any overlap. Removed rows: VAST 0, SemEval 14 near-duplicates, X-Stance 3 exact and 9 near-duplicates, Canada 0.
- **Baselines.** Each task has a majority baseline and a target-only baseline (TF-IDF and embedding).
- **Fixed hyperparameters.** Nothing was tuned on the evaluation rows:
  - LogReg C=1, LinearSVC C=0.5, balanced class weights.
  - TF-IDF uses word 1–2 grams plus char_wb 2–5 grams with no stopword list, so negations stay in.
  - Embeddings: frozen `paraphrase-multilingual-MiniLM-L12-v2` with features [u], [v] or [u, v, |u−v|, u·v], then LogReg.
  - Zero-shot: the cached `mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`. Two hypothesis sets were fixed before evaluation: `app` (the production set) and `v2` (adds a semantic Unclear or None hypothesis and answer-style hypotheses for X-Stance). Low confidence (top probability < 0.5) is reported as a review-flag rate, not as a class.
- **Metrics.** Accuracy; macro F1 over all task classes; weighted F1; per-class precision, recall and support; confusion matrix; bootstrap 95% CI (1,000 resamples).
- **Cost measures.** Train seconds, batch and single-item latency, model size, and a saved-model reload check. Every saved classical and embedding head reloaded with identical predictions.

## 3. Results by task (development set)

### VAST: 3 classes (pro, con, neutral), multi-topic; train 9,449, dev 1,362

The dev set has 670 pro, 667 con and 25 neutral rows.

| Model | Acc | Macro F1 [95% CI] | Wtd F1 | Neutral recall | Seen-topic acc (n=546) | Unseen-topic acc (n=816) |
|---|---:|---|---:|---:|---:|---:|
| Majority | 0.490 | 0.219 | 0.322 | 0.00 | 0.491 | 0.489 |
| Target only (TF-IDF) | 0.510 | 0.364 | 0.509 | 0.12 | **0.647** | 0.419 |
| TF-IDF text, LogReg | 0.548 | 0.364 | 0.536 | 0.00 | 0.553 | 0.545 |
| TF-IDF pair, LogReg | **0.570** | 0.378 [0.360, 0.396] | 0.556 | 0.00 | 0.599 | 0.551 |
| TF-IDF pair, SVM | 0.565 | 0.377 | 0.555 | 0.00 | 0.597 | 0.543 |
| Embedding target only | 0.477 | 0.356 | 0.491 | 0.40 | 0.527 | 0.444 |
| Embedding text | 0.446 | 0.342 | 0.492 | 0.16 | 0.438 | 0.452 |
| **Embedding pair** | 0.552 | **0.403 [0.380, 0.427]** | **0.570** | 0.16 | 0.538 | **0.561** |
| Zero-shot app (n=600 sample) | 0.305 | 0.285 | 0.391 | 1.00 | 0.305 | 0.305 |
| Zero-shot v2 (n=600 sample) | 0.290 | 0.278 | 0.392 | 0.64 | — | — |

- The Phase3A reproduction (`phase3a.py`, unchanged) gave train 9,449 / dev 1,362 with 808 duplicates and 907 conflicting copies removed.
  - Pair: 54.9% accuracy, macro F1 0.368. Text: 53.1% / 0.355. Target: 53.4% / 0.377.
  - 48 s, 0.55 GB peak memory, reload identical.
- **Seen vs unseen topics.** "Seen" means the dev topic string occurs in the Phase 3 training rows. Target-only scores 0.647 on seen topics but 0.419 on unseen ones, which is a topic-prior shortcut. Embedding pair holds up on unseen topics (0.561), and TF-IDF pair loses about 5 points. The dataset's own `seen?` flag gives the same picture.
- **Neutral is effectively unlearnable in the primary setting.** It has 196 train and 25 dev rows. Every classical model has neutral recall 0, and the best neutral F1 is below 0.1. Macro F1 is therefore capped near 0.67 even with perfect pro/con.
- **Zero-shot is a negative result on VAST.** Both hypothesis sets over-predict neutral on long, argumentative posts. The app set predicted neutral for 358 of 600 items and v2 for 357.
  - The model is confidently wrong: only 4.0% (app) and 6.5% (v2) of items fall below the 0.5 review threshold. These rates come from the corrected rerun `vast_zs_v2`, whose predictions are identical.
  - Single-item latency is 1.3–2.7 s on these long posts.
- **Synthetic neutrals (type 4).** See section 6. They do not fix neutral.

### SemEval-2016 stance: 3 classes (FAVOR, AGAINST, NONE); train 2,222, dev 559

The dev set is a fresh grouped 20% hold-out of the audited pool, and NONE is not Neutral.

| Model | Acc | Macro F1 [95% CI] | Wtd F1 | AGAINST recall | Trial-100 acc / mF1 (previously reported) |
|---|---:|---|---:|---:|---|
| Majority | 0.478 | 0.215 | 0.309 | 1.00 | 0.53 / 0.231 |
| Target only | 0.506 | 0.374 | 0.432 | 0.74 | 0.53 / 0.231 |
| TF-IDF text, LogReg | 0.614 | 0.594 | 0.615 | 0.67 | 0.72 / 0.693 |
| TF-IDF pair, LogReg | **0.646** | 0.616 [0.571, 0.659] | 0.641 | 0.77 | 0.74 / 0.701 |
| TF-IDF pair, SVM | 0.642 | 0.613 | 0.637 | 0.77 | 0.73 / 0.695 |
| Embedding text | 0.624 | 0.614 | 0.627 | 0.61 | 0.60 / 0.571 |
| **Embedding pair** | 0.640 | **0.631 [0.589, 0.674]** | **0.643** | 0.64 | 0.66 / 0.613 |
| TF-IDF pair + aux sentiment | 0.635 | 0.602 | 0.630 | 0.77 | 0.72 / 0.683 |
| Zero-shot app | 0.374 | 0.369 | — | 0.13 | — |
| Zero-shot v2 | 0.436 | 0.389 | — | 0.57 | — |

- **Leave one target out (unseen target), pooled over all 5 targets (n=2,795).**
  - Majority macro F1 0.215; TF-IDF text 0.348; TF-IDF pair LogReg 0.264; embedding pair 0.354.
  - Stance knowledge barely transfers across targets in this data, and the target × word crosses hurt on an unseen target.
- **Auxiliary sentiment does not help.** I appended out-of-fold predicted sentiment probabilities to the same TF-IDF pair LogReg.
  - Dev macro F1 fell from 0.616 to 0.602.
  - Leave-one-target-out rose from 0.264 to 0.284, which is still below text-only (0.348).
  - Both changes are within noise, so sentiment is not a useful stance proxy here.
- **Zero-shot review-flag rate:** app 23.4%, v2 15.2% of dev items.

### SemEval-2016 sentiment: a separate task (POSITIVE, NEGATIVE, NEITHER); train 2,222, dev 560

| Model | Acc | Macro F1 [95% CI] | Wtd F1 | NEITHER recall |
|---|---:|---|---:|---:|
| Majority | 0.605 | 0.251 | — | 0.00 |
| TF-IDF text, LogReg | 0.727 | 0.555 | 0.722 | 0.16 |
| **Embedding pair** | **0.746** | **0.646 [0.596, 0.690]** | **0.764** | 0.63 |
| Embedding text | 0.725 | 0.628 | 0.749 | 0.63 |

- Phase3A's sentiment model missed every NEITHER example. The embedding models recover NEITHER (recall 0.63), which the TF-IDF models do not (0.16 or lower).

### X-Stance: binary (FAVOR, AGAINST), de and fr, author-disjoint; train 42,380, dev 3,926

Non-commercial research only (CC BY-NC 4.0). Every validation question also occurs in training (150/150), so this is **not** an unseen-topic test, and binary accuracy cannot be compared with three- or four-class figures.

| Model | Acc = macro F1 [95% CI] | de acc | fr acc | Single-item latency |
|---|---|---:|---:|---:|
| Majority | 0.499 | 0.495 | 0.511 | — |
| Target only | 0.618 | 0.607 | 0.646 | 0.4 ms |
| TF-IDF text, LogReg | 0.709 | 0.710 | 0.704 | 1.0 ms |
| TF-IDF pair, LogReg | 0.736 | 0.734 | 0.740 | 1.7 ms |
| **TF-IDF pair, SVM** | **0.742 [0.729, 0.756]** | 0.741 | 0.744 | 1.6 ms |
| Embedding pair | 0.663 | 0.658 | 0.676 | 21 ms |
| Zero-shot app (n=400) | 0.632 | 0.662 | 0.566 | 753 ms |
| Zero-shot v2, yes/no hypotheses (n=400) | 0.605 | 0.597 | 0.623 | 289 ms |

- On the same 400-row sample, TF-IDF pair SVM scores 0.762.
- Phase3A reported 73.8% here. Phase 3 trains on the audited rows, which exclude near-duplicates of held-out text, and gets 74.2%.

### Canadian pilot: 4 classes (Support, Oppose, Neutral, Unclear); train 175, val 38, single annotator

Val support is 14, 4, 8 and 12 rows respectively. With 38 rows, a 95% CI on macro F1 is about ±0.17, so the grouped 5-fold CV over 213 rows is the more reliable comparison.

| Model | Val acc | Val macro F1 [95% CI] | CV5 acc | CV5 macro F1 [95% CI] | CV5 Oppose recall | CV5 Unclear recall |
|---|---:|---|---:|---|---:|---:|
| Majority | 0.368 | 0.135 | 0.366 | 0.134 | 0.00 | 0.00 |
| Target only (TF-IDF) | 0.579 | 0.571 [0.39, 0.74] | 0.498 | 0.473 [0.404, 0.535] | 0.50 | 0.59 |
| TF-IDF text, LogReg | 0.474 | 0.431 | 0.427 | 0.389 | 0.25 | 0.45 |
| TF-IDF pair, LogReg | 0.632 | 0.557 | 0.516 | 0.459 | 0.29 | 0.67 |
| TF-IDF pair, SVM | 0.605 | 0.553 | 0.521 | 0.437 | 0.12 | 0.68 |
| Embedding text | 0.395 | 0.351 | 0.493 | 0.463 | 0.46 | 0.65 |
| **Embedding pair** | **0.632** | **0.598 [0.41, 0.74]** | **0.540** | **0.493 [0.423, 0.557]** | 0.42 | 0.70 |
| Zero-shot app | 0.500 | 0.379 | 0.399 | 0.310 | 0.04 | 0.29 |
| Zero-shot v2 (semantic Unclear) | 0.421 | 0.304 | 0.376 | 0.245 | 0.21 | 0.06 |
| MuRIL pair fine-tune, 3 epochs (section 5) | 0.368 | 0.135 (all Support) | — | — | — | — |

- **Topic shortcut confirmed.** The target-only model (policy context and section) beats text alone in CV (0.473 vs 0.389) and nearly matches text plus target. Sections are close to single-label in this pilot. The 57.9% target-only figure in Phase3A reflects this proxy, not stance understanding.
- **Zero-shot v2 is worse than the production hypotheses on this data.**
  - Its "supports or agrees" hypothesis absorbs most items: 33/38 predicted Support.
  - The semantic Unclear hypothesis almost never wins (Unclear recall 0.06).
  - The production threshold rule labels 8/38 items Unclear, all with low confidence, for a review-flag rate of 21.1%.
  - The v2 set leaves 55.3% of items below 0.5 confidence. These rates come from the corrected rerun `canada_zs_v2`, whose predictions are identical to the first run.
  - Treat both as negative results. The application's zero-shot setting should not be changed on this evidence.

## 4. Best model per task (dev or CV; not a deployment decision)

| Task | Best (macro F1) | Runner-up | Note |
|---|---|---|---|
| VAST, 3 classes | Embedding pair, 0.403 | TF-IDF pair LogReg, 0.378 (best accuracy 0.570) | CIs overlap. Neutral recall 0.16 or lower everywhere |
| SemEval stance | Embedding pair, 0.631 | TF-IDF pair LogReg, 0.616 | CIs overlap. Unseen target ≈ 0.35 |
| SemEval sentiment | Embedding pair, 0.646 | Embedding text, 0.628 | separate task |
| X-Stance, binary | TF-IDF pair SVM, 0.742 | TF-IDF pair LogReg, 0.736 | seen questions only |
| Canada, 4 classes | Embedding pair, CV5 0.493 | TF-IDF target only, 0.473 | the shortcut baseline is within its CI |

## 5. Transformer feasibility (D)

I ran a bounded pilot by reusing `labelling_sprint.MurilFineTuner` on the pinned, cached `google/muril-base-cased` revision. Settings: comment `[SEP]` target, max_len 128, batch 8, lr 3e-5, frozen word embeddings, balanced weights, and 3 epochs fixed in advance. There was no early stopping, because the 38-row val set cannot be split again.

| Measured | Value |
|---|---|
| Train rows / time | 175 / 542 s (103 s per epoch per 100 rows) |
| Peak working set | 4.39 GB, near the ~5 GB free RAM ceiling |
| Saved model | 960 MB in `M:\dataset\phase3_runs\canada_muril_v1\model` (outside Git); reload identical |
| Inference | 78 ms per item batched, 93 ms single |
| Val result | **Predicted Support for all 38 items**: acc 0.368, macro F1 0.135, the same as majority |

- **This is a negative result.** With 175 single-annotator rows and 3 epochs, the fine-tune did not move off the majority class.
- **Larger runs are not attempted.** At the measured rate, one epoch would take about 38 min on SemEval (2,222 rows), 2.7 h on VAST (9,449, truncated at 128 tokens) and 12 h on X-Stance (42,380). These durations are estimates scaled from the measured rate.
- **Memory leaves no room for a parallel job.** One more full-size run needs an explicit decision, ideally on a CUDA-enabled PyTorch build. That would mean reinstalling torch, which was not done because it needs approval.
- **Unattended command for a longer pilot** (not run):
  `python -B -m ml.experiments.phase3.transformer --task canada --epochs 6 --out M:\dataset\phase3_runs\canada_muril_v2`
  More epochs on 175 rows is unlikely to fix label scarcity. The next valid transformer experiment needs more independently labelled four-class data.

## 6. Synthetic-neutral ablation (VAST)

These are measured on the real dev rows, which contain no type-4 rows. VAST type-4 rows pair a post with a topic borrowed from another pair (`topic_str`), labelled neutral. They are kept out of the primary experiment. This ablation adds them to training only, using the corrected loader.

| Model | Primary: real-dev macro F1 / neutral recall | +synthetic train (11,752 rows, 2,501 neutral): macro F1 / neutral recall | Synthetic-dev neutral acc (668), primary → +synthetic |
|---|---|---|---|
| TF-IDF pair LogReg | 0.378 / 0.00 | 0.388 / 0.08 | 0.000 → 0.253 |
| TF-IDF pair SVM | 0.377 / 0.00 | 0.385 / 0.08 | 0.000 → 0.250 |
| Embedding pair | 0.403 / 0.16 | 0.400 / 0.12 | 0.106 → 0.885 |
| Embedding target only | 0.356 / 0.40 | 0.339 / 0.32 | 0.196 → **0.512** |

- Synthetic neutrals teach the models to detect the synthetic construction (embedding pair 0.885 on synthetic dev). They do **not** improve recall on the 25 real neutral posts, and real-dev macro F1 moves by at most 0.01, which is inside the CIs.
- A target-only model identifies half the synthetic pairs from the topic alone. The borrowed `topic_str` has a different surface form from real `new_topic` strings, so this is an artefact. Synthetic neutrals therefore stay out of the primary experiment.
- `vast_v2` reproduced `vast_v1`'s dev metrics exactly, which confirms deterministic runs.

## 7. Four-class limitations

- The only four-class data available is the Canadian single-annotator pilot: 213 labelled rows, of which Oppose is 24 and Neutral 45. No independent second annotation or adjudication exists. Its best CV5 macro F1 (0.493) is statistically indistinguishable from the target-only shortcut (0.473).
- No external dataset has an Unclear class. VAST neutral, SemEval NONE and X-Stance (binary) cannot be remapped to the PolicyLens Neutral or Unclear without inventing labels, and Phase 3 does not do so.
- Unclear works as a semantic class only where it was annotated (Canada CV5 recall 0.70 with embedding pair). As a zero-shot hypothesis it fails (recall 0.06).
- Oppose recall is the weakest point everywhere four classes exist (CV5 0.12–0.50). On VAST the con recall (0.43–0.48) also trails pro (0.66–0.73).
- MyGov has 0 independently verified labels. Its 178 labels (90/1/83/4) contain a single Oppose, so no Indian four-class claim is possible. Phase 3 did not access MyGov text.

## 8. Conclusions and next step

- **Measured.** No model clears the bar for replacing the production classifier, and none was integrated. On the only four-class data, the best model (embedding pair, CV5 macro F1 0.493) is not separable from a topic-only shortcut (0.473). Unseen-target transfer is weak: SemEval leave-one-target-out ≈ 0.35, and VAST unseen topics 0.56 accuracy with ~0.41 macro F1.
- **Measured.** Two cheap changes help consistently across tasks: keeping negations (no stopword list) and adding target features. Frozen multilingual embedding pairs give the best macro F1 on VAST, SemEval and Canada CV. TF-IDF pair is best on X-Stance and is 10–20× faster.
- **Measured, negative.**
  - The zero-shot v2 hypotheses (semantic Unclear, None, yes/no) and the auxiliary sentiment features did not improve results.
  - Synthetic VAST neutrals did not improve real neutral recall.
  - A 3-epoch MuRIL fine-tune on 175 rows collapsed to the majority class.
- **Next step.** The blocker is labels, not modelling. Complete the independent second annotation and adjudication of the MyGov sprint, as described in `reports/STANCE_TRAINING_READINESS_V2.md`, with enough Oppose and Unclear items. Then re-run this harness unchanged on the adjudicated Indian data, with the embedding pair and TF-IDF pair models as the first candidates. Until then, the application keeps its current zero-shot default and its provisional labelling.
- **Optional, needs approval.** One application defect is worth fixing separately: the provisional TF-IDF model's `stop_words="english"` drops negations (`ml/stance_classification/tfidf_logreg.py`, `FIXED_VECTORIZER_PARAMS`). Phase 3 did not touch it.
