"""Model construction, scoring and the needs-review rule, shared by train / evaluate / predict.

needs_review is about MODEL UNCERTAINTY. It is not the stance class "Unclear" (which is a label a human gave
because the comment's position cannot be determined). An Unclear prediction can be confident; a Support
prediction can be uncertain.
"""
from __future__ import annotations

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from ml.indian_stance.preprocess import TOKEN_PATTERN, normalise_for_model


def _tfidf(analyzer: str, ngram_range, params: dict) -> TfidfVectorizer:
    kw = dict(analyzer=analyzer, preprocessor=normalise_for_model, lowercase=False, ngram_range=tuple(ngram_range),
              min_df=params["min_df"], max_features=params.get("max_features"), sublinear_tf=True)
    if analyzer == "word":
        kw["token_pattern"] = TOKEN_PATTERN
    return TfidfVectorizer(**kw)


def build_pipeline(model: dict, params: dict, seed: int) -> Pipeline:
    kind = model["classifier"]["type"]
    if model["features"] == "word":
        feats = _tfidf("word", model["word_ngram_range"], params)
    elif model["features"] == "char":
        feats = _tfidf("char_wb", model["char_ngram_range"], params)
    elif model["features"] == "word_char":
        feats = FeatureUnion([("word", _tfidf("word", model["word_ngram_range"], params)),
                              ("char", _tfidf("char_wb", model["char_ngram_range"], params))])
    else:
        raise ValueError(f"unknown features {model['features']}")
    if kind == "logreg":
        clf = LogisticRegression(C=params["C"], class_weight=params["class_weight"], max_iter=5000, random_state=seed)
    elif kind == "linearsvc":
        clf = LinearSVC(C=params["C"], class_weight=params["class_weight"], max_iter=20000, random_state=seed)
    else:
        raise ValueError(f"unknown classifier {kind}")
    return Pipeline([("features", feats), ("clf", clf)])


def calibrate(pipe: Pipeline, texts, labels, folds: list, method: str) -> CalibratedClassifierCV:
    """Probability calibration with group-aware folds (duplicates never straddle a calibration fold)."""
    return CalibratedClassifierCV(estimator=pipe, method=method, cv=folds).fit(list(texts), list(labels))


def is_calibrated(model) -> bool:
    return isinstance(model, CalibratedClassifierCV)


def class_scores(model, texts) -> tuple[np.ndarray, list[str]]:
    """Per-class scores: calibrated probabilities if calibrated, else raw decision scores (NOT probabilities)."""
    texts = list(texts)
    if is_calibrated(model):
        return model.predict_proba(texts), list(model.classes_)
    s = model.decision_function(texts)
    if s.ndim == 1:  # binary case: sklearn returns one column
        s = np.column_stack([-s, s])
    return s, list(model.classes_)


def top_margin(scores: np.ndarray) -> np.ndarray:
    srt = np.sort(scores, axis=1)
    return srt[:, -1] - srt[:, -2]


def expected_calibration_error(probs: np.ndarray, classes: list[str], y_true, bins: int = 10) -> float:
    """Top-label ECE: |accuracy - mean confidence| averaged over equal-width confidence bins."""
    conf = probs.max(axis=1)
    pred = np.array(classes)[probs.argmax(axis=1)]
    correct = pred == np.asarray(y_true)
    edges = np.linspace(0, 1, bins + 1)
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(correct[m].mean() - conf[m].mean())
    return float(ece)


def review_flags(scores: np.ndarray, policy: dict) -> tuple[np.ndarray, np.ndarray]:
    """Return (needs_review bool array, the score used). Calibrated: top probability below min_probability.
    Uncalibrated: decision margin (top - second) below the threshold fixed on validation data."""
    if policy["basis"] == "calibrated_probability":
        val = scores.max(axis=1)
        return val < policy["min_probability"], val
    val = top_margin(scores)
    return val < policy["margin_threshold"], val
