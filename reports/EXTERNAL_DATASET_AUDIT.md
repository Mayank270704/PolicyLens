# External dataset audit

Audit of three third-party stance datasets on 2026-12-20, output version `external_audit_v1`. All figures were computed
from the files by `python -m ml.external_datasets.audit`. The full statistics are in
[external_dataset_audit_stats.json](external_dataset_audit_stats.json), which contains aggregates only. Nothing was trained.

**Verdict: PARTIAL.** Ingestion and checking work for all three datasets (75,686 records, none invalid). Support and Oppose
examples are ready for local research experiments. No dataset provides Neutral or Unclear examples, and some rights
questions are open. Details are in [DATASET_TRAINING_READINESS.md](DATASET_TRAINING_READINESS.md).

## Findings that matter most

1. **The earlier reported counts are correct.** Every total, class count and language count matches.
2. **X-Stance's official splits share some records.** 12 test and 32 validation records repeat a training comment on the same question;
   89 more test and 125 more validation records are near-copies. The 556 training records involved are marked excluded; the
   official test and validation sets are unchanged.
3. **X-Stance authors appear on both sides.** 2,540 authors are in both train and test, covering 9,180 of 17,705 test
   records. The "new comments" test sets are free of this: none of their authors is in train or validation.
4. **SemEval's splits are clean, with a small exception.** There are no exact repeats across splits; 7 test and 1 trial tweet have a near-copy in
   training (13 training records excluded).
5. **Hinglish has no official split**, no label definitions and no statement about rights to the tweet text.
6. **NONE does not mean Neutral.** See [DATASET_LABEL_COMPATIBILITY.md](DATASET_LABEL_COMPATIBILITY.md).

## Verified counts

| | SemEval-2016 | Hinglish | X-Stance |
|---|---:|---:|---:|
| Records | 4,870 | 3,545 | 67,271 |
| Valid / invalid | 4,870 / 0 | 3,545 / 0 | 67,271 / 0 |
| Unique source ids | 4,870 | 3,545 | 67,271 |
| FAVOR | 1,205 | 964 | 34,001 |
| AGAINST | 2,409 | 647 | 33,270 |
| NONE | 1,256 | 1,934 | – |
| Largest class | 49.5% | 54.6% | 50.5% |
| Largest : smallest class | 2.0 | 3.0 | 1.02 |
| Targets | 6 | 1 | 194 |
| Median length, words (maximum) | 18 (32) | 20 (36) | 21 (91) |
| Records with a negation word | 1,435 | 1,034 | 28,081 |

The negation row counts matches in fixed word lists, so it is approximate.

**Official splits**

| Dataset | Split | Records | FAVOR | AGAINST | NONE |
|---|---|---:|---:|---:|---:|
| SemEval | train | 2,814 | 731 | 1,342 | 741 |
| SemEval | trial | 100 | 22 | 53 | 25 |
| SemEval | test A (same targets as train) | 1,249 | 304 | 715 | 230 |
| SemEval | test B (Donald Trump, not in train) | 707 | 148 | 299 | 260 |
| X-Stance | train | 45,640 | 22,879 | 22,761 | – |
| X-Stance | validation | 3,926 | 1,959 | 1,967 | – |
| X-Stance | test | 17,705 | 9,163 | 8,542 | – |

X-Stance languages are German 48,612, French 17,213 and Italian 1,446. Italian occurs only in the test split. In X-Stance, 34 of the 194 questions occur only in test, by design.

**Missing information** (null in the prepared records): SemEval has no language or topic field. Hinglish has no split, topic, sentiment or author.
X-Stance has no sentiment. No record lacks text, a target or a stance label.

## Duplicates and conflicting labels

| | SemEval-2016 | Hinglish | X-Stance |
|---|---:|---:|---:|
| Groups with the same normalised text | 0 | 2 | 2,442 |
| Records in them | 0 | 4 | 5,396 |
| Groups with the same text and target | 0 | 2 | 2,379 |
| of which have different labels | 0 | 1 | 51 |
| Near-copy groups on the same target (Jaccard ≥ 0.8) | 44 | 25 | 2,691 |
| of which have different labels | 5 | 5 | 96 |

