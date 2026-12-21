"""SemEval-2016 Task 6, "all annotations" release: tab-separated files, one per official split, and one id file each.

Quote characters are ordinary text in these files, so rows are split on tabs, not parsed as quoted CSV."""
from __future__ import annotations

from pathlib import Path

from .encoding import lines
from .parsed import ParseError, Parsed
from .schema import Record, finish, flag

DATASET = "semeval2016"
HEADER = ["ID", "Target", "Tweet", "Stance", "Opinion towards", "Sentiment"]
SPLITS = {"train": "trainingdata", "trial": "trialdata", "test_a": "testdata-taskA", "test_b": "testdata-taskB"}
REQUIRED = [f"{stem}{suffix}" for stem in SPLITS.values() for suffix in ("-all-annotations.txt", "-ids.txt")]
OPTIONAL = ["readme.txt"]


def _ids(out: Parsed, path: Path) -> dict[str, str]:
    rows = lines(out.read(path).text)
    if not rows or rows[0].count("\t") != 1:
        raise ParseError(f"{path.name}: expected a two-column tab-separated file with a header")
    ids: dict[str, str] = {}
    for n, line in enumerate(rows[1:], 2):
        parts = line.split("\t")
        if len(parts) != 2 or not all(x.strip() for x in parts):
            out.issue(path.name, n, "malformed id row")
        elif parts[0].strip() in ids:
            out.issue(path.name, n, "internal id repeated")
        else:
            ids[parts[0].strip()] = parts[1].strip()
    return ids


def parse(files: dict[str, Path], provenance: str | None = None, restrictions: str | None = None) -> Parsed:
    out = Parsed(DATASET)
    for split, stem in SPLITS.items():
        path, id_path = files[f"{stem}-all-annotations.txt"], files[f"{stem}-ids.txt"]
        decoded = out.read(path)
        rows = lines(decoded.text)
        if not rows or [c.strip() for c in rows[0].split("\t")] != HEADER:
            raise ParseError(f"{path.name}: header is not {HEADER}")
        tweet_ids = _ids(out, id_path)
        seen: set[str] = set()
        for n, line in enumerate(rows[1:], 2):
            parts = line.split("\t")
            bad = len(parts) != len(HEADER)
            if bad:
                out.issue(path.name, n, f"{len(parts)} fields instead of {len(HEADER)}")
                parts = [parts[0], None, None, None, None, None]
            sid, target, tweet, stance, opinion, sentiment = (x.strip() or None if i != 2 and x else x
                                                              for i, x in enumerate(parts))
            r = Record(record_id=f"{DATASET}:{sid or f'{split}-line{n}'}", source_dataset=DATASET,
                       source_record_id=sid or "", original_text=tweet, target=target, target_id=target,
                       original_stance_label=stance, original_sentiment_label=sentiment, split=split,
                       annotation_provenance=provenance, usage_restrictions=restrictions,
                       source_metadata={"tweet_id": tweet_ids.get(sid or ""), "opinion_towards": opinion,
                                        "source_file": path.name})
            if bad:
                flag(r, "malformed_row")
            elif sentiment is None:
                flag(r, "missing_sentiment_label")
            if decoded.fallback and tweet and not tweet.isascii():
                flag(r, "legacy_encoding_non_ascii")
            if sid and sid not in tweet_ids:
                flag(r, "no_tweet_id")
            seen.add(sid or "")
            out.records.append(r)
        out.alignment[split] = {"annotation_rows": len(rows) - 1, "id_rows": len(tweet_ids),
                                "annotations_without_tweet_id": len(seen - set(tweet_ids)),
                                "tweet_ids_without_annotation": len(set(tweet_ids) - seen),
                                "repeated_tweet_ids": len(tweet_ids) - len(set(tweet_ids.values()))}
    finish(out.records)
    return out
