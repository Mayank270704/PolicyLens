"""Experiment D: CPU feasibility of fine-tuning a cached transformer (MuRIL), then a bounded pilot.

    python -m ml.experiments.phase3.transformer --task canada --epochs 3 --out M:/dataset/phase3_runs/canada_muril_v1

Reuses labelling_sprint.MurilFineTuner (four-class head, frozen word embeddings, balanced class weights) with
the comment and target given as a sentence pair ("comment [SEP] target"). The pilot is limited to the Canadian
task, whose label set matches the tuner's; epochs are fixed in advance because the 38-row development set is
too small to split again for early stopping. The fitted model is saved once (checkpoint) and reloaded for an
identical-prediction check. No download: the pinned MuRIL revision must already be cached.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

import ml.pipeline  # noqa: F401  (USE_TF=0 before transformers)
from ml.indian_stance.common import utc_now, write_json
from ml.indian_stance.labelling_sprint import MURIL_DEFAULTS, MurilFineTuner

from . import data as D
from .leakage import separate, verify
from .metrics import brief, score


def pair_text(r: D.Example) -> str:
    return f"{r.text} [SEP] {r.target}"


def main(argv=None) -> int:
    import psutil

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", choices=["canada"], default="canada")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--max-length", type=int, default=MURIL_DEFAULTS["max_length"])
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out} exists; outputs are write-once")
    args.out.mkdir(parents=True)

    task = D.load_canada()
    train, leak = separate(task.train, task.dev)
    verify(train, task.dev)
    tuner = MurilFineTuner(epochs=args.epochs, max_length=args.max_length)
    t0 = time.perf_counter()
    tuner.fit([pair_text(r) for r in train], [r.label for r in train])
    train_s = time.perf_counter() - t0
    tuner.save(args.out / "model")
    dev_texts = [pair_text(r) for r in task.dev]
    t0 = time.perf_counter()
    pred = tuner.predict(dev_texts)
    batch_ms = 1000 * (time.perf_counter() - t0) / len(dev_texts)
    singles = []
    for t in dev_texts[:10]:
        s = time.perf_counter()
        tuner.predict([t])
        singles.append(1000 * (time.perf_counter() - s))
    reloaded = MurilFineTuner(model_name=str(args.out / "model"), revision=None)
    reloaded.model = __import__("transformers").AutoModelForSequenceClassification.from_pretrained(
        args.out / "model", local_files_only=True)
    res = {"model": "muril_pair_finetune", "task": task.name, "created": utc_now(), "params": tuner.params,
           "train_rows": len(train), "leakage": leak, "train_seconds": round(train_s, 1),
           "seconds_per_epoch_per_100": round(train_s / args.epochs / len(train) * 100, 1),
           "predict_ms_per_item_batch": round(batch_ms, 1), "predict_ms_single_median": round(float(np.median(singles)), 1),
           "model_bytes": sum(p.stat().st_size for p in (args.out / "model").rglob("*") if p.is_file()),
           "reload_identical": reloaded.predict(dev_texts) == pred,
           "peak_working_set_gb": round(getattr(psutil.Process().memory_info(), "peak_wset", 0) / 2**30, 3),
           "dev": score([r.label for r in task.dev], pred, task.labels),
           "early_stopping": "none: epochs fixed a priori (38-row dev cannot be split again)"}
    write_json(args.out / "metrics.json", res)
    write_json(args.out / "pred.json", {"uids": [r.uid for r in task.dev], "pred": pred})
    print(f"muril_pair_finetune {brief(res['dev'])} train {train_s:.0f}s reload={res['reload_identical']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
