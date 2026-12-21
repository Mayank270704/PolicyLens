"""Aggregate statistics only: no function here returns text, an author or a tweet id."""
from __future__ import annotations

import re
from collections import Counter

import numpy as np

from ml.indian_stance.common import EMAIL_RE, MENTION_RE, PHONE_RE, URL_RE

from .schema import COLUMNS, Record, is_valid
from .textnorm import negation_count, words

MAX_NAMED_TARGETS = 20
# Which negation lists describe which records.
_LEXICONS = {"semeval2016": ("en",), "hinglish_stance": ("en", "hi-Latn", "hi-Deva")}
_ENTITY = re.compile(r"&(?:amp|lt|gt|quot|#\d+);")


def _lexicons(r: Record) -> tuple[str, ...]:
    return _LEXICONS.get(r.source_dataset) or ((r.language,) if r.language in ("de", "fr", "it") else ())


def counts(values) -> dict:
    return dict(sorted(Counter("(null)" if v is None else str(v) for v in values).items(), key=lambda kv: (-kv[1], kv[0])))


def _cross(records, a, b) -> dict:
    c = Counter((str(a(r)), str(b(r))) for r in records)
    return {x: {y: c[x, y] for y in sorted({k[1] for k in c}) if c[x, y]} for x in sorted({k[0] for k in c})}


def _describe(values: list[int]) -> dict:
    if not values:
        return {}
    v = np.asarray(values)
    return {"min": int(v.min()), "p05": int(np.percentile(v, 5)), "median": int(np.median(v)),
            "mean": round(float(v.mean()), 2), "p95": int(np.percentile(v, 95)), "max": int(v.max())}


def imbalance(dist: dict) -> dict:
    n = [v for k, v in dist.items() if k != "(null)"]
    return {} if not n else {"majority_share": round(max(n) / sum(n), 4), "majority_to_minority_ratio": round(max(n) / min(n), 3)}


def profile(records: list[Record]) -> dict:
    texts = [r.original_text or "" for r in records]
    rows = [r.to_dict() for r in records]
    stance = counts(r.original_stance_label for r in records)
    per_target = Counter(r.target_id for r in records)
    sizes = list(per_target.values())
    neg = [negation_count(r.original_text or "", _lexicons(r)) for r in records]
    all_words = [words(t) for t in texts]
    target = {"distinct": len(per_target), "records_per_target": _describe(sizes)}
    if len(per_target) <= MAX_NAMED_TARGETS:
        target |= {"counts": counts(r.target_id for r in records),
                   "stance_by_target": _cross(records, lambda r: r.target_id, lambda r: r.original_stance_label)}
    else:
        share = [max(Counter(r.original_stance_label for r in rs).values()) / len(rs) for rs in _by(records, "target_id").values()]
        target["majority_label_share_per_target"] = {k: round(float(f(share)), 4) for k, f in
                                                     (("min", np.min), ("median", np.median), ("max", np.max))}
    out = {
        "total_records": len(records), "valid_records": sum(map(is_valid, records)),
        "invalid_records": sum(not is_valid(r) for r in records),
        "unique_source_ids": len({r.source_record_id for r in records if r.source_record_id}),
        "missing_by_column": {c: sum(row[c] in (None, "") for row in rows) for c in COLUMNS},
        "quality_flags": counts(f for r in records for f in r.quality_flags),
        "stance_labels_original": stance, "stance_labels_mapped": counts(r.mapped_stance_label for r in records),
        "class_imbalance": imbalance(stance),
        "stance_by_split": _cross(records, lambda r: r.split, lambda r: r.original_stance_label),
        "languages": counts(r.language for r in records), "scripts": counts(r.script for r in records),
        "stance_by_language": _cross(records, lambda r: r.language, lambda r: r.original_stance_label),
        "targets": target,
        "text_length_characters": _describe([len(t) for t in texts]), "text_length_words": _describe([len(w) for w in all_words]),
        "texts_of_three_words_or_fewer": sum(len(w) <= 3 for w in all_words),
        "content_signals": {
            "records_with_negation": sum(n > 0 for n in neg),
            "records_with_devanagari": sum(bool(re.search("[\u0900-\u097f]", t)) for t in texts),
            "records_with_url": sum(bool(URL_RE.search(t)) for t in texts),
            "records_with_mention": sum(bool(MENTION_RE.search(t)) for t in texts),
            "records_starting_with_rt": sum(bool(re.match(r"\s*RT\b", t)) for t in texts),
            "records_with_html_entity": sum(bool(_ENTITY.search(t)) for t in texts),
            "records_with_email_pattern": sum(bool(EMAIL_RE.search(t)) for t in texts),
            "records_with_phone_pattern": sum(bool(PHONE_RE.search(t)) for t in texts),
            "records_changed_by_normalization": sum(r.original_text != r.normalized_text for r in records),
        },
    }
    if any(r.original_sentiment_label for r in records):
        out["sentiment_labels_original"] = counts(r.original_sentiment_label for r in records)
        out["sentiment_labels_mapped"] = counts(r.sentiment_label for r in records)
        out["stance_by_sentiment"] = _cross(records, lambda r: r.original_stance_label, lambda r: r.original_sentiment_label)
    if any(r.source_metadata.get("opinion_towards") for r in records):
        out["stance_by_opinion_towards"] = _cross(records, lambda r: r.original_stance_label,
                                                  lambda r: r.source_metadata.get("opinion_towards"))
    if any(r.source_metadata.get("test_set") for r in records):
        tests = [r for r in records if r.source_metadata.get("test_set")]
        out["stance_by_official_test_set"] = _cross(tests, lambda r: r.source_metadata["test_set"], lambda r: r.original_stance_label)
    if any(r.topic for r in records):
        out["topics"] = counts(r.topic for r in records)
    return out


def _by(records, attr) -> dict:
    out: dict = {}
    for r in records:
        out.setdefault(getattr(r, attr), []).append(r)
    return out


class PrivacyError(RuntimeError):
    pass


def assert_aggregate_only(stats, datasets: dict[str, list[Record]], min_chars: int = 12) -> None:
    """Refuses statistics that contain a record's text, an author, or anything that looks like a tweet id."""
    leaves: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                leaves.append(str(k))
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            leaves.append(x)
        elif isinstance(x, int) and abs(x) >= 10**14:
            raise PrivacyError("statistics contain a number that looks like a tweet id")
    walk(stats)
    if any(re.fullmatch(r"\d{15,}", s) or re.fullmatch(r"\d\.\d+E\+\d+", s) for s in leaves):
        raise PrivacyError("statistics contain something that looks like a tweet id")
    blob = "\n".join(s for s in leaves if len(s) >= min_chars)
    short = set(leaves)
    for rs in datasets.values():
        for r in rs:
            if r.source_metadata.get("author") in short and r.source_metadata.get("author"):
                raise PrivacyError("statistics contain an author identifier")
            t = r.original_text or ""
            if len(t) >= min_chars and (t in blob or (r.normalized_text or t) in blob):
                raise PrivacyError(f"statistics contain the text of a {r.source_dataset} record")
