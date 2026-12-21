"""Label compatibility. Only what the source definition supports is mapped; everything else stays null with the
original label kept (reports/DATASET_LABEL_COMPATIBILITY.md)."""
from __future__ import annotations

STANCE_MAP = {"FAVOR": "Support", "AGAINST": "Oppose"}
SENTIMENT_MAP = {"POSITIVE": "Positive", "NEGATIVE": "Negative"}
SOURCE_STANCE = {
    "semeval2016": {"FAVOR", "AGAINST", "NONE"},
    "hinglish_stance": {"FAVOR", "AGAINST", "NONE"},
    "xstance": {"FAVOR", "AGAINST"},
}
SOURCE_SENTIMENT = {"semeval2016": {"POSITIVE", "NEGATIVE", "NEITHER"}}


def map_stance(label: str | None) -> str | None:
    """NONE has no counterpart: it covers PolicyLens's Neutral, Unclear and off-topic exclusions together."""
    return STANCE_MAP.get(label or "")


def map_sentiment(label: str | None) -> str | None:
    """NEITHER ("none of the above") is not declared equal to Neutral."""
    return SENTIMENT_MAP.get(label or "")
