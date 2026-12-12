"""Pretrained sentiment (tone) classifier.

Default model: cardiffnlp/twitter-roberta-base-sentiment-latest, a RoBERTa
model pre-trained on ~124M tweets (2018-2021) and fine-tuned on the TweetEval
sentiment benchmark. Three classes: Positive / Neutral / Negative, so calm,
factual comments can be Neutral. Its domain is English tweets, not
consultation comments, so expect errors on long, formal or Hindi/Hinglish
text. Override with POLICYLENS_SENTIMENT_MODEL (any Hugging Face
sequence-classification sentiment model whose id2label names its classes).

Texts get the model card's preprocessing: @mentions -> "@user", links -> "http".

This is tone, NOT stance. Its output is stored in sentiment_predictions and
is never written as, or converted to, a stance label.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import ml.pipeline  # noqa: F401  (sets USE_TF=0 before transformers is imported)

DEFAULT_SENTIMENT_MODEL = "cardiffnlp/twitter-roberta-base-sentiment-latest"
MAX_LENGTH = 256  # tokens; long comments are truncated, keeping peak memory low on CPU

_LABEL_MAP = {
    "positive": "Positive", "pos": "Positive",
    "negative": "Negative", "neg": "Negative",
    "neutral": "Neutral", "neu": "Neutral",
}


_MENTION_RE = re.compile(r"(?<!\w)@\w+")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)


def preprocess(text: str) -> str:
    """Model-card preprocessing for the Twitter RoBERTa models; harmless for others."""
    text = _URL_RE.sub("http", _MENTION_RE.sub("@user", text))
    return text if text.strip() else "."


class SentimentModelUnavailable(RuntimeError):
    pass


@dataclass
class SentimentResult:
    label: str  # SentimentLabel value
    score: float  # softmax probability of `label`


def normalize_label(raw: str) -> str:
    key = raw.strip().lower()
    if key not in _LABEL_MAP:
        raise SentimentModelUnavailable(
            f"Sentiment model label {raw!r} is not a positive/negative/neutral label; "
            "configure a model whose id2label names its classes"
        )
    return _LABEL_MAP[key]


class PretrainedSentimentClassifier:
    def __init__(self, model_name: str | None = None, allow_download: bool = False, batch_size: int = 16):
        self.model_name = model_name or os.environ.get("POLICYLENS_SENTIMENT_MODEL", DEFAULT_SENTIMENT_MODEL)
        self.batch_size = batch_size
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            from transformers.utils import logging as hf_logging

            # e.g. "pooler weights not used" for the Cardiff checkpoint: expected, since the
            # classification head does not use the pooler.
            hf_logging.set_verbosity_error()
        except Exception as e:  # pragma: no cover - environment-specific
            raise SentimentModelUnavailable(f"transformers/torch could not be imported: {e}") from e
        try:
            self._tokenizer = AutoTokenizer.from_pretrained(self.model_name, local_files_only=not allow_download)
            self._model = AutoModelForSequenceClassification.from_pretrained(
                self.model_name, local_files_only=not allow_download
            )
        except Exception as e:
            hint = "" if allow_download else " (not in the local cache; rerun with --allow-download)"
            raise SentimentModelUnavailable(f"Could not load sentiment model {self.model_name}{hint}: {e}") from e
        self._model.eval()
        self._torch = torch
        self.id2label = {int(k): normalize_label(v) for k, v in self._model.config.id2label.items()}
        self.revision = getattr(self._model.config, "_commit_hash", None) or "unknown"

    def predict(self, texts: list[str]) -> list[SentimentResult]:
        out: list[SentimentResult] = []
        torch = self._torch
        for i in range(0, len(texts), self.batch_size):
            batch = [preprocess(t) for t in texts[i : i + self.batch_size]]
            enc = self._tokenizer(batch, truncation=True, max_length=MAX_LENGTH, padding=True, return_tensors="pt")
            with torch.no_grad():
                probs = torch.softmax(self._model(**enc).logits, dim=-1)
            scores, idx = probs.max(dim=-1)
            out.extend(SentimentResult(self.id2label[int(j)], float(s)) for s, j in zip(scores, idx))
        return out

    @property
    def config(self) -> dict:
        return {"labels": self.id2label, "max_length": MAX_LENGTH, "preprocessing": "@user/http (model card)",
                "training_domain": "pretrained (see model card)"}
