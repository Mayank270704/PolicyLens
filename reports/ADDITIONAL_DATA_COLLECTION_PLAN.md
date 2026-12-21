# Additional data collection plan

What Indian data is left to annotate, what has been prepared, and where genuine Oppose and Unclear examples can come from.
Counts were verified on 2026-12-20; the aggregate record is [indian_stance_sampling_v1.json](indian_stance_sampling_v1.json).

**Result:** 242 MyGov comments remain, as expected. They are worth annotating, mainly as an independent evaluation set, but they will probably
add only about one Oppose example. **Other consultations are needed.**

## MyGov inventory

| Stage | Count |
|---|---:|
| Submissions displayed on the consultation page | 1,132 |
| Saved locally (unique comments) | 550 |
| Never saved (pages 55 onward) | 582 |
| After merging identical texts: annotation pool | 541 |
| Pilot items, excluded | 49 |
| Used in the 250-item sprint | 250 |
| **Remaining** | **242** |
| – near-copies of a comment already used | 2 |
| – repeats within the remainder | 2 |
| **Independent and available** | **238** |

**The 242 remaining:**
- **Script:** all Latin. Every Devanagari, mixed and other-script item went into the sprint or the pilot.
- **Length:** short 81, medium 80, long 81.
- **Condition:** 23 may be cut off, 10 have an attachment, and 13 have automatic privacy hits (8 need manual review).
- **Steward review:** 41 have approved text and 201 have none. The 41 come from the review whose pace is in question
  ([audit](INDIAN_STANCE_DATASET_AUDIT.md)).
- **Topics:** one consultation only. No other consultation's comments are stored locally.

## What has been prepared

`data/annotations/indian/mygov_next_v1/` (private, ignored by Git) holds two separate sets of blank sheets for annotators A and B. They contain
metadata only: no text, no labels and no model output.

| Set | Items | Selection | Use |
|---|---:|---|---|
| **Evaluation** | 120 | Proportional random sample by length and flags, drawn first, without looking at any label | Measuring models only; never for training |
| **Enrichment** | 60 | From the rest: 3 with an earlier Oppose or Unclear label, then long or possibly cut-off comments, then 17 at random | Training only; its class shares mean nothing |
| Left over | 58 | – | Reserve |

- The sets share no item or near-copy with each other, the sprint or the pilot. The seed is 20261220, and the same command gives the same selection.
- The enrichment rules are guesses to be tested. One Oppose and four Unclear labels are too few to show what predicts them.
- Earlier labels only raise an item's priority. They are not used as answers. Annotators must not see `selection_log.csv`, which gives the reasons.
- The evaluation set represents the *remaining Latin-script* comments. It contains no Hindi-script comments, so it cannot measure performance on them.

```
$S = "$env:LOCALAPPDATA\PolicyLens\steward_review"
python -m ml.indian_stance.stance_sampling select --steward-export "$S\mygov_main_01_review_v3\steward_redactions.csv" "$S\mygov_sprint_191_review_v1\steward_redactions.csv" --hint-sheet data/annotations/indian/mygov_main_01_A_v1/annotator_A_main_01_prefilled.csv --out-dir data/annotations/indian/mygov_next_v2
```

## Other local datasets

| Dataset | Contents | Possible use | Stance labels? |
|---|---|---|---|
| Indian politics tweets | 50,000 tweets by 35,109 authors, October 2022 – March 2023. A leakage-checked plan for 1,500 exists; none are labelled | After rights are cleared: a separate tweet-stance experiment, with a named target for each tweet | No. Party, politician or sentiment is not stance on a policy |
| Civis documents | 170 policy or consultation documents with summaries (4 documents are empty) | Background for a comment; finding consultations to collect | No. These are policies, not public opinions |
| Lok Sabha Q&A | 150,808 questions with answers, 2015–2026, 71 ministries | Background and retrieval | No. A question does not state support or opposition |

The project's rights record marks tweets and Civis as **blocked** and Lok Sabha as **not cleared**
([rights report](INDIAN_DATA_PROVENANCE_AND_RIGHTS.md)). No MyGov-like second source of citizen comments exists locally.

## Getting genuine Oppose and Unclear examples

Targets for the first usable four-class set, counted after two annotators and adjudication:

| | Evaluation set | Training set |
|---|---|---|
| Per class | At least 30, preferably 50 | At least 50, preferably 100 |
| Selection | Random within each consultation | May be targeted |
| Consultations | At least 3, one of them held out completely | At least 3 |

1. **Choose disputed consultations.** Pick two to four where public opposition was reported, before reading any comments. Avoid choosing by
   government, party or outcome, and write the reason down.
2. **Get permission first.** MyGov's permission covers the 2016 licence consultation only. Another consultation needs prior written
   approval. The 582 unsaved comments belong to the permitted consultation, but collecting them is a new download to agree on.
3. **Draw the evaluation sample first**, at random, and lock it.
4. **Then enrich the training pool.** Use simple, documented cues, such as words for rejection or withdrawal in English, Hindi and Romanised Hindi, or an
   Oppose label from the first annotator. Run this locally and report only counts.
5. **Annotate blind.** Annotators should not know which set a comment came from or why it was chosen.
6. **Keep the first label round small** (about 100 per consultation), then check how many Oppose and Unclear examples it brought before continuing.
7. **Use natural proportions when reporting.** Never report the enriched set's class shares as public opinion.

At a 10% Oppose rate, 300 random comments would give about 30 Oppose examples; at this consultation's 0.4%, about 7,500 would be needed. That is
why the choice of consultation matters more than the amount of data.