In X-Stance, different labels on the same comment are not necessarily errors: each label is that candidate's own answer. The three
datasets share no texts with each other. That comparison used hashes in memory; the datasets were not combined.

## Overlap between official splits

| Pair | Confirmed: same text and target | Suspicious: near-copy only | Suspicious: shared authors |
|---|---|---|---|
| SemEval train – trial | 0 | 3 train, 1 trial | no author data |
| SemEval train – test A | 0 | 10 train, 7 test | no author data |
| SemEval train – test B | 0 | 0 | no author data |
| X-Stance train – validation | 52 train, 32 validation | 318 train, 125 validation | 0 |
| X-Stance train – test | 18 train, 12 test | 185 train, 89 test | 2,540 authors; 9,180 test records |
| X-Stance validation – test | 1 and 1 | 6 and 6 | 274 authors; 992 test records |

No identifier occurs in two splits. A near-copy is not proof of leakage: short comments can be alike by chance.

## Other quality findings

- **SemEval encoding.** `trainingdata-all-annotations.txt` is not valid UTF-8. It is read as Windows-1252. Two tweets
  contain damaged characters that cannot be restored, and both are marked for review. The other files are plain ASCII.
- **Hinglish identifiers.** Five were turned into forms like `8.1E+17` before publication. They are unique and kept
  exactly; the original digits are lost, so those tweets cannot be looked up.
- **Hinglish text.** It is almost entirely in Latin letters: only one tweet contains Devanagari. In 10 tweets the word-by-word language
  file differs slightly from the text. The tweet ids date the corpus to 8 November – 26 December 2016.
- **Hinglish file format.** The label file has no blank lines, contrary to the README. The parser accepts both forms.
- **X-Stance integrity.** All 194 questions exist in all four languages, every comment refers to a known question, and
  every label agrees with its numerical score.
- **Personal data.** Mentions occur in 2,043 SemEval and 1,037 Hinglish tweets. Patterns resembling an email address occur in 3 and 1, and
  resembling a phone number in 0 and 2. Mask these before training.

## Rights

| Dataset | What the source says | Treated as |
|---|---|---|
| SemEval-2016 | Free for research; do not redistribute; commercial use and third-party upload need permission (National Research Council Canada terms page) | Local research only |
| Hinglish | Repository is GPL-3.0; neither README nor paper states rights to the tweet text | Local research only; **unresolved** |
| X-Stance | CC BY-NC 4.0, © www.smartvote.ch | Local, non-commercial, with attribution |

This is a reading of the published terms, not legal advice. Combining the datasets in one training set is recorded as unresolved and
was not done. Setting Hinglish to `inspection_only` in the
[configuration](../configs/external_datasets/audit_v1.json) withholds its text and blocks its use.

**Original Indian datasets** (existence check only): the default source folder `dataset/indian` is absent and
`POLICYLENS_INDIAN_SOURCE_ROOT` is not set. No MyGov text or annotation sheet was opened.

## Reproduce

```
python -m ml.external_datasets.audit --version external_audit_v1_rerun
python -m ml.external_datasets.audit --verify
python -m pytest tests/unit/test_external_datasets.py -q
```

`--verify` recomputed every output and found them identical to the stored version. SHA-256 hashes of all source files were the same
before and after. Prepared records are in `<workspace>/dataset/processed_external/external_audit_v1/`, outside Git. Usage is
described in the [guide](../docs/EXTERNAL_DATASET_GUIDE.md).

## Files

New:
- `ml/external_datasets/` (15 modules)
- `configs/external_datasets/audit_v1.json`
- `tests/unit/test_external_datasets.py`
- `docs/EXTERNAL_DATASET_GUIDE.md`
- `reports/`: this file, `DATASET_LABEL_COMPATIBILITY.md`, `DATASET_TRAINING_READINESS.md`,
  `ML_IMPROVEMENT_PROGRESS.md`, `external_dataset_audit_stats.json`

Modified: no existing file.

Tests: 42 new tests pass, and the full suite passes (907 passed, 0 failed, including the new ones).
