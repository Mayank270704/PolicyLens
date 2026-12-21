# Indian stance dataset audit

Annotator A's 250 labelled MyGov comments on the draft Government Open Data Use License – India (2016), audited on
2026-12-20. Every figure is in [indian_stance_dataset_audit_v1.json](indian_stance_dataset_audit_v1.json), which holds
counts only. The labelled file was read, not changed.

**Result:** the file is complete and well formed, and it matches its source. Its labels are not yet verified:
**0 of 178 stance labels** have a second annotator, so none qualifies for training or evaluation under the project's rules.

## Problems to act on

1. **The steward review may not have happened as intended.** MyGov's permission requires names and other identifiers to be
   removed *before* annotation.
   - In the review that covers 191 of the 250 comments, all 191 approvals were recorded within 43 seconds.
   - In the review that covers the other 59, 95 of 100 approvals came within 2 seconds of the one before.
   - The annotator then flagged 10 comments for privacy. Automatic checks find no email, phone, ID number or link in any
     shown text, so the likely cause is names, which those checks cannot detect.

   Approvals can be copied from an earlier careful review, so this is a question for the steward, not proof of a fault.
   If the texts were not read one by one, the review must be repeated before anyone else sees them.
2. **AI assistance is not recorded.** You reported that some decisions were AI-assisted, but nothing in the file says which.
   All 250 are therefore treated as *unknown*. If comment text was pasted into an outside AI service, check that against MyGov's
   condition "no third-party sharing of raw or re-identifiable data".
3. **Labels changed between rounds.** 59 of these comments had been labelled before, and 23 now have a different decision
   (κ = 0.44). All 3 earlier Oppose labels among them became OFF_TOPIC.
4. **Steward and annotator share one ID.** If that is one person, nobody has independently checked either step.

## Labels

| Stance | Items | Share of 178 stance labels | Share of all 250 |
|---|---:|---:|---:|
| Support | 90 | 50.6% | 36.0% |
| Oppose | 1 | 0.6% | 0.4% |
| Neutral | 83 | 46.6% | 33.2% |
| Unclear | 4 | 2.2% | 1.6% |

| Excluded | Items |
|---|---:|
| OFF_TOPIC | 62 |
| ATTACHMENT_ONLY | 7 |
| NON_SUBSTANTIVE | 2 |
| UNREADABLE | 1 |
| **Total** | **72** |

Always answering "Support" would score 50.6% accuracy and 0.168 macro-F1 on the four classes. Any model must beat both.

**Confidence and review flags**

| Decision | Confidence 2 | Confidence 3 | BORDERLINE | PRIVACY |
|---|---:|---:|---:|---:|
| Support | 22 | 68 | 4 | 1 |
| Oppose | 0 | 1 | 0 | 0 |
| Neutral | 27 | 56 | 6 | 1 |
| Unclear | 4 | 0 | 4 | 0 |
| Excluded | 21 | 51 | 11 | 8 |
| **Total** | **74** | **176** | **25** | **10** |

No item has confidence 1.

**Script:** Latin 235, Devanagari 13, mixed 1, other 1. The file does not record language; Latin script can be English or Romanised Hindi.
8 of the 13 Devanagari comments were excluded as off topic and 1 as non-substantive.

**Concerns and clauses:** the most frequent concern types are formats and access (43), privacy and security (32), and data quality (14).
103 items have none, 72 of them excluded ones. 27 items refer to a clause.

## Checks

| Check | Result |
|---|---|
| Records, unique item IDs | 250, 250 |
| Invalid, missing or unannotated rows | 0 |
| Same items, order and metadata as the original blank sheet | Yes |
| Text hashes match the MyGov source | 250 of 250 |
| Shown text identical to the source / changed by redaction | 235 / 15 |
| Repeated texts, near-duplicates (Jaccard ≥ 0.8), conflicting labels | 0, 0, 0 |
| Items that stand for two identical submissions | 7 |

**File history.** The sheet given to the annotator has changed since it was created: 44 of its rows were filled in. The other
206 decisions exist only in the labelled file, which no manifest covers. The 44 agree in both files. The audit JSON now records the
labelled file's SHA-256.

These checks show that the sheet is well formed. They do not show that a label is *right*.

## Eligibility

| | Items |
|---|---:|
| Valid stance labels | 178 |
| Flagged for review (14 borderline, 2 privacy) | 16 |
| Unflagged, single annotator: provisional only | 162 (85 Support, 1 Oppose, 76 Neutral, 0 Unclear) |
| Labelled by a second annotator | 0 |
| Eligible for training | 0 |
| Eligible for evaluation | 0 |

## Private work lists

These are in `data/annotations/indian/mygov_sprint_250_review_v1/`, which Git ignores. They hold IDs, row numbers and reasons, never text.

| File | Purpose |
|---|---|
| `review_queue.csv` | 51 items: 25 borderline, 23 changed since an earlier label, 10 privacy, 5 in a rare class (some have several reasons) |
| `privacy_queue.csv` | The 10 privacy items |
| `privacy_recheck_sheet.csv` | Blank sheet for the steward tool |
| `annotation_provenance.csv` | Form for annotator A: was each label made alone or with AI help? |

The steps for using them are in [STANCE_TRAINING_READINESS_V2.md](STANCE_TRAINING_READINESS_V2.md).

## Reproduce

In PowerShell, from the repository root:

```
$S = "$env:LOCALAPPDATA\PolicyLens\steward_review"
python -m ml.indian_stance.stance_audit --earlier data/annotations/indian/mygov_main_01_A_v1/annotator_A_main_01_prefilled.csv --steward-workbench "$S\mygov_main_01_review_v3" "$S\mygov_sprint_191_review_v1" --out reports/indian_stance_dataset_audit_v2.json
python -m ml.indian_stance.annotation_review queue --earlier data/annotations/indian/mygov_main_01_A_v1/annotator_A_main_01_prefilled.csv --out-dir data/annotations/indian/mygov_sprint_250_review_v2
python -m ml.indian_stance.validate_annotations data/annotations/indian/mygov_sprint_250_A_v1/mygov_sprint_250_annotator_A_labelled.csv
```

Outputs are never overwritten, so use a new name each time.
