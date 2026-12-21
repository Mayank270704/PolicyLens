"""Load time, prediction time and peak memory of one locally cached stance model, on the synthetic codebook examples.

    python -m ml.indian_stance.model_timing --model zeroshot     # or tfidf, muril

One model per process, so that peak memory belongs to it; run nothing else meanwhile. Nothing is downloaded, no
MyGov text is read and no accuracy is computed. `muril` has an untrained classification head: its labels mean
nothing, its speed does. Training speed: `python -m ml.indian_stance.labelling_sprint throughput`."""
from __future__ import annotations

import argparse
import json
import time
from typing import Callable

import pandas as pd

import ml.pipeline  # noqa: F401  (sets USE_TF=0 before transformers is imported)
from ml.indian_stance.annotation_schema import STANCE_LABELS
from ml.indian_stance.labelling_sprint import MURIL_DEFAULTS, MURIL_MODEL, MURIL_REVISION, SYNTHETIC_EXAMPLES


def _zeroshot() -> Callable:
    from ml.indian_stance.labelling_sprint import zero_shot_predictor

    return zero_shot_predictor()


def _tfidf() -> Callable:
    from ml.pipeline.stance import TfidfLogRegProvisionalStanceClassifier

    clf = TfidfLogRegProvisionalStanceClassifier()
    return lambda texts: clf.predict_batch([(t, "", "") for t in texts])


def _muril() -> Callable:
    from transformers import AutoModelForSequenceClassification

    from ml.indian_stance.labelling_sprint import MurilFineTuner

    m = MurilFineTuner(MURIL_MODEL, MURIL_REVISION, **MURIL_DEFAULTS)
    m.model = AutoModelForSequenceClassification.from_pretrained(MURIL_MODEL, num_labels=len(STANCE_LABELS), **m._kw())
    m.tokenizer()
    return m.predict


LOADERS = {"zeroshot": _zeroshot, "tfidf": _tfidf, "muril": _muril}


def measure(load: Callable[[], Callable], texts: list[str], singles: int = 20) -> dict:
    import psutil

    if not texts or singles < 1:
        raise ValueError("needs at least one text")
    t0 = time.perf_counter()
    predict = load()
    load_s = time.perf_counter() - t0
    predict(texts[:1])  # warm-up, not counted
    one = []
    for t in (texts * singles)[:singles]:
        t0 = time.perf_counter()
        predict([t])
        one.append(time.perf_counter() - t0)
    t0 = time.perf_counter()
    predict(texts)
    batch_s = time.perf_counter() - t0
    mem = psutil.Process().memory_info()
    one = pd.Series(one) * 1000
    return {"load_seconds": round(load_s, 2), "single_ms_median": round(one.median(), 1), "single_ms_p95": round(one.quantile(0.95), 1),
            "batch_items": len(texts), "batch_ms_per_item": round(1000 * batch_s / len(texts), 1),
            "peak_memory_gb": round(getattr(mem, "peak_wset", mem.rss) / 2**30, 2)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=sorted(LOADERS), required=True)
    ap.add_argument("--n", type=int, default=100, help="texts in the batch measurement")
    a = ap.parse_args(argv)
    ex = pd.read_csv(SYNTHETIC_EXAMPLES, dtype=str, keep_default_na=False).text.tolist()
    texts = (ex * (a.n // len(ex) + 1))[: a.n]
    print(json.dumps({"model": a.model, "median_words": int(pd.Series(texts).str.split().str.len().median()),
                      **measure(LOADERS[a.model], texts)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
