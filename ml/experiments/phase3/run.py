"""Run Phase 3 experiments for ONE task into a new folder outside Git.

    python -m ml.experiments.phase3.run --task vast --experiments baselines classical embeddings zeroshot \
        --zs-sample 600 --out M:/dataset/phase3_runs/vast_v1

A run folder is write-once; --resume continues an interrupted run, skipping models whose results exist.
Outputs: split_manifest.json, leakage.json, results/<model>.json (+ .pred.json), models/*.joblib, metrics.json.
No text is written: predictions are stored against record ids.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

import joblib
import numpy as np

from ml.indian_stance.common import utc_now, write_json

from . import data as D
from .leakage import separate, verify
from .metrics import brief, score, subset_scores
from .models import ClassicalModel, EmbeddingModel, Encoder, ZeroShot, embedding_features

FAMILIES = ("baselines", "classical", "embeddings", "zeroshot", "aux")
CLASSICAL = {"tfidf_target_logreg": ("target", "logreg"), "tfidf_text_logreg": ("text", "logreg"),
             "tfidf_pair_logreg": ("pair", "logreg"), "tfidf_text_svm": ("text", "svm"),
             "tfidf_pair_svm": ("pair", "svm")}
EMBEDDINGS = {"emb_target": "target", "emb_text": "text", "emb_pair": "pair"}


class Majority:
    def fit(self, rows, labels):
        self.label = Counter(labels).most_common(1)[0][0]
        return self

    def predict(self, rows):
        return [self.label] * len(rows)


def load_task(args) -> D.TaskData:
    if args.task == "vast":
        return D.load_vast(args.external, synthetic_train=args.synthetic_train)
    if args.task in {"semeval", "sentiment"}:
        return D.load_semeval(args.audit, "stance" if args.task == "semeval" else "sentiment")
    if args.task == "xstance":
        return D.load_xstance(args.audit, noncommercial=args.noncommercial)
    if args.task == "canada":
        return D.load_canada()
    raise SystemExit(f"unknown task {args.task}")


def sentiment_aux(train_rows):
    """Predicted sentiment probabilities as extra stance features: out-of-fold on training rows, a model fitted
    on all training rows for evaluation rows. Gold sentiment is never an input at evaluation time."""
    from sklearn.model_selection import StratifiedGroupKFold, cross_val_predict

    state = {}

    def make():
        return ClassicalModel("text", "logreg")

    def extra(rows, fit):
        if fit:
            y = [r.aux for r in rows]
            oof = np.zeros((len(rows), len(D.SENTIMENT_LABELS)), dtype=np.float32)
            cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=D.SEED)
            for tr, te in cv.split(rows, y, [r.group for r in rows]):
                m = make().fit([rows[i] for i in tr], [y[i] for i in tr])
                proba = m.clf.predict_proba(m._x([rows[i] for i in te]))
                for j, lab in enumerate(m.clf.classes_):
                    oof[te, D.SENTIMENT_LABELS.index(lab)] = proba[:, j]
            state["full"] = make().fit(rows, y)
            return oof
        m = state["full"]
        proba = m.clf.predict_proba(m._x(rows))
        out = np.zeros((len(rows), len(D.SENTIMENT_LABELS)), dtype=np.float32)
        for j, lab in enumerate(m.clf.classes_):
            out[:, D.SENTIMENT_LABELS.index(lab)] = proba[:, j]
        return out

    return extra


def registry(task: D.TaskData, families, args, encoder_cache: dict, nli_cache: dict) -> dict:
    reg = {}
    if "baselines" in families:
        reg["majority"] = Majority
    if "classical" in families:
        for name, (mode, kind) in CLASSICAL.items():
            reg[name] = lambda mode=mode, kind=kind: ClassicalModel(mode, kind)
    if "embeddings" in families:
        def enc():
            return encoder_cache.setdefault(args.encoder, Encoder(args.encoder))
        for name, mode in EMBEDDINGS.items():
            reg[name] = lambda mode=mode: EmbeddingModel(enc(), mode)
    if "aux" in families:
        if task.name != "semeval":
            raise SystemExit("aux sentiment features are defined for SemEval only")
        reg["tfidf_pair_logreg_auxsent"] = lambda: ClassicalModel("pair", "logreg", extra=sentiment_aux(task.train))
    if "zeroshot" in families:
        from .models import TASK_HYPOTHESES

        if task.name not in TASK_HYPOTHESES:
            raise SystemExit(f"no zero-shot hypotheses for {task.name}")
        for hs in ("app", "v2"):
            reg[f"zeroshot_{hs}"] = lambda hs=hs: ZeroShot(task.name, hs, nli_cache.get("nli"))
    return reg


def zs_sample(rows, n):
    if not n or n >= len(rows):
        return list(range(len(rows)))
    from sklearn.model_selection import train_test_split

    idx, _ = train_test_split(list(range(len(rows))), train_size=n, random_state=D.SEED,
                              stratify=[r.label for r in rows])
    return sorted(idx)


def subsets(task, train_topics, rows, gold, pred):
    out = {"topic_in_train": subset_scores(
        rows, gold, pred, task.labels, lambda r: "seen_topic" if r.topic in train_topics else "unseen_topic")}
    if any(r.seen for r in rows):
        out["dataset_seen_flag"] = subset_scores(rows, gold, pred, task.labels, lambda r: f"seen?={r.seen}")
    if len({r.language for r in rows}) > 1:
        out["language"] = subset_scores(rows, gold, pred, task.labels, lambda r: r.language)
    return out


def model_bytes(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def run_model(name, factory, task, train, evals, out: Path, sample_idx, nli_cache):
    dev = task.dev
    is_zs = name.startswith("zeroshot")
    y = [r.label for r in train]
    t0 = time.perf_counter()
    model = factory()
    if is_zs and "nli" not in nli_cache:
        nli_cache["nli"] = model.nli
    model.fit(train, y)
    train_s = time.perf_counter() - t0
    rows = [dev[i] for i in sample_idx] if is_zs else dev
    gold = [r.label for r in rows]
    t0 = time.perf_counter()
    pred = model.predict(rows)
    batch_ms = 1000 * (time.perf_counter() - t0) / len(rows)
    # Capture before the single-item timing calls below overwrite the model's per-call state.
    flags = model.review_flags if is_zs else None
    top_prob = [round(max(p.values()), 4) for p in model.last_probs] if is_zs else None
    singles = []
    for r in rows[: (5 if is_zs else 30)]:
        t = time.perf_counter()
        model.predict([r])
        singles.append(1000 * (time.perf_counter() - t))
    res = {"model": name, "train_rows": len(train), "train_seconds": round(train_s, 3),
           "predict_ms_per_item_batch": round(batch_ms, 3), "predict_ms_single_median": round(float(np.median(singles)), 3),
           "eval_rows": len(rows), "evaluated_on": "dev_sample" if len(rows) < len(dev) else "dev",
           "dev": score(gold, pred, task.labels)}
    train_topics = {r.topic for r in train}
    res["subsets"] = subsets(task, train_topics, rows, gold, pred)
    if not is_zs and len(sample_idx) < len(dev):
        res["dev_sample"] = score([gold[i] for i in sample_idx], [pred[i] for i in sample_idx], task.labels)
    if is_zs:
        res["review_flag_rate"] = round(flags / len(rows), 4)
        res["note"] = "review flag = top hypothesis probability < 0.5; reported, not a class"
    for key, ex in evals.items():
        if ex and not is_zs:
            res.setdefault("extra_eval", {})[key] = score([r.label for r in ex], model.predict(ex), task.labels)
    # Saved-model reload check (classical and embedding heads; zero-shot has no fitted weights).
    if isinstance(model, (ClassicalModel, Majority)) and getattr(model, "extra", None) is None:
        path = out / "models" / f"{name}.joblib"
        path.parent.mkdir(exist_ok=True)
        joblib.dump(model, path, compress=3)
        res["model_bytes"] = model_bytes(path)
        res["reload_identical"] = joblib.load(path).predict(rows) == pred
    elif isinstance(model, EmbeddingModel):
        path = out / "models" / f"{name}.joblib"
        path.parent.mkdir(exist_ok=True)
        joblib.dump(model.clf, path, compress=3)
        res["model_bytes"] = model_bytes(path)
        res["encoder"] = model.enc.name
        res["reload_identical"] = joblib.load(path).predict(embedding_features(model.enc, rows, model.mode)).tolist() == pred
    else:
        res["reload_identical"] = None
    write_json(out / "results" / f"{name}.json", res)
    write_json(out / "results" / f"{name}.pred.json",
               {"uids": [r.uid for r in rows], "pred": pred, **({"top_prob": top_prob} if is_zs else {})})
    print(f"  {name:28s} {brief(res['dev'])}  train {train_s:.1f}s", flush=True)
    return res


def cross_validate(name, factory, rows, labels, k, nli_cache):
    """Pooled out-of-fold predictions over train+dev, grouped by source record (small tasks only)."""
    from sklearn.model_selection import StratifiedGroupKFold

    pred = [None] * len(rows)
    if name.startswith("zeroshot"):
        m = factory()
        nli_cache.setdefault("nli", m.nli)
        pred = m.predict(rows)
    else:
        cv = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=D.SEED)
        for tr, te in cv.split(rows, [r.label for r in rows], [r.group for r in rows]):
            tr_rows, te_rows = [rows[i] for i in tr], [rows[i] for i in te]
            verify(tr_rows, te_rows)
            for i, p in zip(te, factory().fit(tr_rows, [r.label for r in tr_rows]).predict(te_rows)):
                pred[i] = p
    return score([r.label for r in rows], pred, labels)


def loto(name, factory, task: D.TaskData):
    per, gold_all, pred_all = {}, [], []
    for target, (tr, te) in D.leave_one_target_out(task).items():
        tr, _ = separate(tr, te)
        pred = factory().fit(tr, [r.label for r in tr]).predict(te)
        per[target] = score([r.label for r in te], pred, task.labels, bootstrap=0)
        gold_all += [r.label for r in te]
        pred_all += pred
    return {"pooled": score(gold_all, pred_all, task.labels), "per_target": per}


def manifest(task, train, leak) -> dict:
    def h(rows):
        return hashlib.sha256("\n".join(sorted(r.uid for r in rows)).encode()).hexdigest()

    return {"task": task.name, "labels": task.labels, "created": utc_now(), "notes": task.notes,
            "train_rows": len(train), "dev_rows": len(task.dev),
            "train_counts": dict(Counter(r.label for r in train)), "dev_counts": dict(Counter(r.label for r in task.dev)),
            "extra_eval_rows": {k: len(v) for k, v in task.extra_eval.items()},
            "extra_eval_counts": {k: dict(Counter(r.label for r in v)) for k, v in task.extra_eval.items()},
            "train_topics": len({r.topic for r in train}), "dev_topics": len({r.topic for r in task.dev}),
            "dev_topics_in_train": len({r.topic for r in task.dev} & {r.topic for r in train}),
            "train_uid_sha256": h(train), "dev_uid_sha256": h(task.dev), "leakage": leak, "dev_uids": [r.uid for r in task.dev]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", required=True, choices=["vast", "semeval", "sentiment", "xstance", "canada"])
    ap.add_argument("--experiments", nargs="+", choices=FAMILIES, default=["baselines", "classical"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--resume", action="store_true", help="continue an interrupted run in the same folder")
    ap.add_argument("--external", type=Path, default=D.EXTERNAL_ROOT)
    ap.add_argument("--audit", type=Path, default=D.AUDIT_ROOT)
    ap.add_argument("--encoder", default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    ap.add_argument("--zs-sample", type=int, default=0, help="stratified dev sample size for zero-shot (0 = all)")
    ap.add_argument("--synthetic-train", action="store_true", help="VAST ablation: add type_idx 4 rows to training")
    ap.add_argument("--noncommercial", action="store_true", help="confirm non-commercial research use (X-Stance)")
    ap.add_argument("--cv", type=int, default=0, help="also report grouped k-fold CV over train+dev (small tasks)")
    ap.add_argument("--loto", action="store_true", help="also report leave-one-target-out (SemEval)")
    args = ap.parse_args(argv)

    out = args.out
    if out.exists() and not args.resume:
        raise SystemExit(f"{out} exists; outputs are write-once (use a new folder, or --resume)")
    (out / "results").mkdir(parents=True, exist_ok=True)

    task = load_task(args)
    evals = dict(task.extra_eval)
    train, leak = separate(task.train, task.dev + [r for v in evals.values() for r in v])
    verify(train, task.dev)
    if not (out / "split_manifest.json").exists():
        write_json(out / "split_manifest.json", manifest(task, train, leak))
    else:
        old = json.loads((out / "split_manifest.json").read_text(encoding="utf-8"))
        if old["dev_uids"] != [r.uid for r in task.dev] or old["train_rows"] != len(train):
            raise SystemExit("resume refused: the split differs from the one recorded in this folder")
    print(f"{task.name}: train {len(train)} (leakage removed {leak['exact_text']}+{leak['shared_group']}+"
          f"{leak['near_duplicate']}), dev {len(task.dev)}", flush=True)

    sample_idx = zs_sample(task.dev, args.zs_sample)
    encoder_cache, nli_cache = {}, {}
    reg = registry(task, args.experiments, args, encoder_cache, nli_cache)
    results = {}
    for name, factory in reg.items():
        path = out / "results" / f"{name}.json"
        if path.exists():
            results[name] = json.loads(path.read_text(encoding="utf-8"))
            print(f"  {name:28s} (resumed) {brief(results[name]['dev'])}", flush=True)
            continue
        results[name] = run_model(name, factory, task, train, evals, out, sample_idx, nli_cache)

    extra = {}
    if args.cv:
        pool = task.train + task.dev
        cv_res = {}
        for name, factory in reg.items():
            p = out / "results" / f"{name}.cv{args.cv}.json"
            if not p.exists():
                write_json(p, cross_validate(name, factory, pool, task.labels, args.cv, nli_cache))
            cv_res[name] = json.loads(p.read_text(encoding="utf-8"))
            print(f"  cv{args.cv} {name:24s} {brief(cv_res[name])}", flush=True)
        extra[f"cv{args.cv}"] = cv_res
    if args.loto:
        lres = {}
        for name, factory in reg.items():
            if name.startswith(("zeroshot", "tfidf_target", "emb_target")):
                continue  # target-only cannot transfer to an unseen target; zero-shot is costly on the full pool
            p = out / "results" / f"{name}.loto.json"
            if not p.exists():
                write_json(p, loto(name, factory, task))
            lres[name] = json.loads(p.read_text(encoding="utf-8"))
            print(f"  loto {name:24s} {brief(lres[name]['pooled'])}", flush=True)
        extra["leave_one_target_out"] = lres

    import psutil

    info = psutil.Process().memory_info()
    final = {"task": task.name, "labels": task.labels, "finished": utc_now(), "python": sys.version.split()[0],
             "peak_working_set_gb": round(getattr(info, "peak_wset", info.rss) / 2**30, 3),
             "zs_sample_rows": len(sample_idx), "results": results, **extra}
    name = "metrics.json" if not (out / "metrics.json").exists() else f"metrics.{int(time.time())}.json"
    write_json(out / name, final)
    print(f"wrote {out / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
