"""The common record. Missing information is an explicit null, never an invented value."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

from . import labels
from .textnorm import detect_script, negation_count, normalize


@dataclass
class Record:
    record_id: str
    source_dataset: str
    source_record_id: str          # exactly the source's string
    original_text: str | None
    normalized_text: str | None = None
    language: str | None = None
    script: str | None = None
    target: str | None = None
    target_id: str | None = None
    topic: str | None = None
    original_stance_label: str | None = None
    mapped_stance_label: str | None = None
    original_sentiment_label: str | None = None
    sentiment_label: str | None = None
    split: str | None = None
    duplicate_group: str | None = None
    quality_flags: list[str] = field(default_factory=list)
    annotation_provenance: str | None = None
    usage_restrictions: str | None = None
    source_metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


COLUMNS = [f.name for f in fields(Record)]
# Flags that make a record unusable; every other flag is information for review.
INVALID_FLAGS = {"missing_text", "missing_id", "duplicate_id", "missing_stance_label", "unknown_stance_label",
                 "missing_target", "unresolved_target", "malformed_row"}


def flag(r: Record, name: str) -> None:
    if name not in r.quality_flags:
        r.quality_flags.append(name)


def is_valid(r: Record) -> bool:
    return not INVALID_FLAGS & set(r.quality_flags)


def finish(records: list[Record]) -> list[Record]:
    """Derived columns and per-record validation, identical for every dataset."""
    seen: dict[str, Record] = {}
    repeats: dict[str, int] = {}
    for r in records:
        r.normalized_text = normalize(r.original_text) or None
        r.script = detect_script(r.normalized_text or "")
        r.mapped_stance_label = labels.map_stance(r.original_stance_label)
        r.sentiment_label = labels.map_sentiment(r.original_sentiment_label)
        if not r.source_record_id:
            flag(r, "missing_id")
        elif r.source_record_id in seen:
            flag(r, "duplicate_id")
            flag(seen[r.source_record_id], "duplicate_id")
            repeats[r.source_record_id] = repeats.get(r.source_record_id, 1) + 1
            r.record_id = f"{r.record_id}#{repeats[r.source_record_id]}"  # record_id stays unique
        else:
            seen[r.source_record_id] = r
        if not r.normalized_text:
            flag(r, "missing_text")
        elif r.script is None:
            flag(r, "no_letters")
        if not r.original_stance_label:
            flag(r, "missing_stance_label")
        elif r.original_stance_label not in labels.SOURCE_STANCE[r.source_dataset]:
            flag(r, "unknown_stance_label")
        if r.original_sentiment_label is not None and \
                r.original_sentiment_label not in labels.SOURCE_SENTIMENT.get(r.source_dataset, set()):
            flag(r, "unknown_sentiment_label")
        if not r.target:
            flag(r, "missing_target")
        if r.original_text and "\ufffd" in r.original_text:
            flag(r, "replacement_character")
        if r.original_text and negation_count(r.original_text) > negation_count(r.normalized_text or ""):
            flag(r, "negation_lost")  # must never happen; checked by the audit
    return records
