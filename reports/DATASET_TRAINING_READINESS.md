# Dataset training readiness

Whether the external datasets can be used for the next model experiments, and how. Figures are from audit version
`external_audit_v1` (2026-12-20); evidence is in [EXTERNAL_DATASET_AUDIT.md](EXTERNAL_DATASET_AUDIT.md). No model was
trained, so nothing here says that accuracy will improve.

## Verdict: PARTIAL

| Purpose | Status | Reason |
|---|---|---|
| Stance experiments on SemEval-2016 | **PASS** | Official splits, clean after 13 exclusions, research use allowed |
| Stance experiments on X-Stance | **PASS** | Official splits, 556 overlapping training records excluded; non-commercial only |
| Stance experiments on Hinglish | **PARTIAL** | Needs a split; label definitions and tweet-text rights are unresolved |
| One training set from several datasets | **BLOCKED** | Permission to combine is not settled; labels are defined differently |
| PolicyLens's four classes | **BLOCKED** | No external Neutral or Unclear examples |
| Claims about quality on Indian policy comments | **BLOCKED** | Needs a human-labelled Indian test set |

## Records available

| Status | SemEval-2016 | Hinglish | X-Stance |
|---|---:|---:|---:|
| Training candidates | 2,795 | 3,531 (no split yet) | 42,392 |
| – Support | 726 | 960 | 21,304 |
| – Oppose | 1,333 | 646 | 21,088 |
| – NONE, not mapped | 736 | 1,925 | – |
| Needs review | 6 | 13 | 194 |
| Surplus duplicates | 0 | 1 | 2,498 |
| Excluded: overlap with held-out records | 13 | – | 556 |
| Reserved for validation | 100 | – | 3,926 |
| Reserved for test | 1,956 | – | 17,705 |
| **Total** | **4,870** | **3,545** | **67,271** |

X-Stance candidates are 31,623 German and 10,769 French. Each record's status and reason are in `eligibility.jsonl`.

## Recommended use

| Dataset | Good for | Not for |
|---|---|---|
| Hinglish | Closest to PolicyLens in language and subject: Hindi-English tweets about an Indian policy. Fine-tuning or testing Support vs Oppose, once a split exists | Neutral; other policies (it has a single target) |
| X-Stance | Pre-training a model to relate a comment to a policy question, across languages and unseen questions | Hindi or Hinglish quality; three or four classes |
| SemEval-2016 | Established benchmark; testing on an unseen target (test B); showing that stance and sentiment differ | Policy consultation language; Neutral |

## Rules for leakage-safe experiments

1. Train only on `train_candidate` records. Leave the official test sets as they are and report scores on the complete sets.
2. Choose settings on validation data only. Use each test set once per final model. Never tune text cleaning on it.
3. SemEval's trial split has only 100 tweets and two of the targets. For model selection, use cross-validation inside train as well.
4. Keep records with the same `near_duplicate_group` in the same fold.
5. **X-Stance:** report the official test subsets separately (new comments, new questions, new topics; German/French and Italian).
   Also report two checks: the 7,533 test records whose author is not in train or validation, and the test set without the
   102 records that repeat, exactly or nearly, a training or validation comment.
6. **Hinglish:** freeze one split before any modelling, grouped by `near_duplicate_group` and stratified by label. Add a
   second, time-ordered split (train on earlier tweets, test on later ones). Tweet ids encode the time, and the five
   damaged ones still give it to within a few minutes. The published baseline used 10-fold cross-validation, so its
   58.7% accuracy is not comparable with a single split.
7. Report macro-F1 and per-class scores next to the majority-class baseline (Hinglish 54.6%, SemEval 49.5%, X-Stance 50.5%).
   In X-Stance, also compare with each question's majority label: the typical question is 60.5% one-sided.
8. Mask mentions, URLs, emails and phone numbers for training. In SemEval, also remove the `#SemST` tag every tweet carries.
9. Train on one dataset at a time until permission to combine them is settled.

## Still needed

**Human annotation** (nothing here was labelled or guessed by a model):
- Neutral and Unclear examples from Indian policy comments, under codebook v2, with two annotators and adjudication.
- A human-labelled Indian test set, kept apart from training.
- A decision on the 213 records marked for review. They can also simply stay excluded.
- If Hinglish NONE is wanted: re-annotation of its 1,934 records, starting with a sample.

**Decisions by the project owner:**
- Whether using the Hinglish tweets is acceptable without a stated right to the text. Asking its authors would settle the label definitions too.
- Whether the datasets may be combined.
- Whether PolicyLens will stay non-commercial. Any commercial use rules out X-Stance, and SemEval without a licence.

## Next step

Create and freeze the Hinglish split, then run the first single-dataset baselines. Both belong to Phase 2 and were not started.
