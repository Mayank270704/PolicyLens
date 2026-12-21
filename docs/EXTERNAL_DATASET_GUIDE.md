# External dataset guide

How to check and prepare the three third-party stance datasets PolicyLens may learn from: SemEval-2016 Task 6,
the Hinglish "Notebandi" corpus and X-Stance. The findings are in
[EXTERNAL_DATASET_AUDIT.md](../reports/EXTERNAL_DATASET_AUDIT.md). This step trains nothing and does not touch the
application or its databases.

## Run it

From the repository root, with the project's normal Python environment (no extra packages):

```
python -m ml.external_datasets.audit            # full audit; writes a new version folder
python -m ml.external_datasets.audit --verify   # recompute and compare with the stored version
```

The audit takes under a minute. Exit code 0 means success, 1 means a dataset was blocked or `--verify` found a difference,
and 2 means a configuration error or an output version that already exists.

| Option | Use |
|---|---|
| `--version NAME` | Output folder name. Default: `config_version` from the configuration. |
| `--stats-out FILE` | Also write the aggregate statistics to a new file, for example under `reports/`. |
| `--dataset NAME` | Audit one dataset (repeatable; needs `--version`). |
| `--input-root`, `--output-root`, `--config` | Override the locations. |

## Where things are

Locations are read in this order: command line, then the environment variables `POLICYLENS_EXTERNAL_DATA_ROOT` and
`POLICYLENS_EXTERNAL_OUTPUT_ROOT`, then [audit_v1.json](../configs/external_datasets/audit_v1.json). Relative paths
start at the folder that contains the repository.

```
<workspace>/
  PolicyLens/                       this repository: code, configuration, aggregate reports only
  dataset/external/                 sources; only ever read
    semeval2016/  hinglish_stance/  xstance/
  dataset/processed_external/
    external_audit_v1/
      manifest.json                 SHA-256 of every input, output, code file and the configuration
      audit_stats.json              aggregates only
      <dataset>/records.jsonl       one canonical record per line, with text
      <dataset>/eligibility.jsonl   record_id, status, reasons
      xstance/questions.jsonl       the 194 questions in German, English, French and Italian
```

Files are found by name at any depth, so the archives can stay as they were unpacked. A missing file, or the same
name found twice, blocks that dataset instead of guessing.

## Rules the pipeline enforces

- The output folder must be outside the repository and outside the source folder.
- An output version is never overwritten. To change anything, use a new version name.
- Source files are hashed before and after the run; a change stops it.
- The statistics are refused if they contain a record's text, an author identifier or anything like a tweet id.
- `rights.processing` in the configuration must be set for each dataset. `inspection_only` withholds all text from the
  output and marks every record `blocked_by_rights`.

Do not commit, upload or share the processed folder: it contains third-party text.

## The canonical record

`null` always means "the source does not say".

| Column | Meaning |
|---|---|
| `record_id` | Unique: `<dataset>:<source id>` |
| `source_dataset`, `source_record_id` | The identifier is the source's exact string, including the five damaged `8.1E+17`-style ones |
| `original_text`, `normalized_text` | As published, and cleaned (below) |
| `language`, `script` | Language as the source annotates it; script detected from the characters. Romanised Hindi is `hi` + `Latn` |
| `target`, `target_id`, `topic` | What the stance is about |
| `original_stance_label`, `mapped_stance_label` | Source label, and `Support` / `Oppose` / null ([why](../reports/DATASET_LABEL_COMPATIBILITY.md)) |
| `original_sentiment_label`, `sentiment_label` | SemEval only; never derived from stance |
| `split` | Official split: `train`, `trial`, `test_a`, `test_b` or `train`, `valid`, `test`. Null for Hinglish |
| `duplicate_group` | Same normalised text. `source_metadata.near_duplicate_group` also covers near-copies about the same target |
| `quality_flags` | Problems found in the record |
| `annotation_provenance`, `usage_restrictions` | Who labelled it; terms of use |
| `source_metadata` | Dataset-specific fields, such as `tweet_id`, `opinion_towards`, `author`, `test_set` |

**Cleaning** decodes HTML entities, applies Unicode NFC, removes control characters and collapses whitespace. It
keeps case, punctuation, emoji, hashtags, mentions, URLs and every word. It does not translate or transliterate. The run
stops a dataset if any negation (not, never, nahi, नहीं, मत, nicht, ne … pas, and so on) would be lost.

## Using the records in an experiment

Join `records.jsonl` and `eligibility.jsonl` on `record_id` and filter on the status:

| Status | Use |
|---|---|
| `train_candidate` | Official training record with no detected overlap, conflict or damage |
| `unsplit_candidate` | Usable, but the dataset has no official split: make one first |
| `surplus_duplicate` | Repeat of a candidate; leave out, or weight deliberately |
| `needs_review` | Same or nearly the same text with different labels, or damaged characters |
| `excluded_overlaps_held_out` | Training record that also appears, exactly or nearly, in a held-out split |
| `reserved_validation`, `reserved_test` | Never train on these |
| `excluded_invalid`, `blocked_by_rights` | Not usable |

Read files with `open(path, encoding="utf-8")` and `json.loads` line by line. Do not load identifiers through a
spreadsheet or let a library turn them into numbers; that is how five of the Hinglish ones were damaged.

## Changing or extending it

- New settings: copy the configuration, give it a new `config_version`, and pass `--config`.
- New dataset: add a parser module with `DATASET`, `REQUIRED`, `OPTIONAL` and `parse()`, list it in `PARSERS` in
  [audit.py](../ml/external_datasets/audit.py), add its label set in [labels.py](../ml/external_datasets/labels.py),
  and add its folder, provenance and rights to the configuration.
- Tests use invented text only: `python -m pytest tests/unit/test_external_datasets.py`.

If a run is killed, a folder named `.<version>.partial-<number>` can remain in the output folder. It is incomplete and
safe to delete.
