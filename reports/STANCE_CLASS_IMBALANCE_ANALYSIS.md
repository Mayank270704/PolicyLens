# Stance class imbalance: evidence and consequences

Based on Annotator A's 250 MyGov labels ([audit](INDIAN_STANCE_DATASET_AUDIT.md), 2026-12-20). The labels come from one annotator
with partly unrecorded AI help, so every explanation below is provisional.

**Result:** the imbalance is extreme, 90 : 1 between Support and Oppose. Support and Neutral make up 97% of the stance labels. Four-class
training or evaluation is not possible with these labels, and the rest of this consultation is unlikely to change that.

## What was observed

| Class | Items | Share of the 250 | 95% interval for the share |
|---|---:|---:|---|
| Support | 90 | 36.0% | 30.0–42.3% |
| Oppose | 1 | 0.4% | 0.01–2.2% |
| Neutral | 83 | 33.2% | 27.4–39.4% |
| Unclear | 4 | 1.6% | 0.4–4.0% |

The intervals treat the items as a random sample and the labels as correct. Neither holds exactly.

## Possible causes

| Cause | Evidence | Assessment |
|---|---|---|
| **Consultation topic** | One consultation, about publishing government data. Many comments suggest formats (43) or raise privacy (32) without a verdict on the licence | Likely, but untestable with a single topic |
| **Source selection** | Only 550 of the 1,132 displayed submissions were ever saved (48.6%). Pages 55 onward are missing | Possible; the other 582 could differ |
| **Sampling strategy** | The sample is proportional by length and flags. All 15 non-Latin comments were included, and 9 of them were excluded (8 off topic, 1 non-substantive) | Not a cause of missing Oppose |
| **Annotation guidelines** | Codebook v2 says criticism is not opposition and a suggestion is not support. That moves critical comments to Neutral | Likely and intended |
| **Exclusion rules** | 62 comments (25%) were excluded as off topic. In the 59 comments labelled twice, all 3 earlier Oppose labels and 8 earlier Neutral labels became OFF_TOPIC | Likely; needs a second opinion |
| **Too few examples** | One Oppose in 250 is compatible with a true share anywhere from 0.01% to 2.2% | Certain limit on what can be concluded |
| **Inconsistent annotation** | 23 of 59 repeated comments changed. Two earlier rounds found more Oppose and Unclear (below) | Likely contributes; size unknown |

**The same consultation, labelled in different rounds**

| Round | Items | Support | Oppose | Neutral | Unclear | Excluded |
|---|---:|---:|---:|---:|---:|---:|
| Pilot, annotator A | 49 | 24 | 3 | 8 | 14 | not recorded |
| Pilot, annotator B | 49 | 29 | 2 | 9 | 9 | not recorded |
| Batch main_01, earlier labels | 100 | 41 | 8 | 45 | 6 | 0 |
| Sprint, annotator A | 250 | 90 | 1 | 83 | 4 | 72 |

The rounds used different comments, people and versions of the rules, so they are not directly comparable. Still, Oppose was 4–8%
before and 0.4% now, and Unclear 6–29% before and 1.6% now. Shifts that large suggest that the rules and how they were applied matter, as well
as public opinion. **Support in this table is not a measure of how the public viewed the licence.**

## What the labels can support

Planning rules used here: at least 30 scored items per class, which gives about ±17 points on a class's recall; and at least 50 training
items per class before fine-tuning. These are conventions, not laws.

| Design, four classes | Possible? | Reason |
|---|---|---|
| Train / validation / test split | **No** | One Oppose example cannot be in three sets. 30 per class in a 15% test set needs 200 per class |
| Stratified cross-validation | **No** | The smallest class allows no folds at all; 5 folds need at least 5 |
| Grouped cross-validation | **No** | Same limit. Grouping itself is easy, as there are no duplicates |
| Leave-one-out | **Misleading** | It would run, but the only Oppose item is never in its own training set |
| Per-class precision, recall and F1 | **No** | Undefined or meaningless for Oppose; far too imprecise for Unclear |
| Four-class macro-F1 | **No** | Half of it would rest on 5 comments |
| Fine-tuning a transformer | **No** | Needs about 63 items in every class |

| Other designs | Possible? | Reason |
|---|---|---|
| Support vs Neutral, 5-fold grouped | By count, yes | 90 and 83 items give about ±10 points per class. The labels are unverified, so this is a rehearsal, not a result. It cannot detect opposition |
| Support vs everything else | Not recommended | It would hide that Oppose and Unclear are untested |

**What not to do:** copy, relabel or generate examples to fill the small classes, or drop the two classes and still report "stance" performance.
Class weights cannot help a class that has one example.

The evaluation tool used to hide the warning about classes with fewer items than folds. It now prints it and puts it in the report.

## Outlook for this consultation

If the sprint's rates hold, labelling all 242 remaining comments would add about **1 Oppose** (95% interval for the rate: 0–5) and
about **4 Unclear** (1–10). Reaching 30 Oppose at 0.4% would take roughly 7,500 comments. The answer is other
consultations, as set out in [ADDITIONAL_DATA_COLLECTION_PLAN.md](ADDITIONAL_DATA_COLLECTION_PLAN.md).
