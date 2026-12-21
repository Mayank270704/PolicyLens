"""Evaluation metrics for one task. Never pools tasks."""
from __future__ import annotations

from collections import Counter

import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support

BOOTSTRAP = 1000
SEED = 20261221


def score(gold, pred, labels: list[str], bootstrap: int = BOOTSTRAP) -> dict:
    gold, pred = np.asarray(gold, dtype=object), np.asarray(pred, dtype=object)
    if len(gold) != len(pred) or not len(gold):
        raise ValueError("gold and predictions must be non-empty and the same length")
    p, r, f, n = precision_recall_fscore_support(gold, pred, labels=labels, zero_division=0)
    present = [i for i, k in enumerate(labels) if n[i] > 0]
    out = {
        "n": int(len(gold)),
        "accuracy": float(accuracy_score(gold, pred)),
        # Over every class of the task: a class with no gold support but false positives still scores 0.
        "macro_f1": float(f.mean()),
        "macro_f1_present": float(f[present].mean()) if present else 0.0,
        "weighted_f1": float(f1_score(gold, pred, labels=labels, average="weighted", zero_division=0)),
        "per_class": {k: {"precision": float(p[i]), "recall": float(r[i]), "f1": float(f[i]), "support": int(n[i])}
                      for i, k in enumerate(labels)},
        "confusion_true_by_pred": confusion_matrix(gold, pred, labels=labels).tolist(),
        "pred_counts": {k: int(v) for k, v in Counter(pred.tolist()).items()},
    }
    if bootstrap:
        rng = np.random.default_rng(SEED)
        acc, mf = [], []
        for _ in range(bootstrap):
            i = rng.integers(0, len(gold), len(gold))
            acc.append(accuracy_score(gold[i], pred[i]))
            mf.append(f1_score(gold[i], pred[i], labels=labels, average="macro", zero_division=0))
        out["ci95"] = {"accuracy": [float(np.percentile(acc, 2.5)), float(np.percentile(acc, 97.5))],
                       "macro_f1": [float(np.percentile(mf, 2.5)), float(np.percentile(mf, 97.5))]}
    return out


def subset_scores(rows, gold, pred, labels, key) -> dict:
    """Scores per value of key(row), e.g. seen vs unseen topic. Skips empty subsets."""
    groups: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        groups.setdefault(key(r), []).append(i)
    g, p = np.asarray(gold, dtype=object), np.asarray(pred, dtype=object)
    return {k: score(g[ix], p[ix], labels, bootstrap=200) for k, ix in sorted(groups.items())}


def brief(s: dict) -> str:
    return f"acc {s['accuracy']:.3f}  macroF1 {s['macro_f1']:.3f}  wF1 {s['weighted_f1']:.3f}  n={s['n']}"
