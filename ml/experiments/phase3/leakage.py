"""Train/evaluation separation. Exact text and group overlap fail the run; near-duplicates (token Jaccard >= 0.8,
the Phase 1 rule) are removed from training so the evaluation rows stay fixed."""
from __future__ import annotations

from ml.external_datasets.duplicates import near_pairs
from ml.external_datasets.textnorm import text_key
from ml.indian_stance.common import token_set

from .data import Example

NEAR_THRESHOLD = 0.8


class LeakageError(RuntimeError):
    pass


def separate(train: list[Example], evals: list[Example], near: bool = True) -> tuple[list[Example], dict]:
    """Drop training rows that share normalised text or a group with any evaluation row, or that are near
    duplicates of one. Returns the filtered training rows and aggregate counts."""
    eval_text = {text_key(r.text) for r in evals}
    eval_group = {r.group for r in evals if r.group}
    kept, report = [], {"train_in": len(train), "eval_rows": len(evals), "exact_text": 0, "shared_group": 0,
                        "near_duplicate": 0}
    for r in train:
        if text_key(r.text) in eval_text:
            report["exact_text"] += 1
        elif r.group and r.group in eval_group:
            report["shared_group"] += 1
        else:
            kept.append(r)
    if near and kept:
        items = [(f"t{i}", token_set(text_key(r.text))) for i, r in enumerate(kept)]
        items += [(f"e{i}", token_set(text_key(r.text))) for i, r in enumerate(evals)]
        bad = set()
        for a, b in near_pairs(items, NEAR_THRESHOLD):
            if a[0] != b[0]:
                bad.add(int((a if a[0] == "t" else b)[1:]))
        report["near_duplicate"] = len(bad)
        kept = [r for i, r in enumerate(kept) if i not in bad]
    report["train_out"] = len(kept)
    verify(kept, evals)
    return kept, report


def verify(train: list[Example], evals: list[Example]) -> None:
    """Hard gate, run again right before fitting."""
    if {text_key(r.text) for r in train} & {text_key(r.text) for r in evals}:
        raise LeakageError("normalised text shared between training and evaluation")
    if {r.group for r in train if r.group} & {r.group for r in evals if r.group}:
        raise LeakageError("group (post, author or source record) shared between training and evaluation")
    if {r.uid for r in train} & {r.uid for r in evals}:
        raise LeakageError("record id shared between training and evaluation")
