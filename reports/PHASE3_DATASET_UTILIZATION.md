# Phase 3 dataset utilization

Date: 2026-12-21. Counts are aggregates only, and no individual text appears in this report.

Each task is evaluated on its own. Results are never pooled across tasks, because the label meanings differ:

- SemEval NONE is not Neutral.
- VAST neutral is not the PolicyLens Neutral.
- X-Stance is binary.
- Canadian Unclear has no counterpart in any other dataset.

## Matrix

| Dataset | Available | Usable in Phase 3 | Language | Native labels | Target | Applicable task | Permission | Experiment performed | Remaining limitation |
|---|---:|---:|---|---|---|---|---|---|---|
| VAST (Allaway and McKeown 2020) | train 13,477, dev 2,062 | train 9,449, dev 1,362 (primary, type 4 excluded); dev synthetic 672 reported separately | en | pro, con, neutral | yes, `new_topic` (5,015 train topics, 509 dev) | 3-class multi-topic stance | no licence stated in the authors' repository; used locally for research only, not redistributed | Phase3A run; Phase 3 A–C; corrected synthetic-train ablation (+2,305 neutral rows); seen vs unseen topic | without type 4, neutral is 196 train / 25 dev rows. No local test file. No Unclear class |
| SemEval-2016 Task 6, stance | 4,870 | 2,795 audit train candidates. Grouped 80/20 split gives train 2,236 → 2,222 after the near-duplicate gate, dev 559. Trial 100 secondary | en | FAVOR, AGAINST, NONE | yes (5 targets; trial covers 2) | 3-class stance | research use, no redistribution, commercial use needs NRC permission | A–C, sentiment auxiliary, leave-one-target-out | test A/B (1,956) stay locked. Tweets. Only 5 targets |
| SemEval-2016, sentiment | same tweets | same rows as stance | en | POSITIVE, NEGATIVE, NEITHER | no | separate sentiment task, and an auxiliary input to stance | as above | classical and embeddings; aux features for stance | never used as a stance label |
| X-Stance | 67,271 | 42,392 audit train candidates → 42,380 after the gate (3 exact, 9 near-duplicates); valid 3,926 | de, fr (it test only) | FAVOR, AGAINST | yes (question) | binary stance | CC BY-NC 4.0, non-commercial only (`--noncommercial` required) | A–C, author-disjoint | binary results are not four-class accuracy. Validation questions recur from training, so this is not an unseen-topic test. Test (17,705) stays locked |
| Canadian consultation pilot | 250 (175 / 38 / 37) | train 175, val 38; CV5 over 213 | en | Support, Oppose, Neutral, Unclear | policy context and section | 4-class stance | Government of Canada open consultation data; project provenance | A–C, CV5, MuRIL pilot | single annotator, not adjudicated. Oppose has 20 train and 4 val rows. The section is a label shortcut. Test (37) stays locked |
| Canadian historical corpus | 10,043 | 0 | en | `human_label` (neutral 4,212, support 4,154, unclear 913, oppose 764) | no | none | as above | none (provenance check only) | not gold: it agrees with the pilot on only 89 of 213 matched rows (42%). The 600-row "consolidated" files have annotator A equal to B in all rows, and the 400-row file is single-reviewer |
| Hinglish stance | 3,545 | 0 | hi-en code-mixed | FAVOR 964, AGAINST 647, NONE 1,934 | single topic (demonetisation) | none in Phase 3 | GPL-3.0 code repository with no data terms; rights unresolved | none | no split, one topic, permission unresolved. Kept isolated |
| Lok Sabha Q&A | 150,808 | context only | en/hi | none | n/a | retrieval and context | as recorded in Phase 1 | none | no stance labels; none will be fabricated |
| Civis consultations | 170 documents | context only | en | none | n/a | retrieval and context | as recorded | none | no stance labels |
| MyGov GODL sprint | 250 records, 178 stance labels | 0 | en/hi | Support 90, Oppose 1, Neutral 83, Unclear 4 | yes | Indian 4-class (blocked) | private; steward and ethics safeguards | none: not accessed in Phase 3 | 0 independently verified labels. Blocked by human annotation and adjudication |

## Reconciling Phase3A filtering with the Phase 1 audit (train rows)

| Dataset | Raw train | Phase3A keeps | Audit eligible | Both | Phase3A only | Audit only |
|---|---:|---:|---:|---:|---:|---:|
| SemEval | 2,814 | 2,788 | 2,795 | 2,775 | 13 (9 near duplicates of held-out tests, 4 cross-label duplicates) | 20 (the duplicate copies Phase3A drops) |
| X-Stance | 45,640 | 42,614 | 42,392 | 42,317 | 297 (243 near duplicates of held-out, 53 label conflicts, 1 surplus) | 75 |

Phase3A matches held-out text exactly, so it misses near-duplicates (Jaccard ≥ 0.8) that the audit catches. Phase 3 therefore starts from the audit's `train_candidate` rows for SemEval and X-Stance. It also applies a second leakage gate on every run: exact normalised text, shared post, author or source group, and near-duplicates.

VAST is not part of the Phase 1 audit. Phase 3 reproduces Phase3A's VAST filtering exactly (9,449 / 1,362) and adds group (post) and near-duplicate gates, which removed 0 rows.

## Auxiliary training

- SemEval sentiment can be an auxiliary signal for SemEval stance. It is tested as out-of-fold predicted sentiment probabilities appended to the stance features, never as gold input at evaluation time.
- No dataset is merged with another, and no label is remapped into the PolicyLens four-class scheme for training.
