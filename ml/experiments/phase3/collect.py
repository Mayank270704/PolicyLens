"""Collect Phase 3 run folders into one aggregate JSON (no ids, no text) and print a comparison table.

    python -m ml.experiments.phase3.collect --runs M:/dataset/phase3_runs --out reports/PHASE3_METRICS.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ml.indian_stance.common import utc_now, write_json

# Known defects found during Phase 3 (see reports/PHASE3_EXECUTION_PROGRESS.md). Kept, not deleted, and flagged.
VALIDITY = {
    "vast_synth_v1": "INVALID: synthetic (type 4) rows used new_topic instead of topic_str; superseded by vast_synth_v2",
    "vast_v1": "dev metrics valid; extra_eval dev_synthetic_neutral INVALID (same type-4 defect, see vast_v2); "
               "zero-shot review_flag_rate INVALID (overwritten by latency calls, see vast_zs_v2)",
    "canada_v1": "metrics valid; zero-shot review_flag_rate INVALID (see canada_zs_v2)",
}

KEEP = ("n", "accuracy", "macro_f1", "macro_f1_present", "weighted_f1", "per_class", "confusion_true_by_pred",
        "pred_counts", "ci95")


def slim(score: dict) -> dict:
    return {k: score[k] for k in KEEP if k in score}


def slim_subsets(subsets: dict) -> dict:
    return {kind: {k: {m: v[m] for m in ("n", "accuracy", "macro_f1", "weighted_f1", "per_class")}
                   for k, v in groups.items()} for kind, groups in subsets.items()}


def collect(runs: Path) -> dict:
    out = {"generated": utc_now(), "note": "Development or cross-validation metrics on research datasets. Not "
           "PolicyLens accuracy on MyGov comments. Tasks are separate and never pooled.", "runs": {}}
    for run in sorted(p for p in runs.iterdir() if p.is_dir() and "smoke" not in p.name):
        mpath = run / "metrics.json"
        if not mpath.exists():
            continue
        m = json.loads(mpath.read_text(encoding="utf-8"))
        entry = {"task": m.get("task"), "labels": m.get("labels"), "validity": VALIDITY.get(run.name, "valid")}
        man = run / "split_manifest.json"
        if man.exists():
            s = json.loads(man.read_text(encoding="utf-8"))
            entry["split"] = {k: s[k] for k in ("train_rows", "dev_rows", "train_counts", "dev_counts", "extra_eval_rows",
                                                "extra_eval_counts", "train_topics", "dev_topics",
                                                "dev_topics_in_train", "leakage", "notes", "train_uid_sha256",
                                                "dev_uid_sha256") if k in s}
        if "results" in m:
            entry["peak_working_set_gb"] = m.get("peak_working_set_gb")
            entry["models"] = {}
            for name, r in m["results"].items():
                e = {k: r.get(k) for k in ("train_rows", "eval_rows", "evaluated_on", "train_seconds",
                                           "predict_ms_per_item_batch", "predict_ms_single_median", "model_bytes",
                                           "reload_identical", "review_flag_rate", "encoder") if k in r}
                e["dev"] = slim(r["dev"])
                if "dev_sample" in r:
                    e["dev_sample"] = slim(r["dev_sample"])
                e["subsets"] = slim_subsets(r.get("subsets", {}))
                if "extra_eval" in r:
                    e["extra_eval"] = {k: slim(v) for k, v in r["extra_eval"].items()}
                entry["models"][name] = e
            for key in [k for k in m if k.startswith("cv")]:
                entry[key] = {n: slim(v) for n, v in m[key].items()}
            if "leave_one_target_out" in m:
                entry["leave_one_target_out"] = {
                    n: {"pooled": slim(v["pooled"]),
                        "per_target": {t: {k: s[k] for k in ("n", "accuracy", "macro_f1")} for t, s in v["per_target"].items()}}
                    for n, v in m["leave_one_target_out"].items()}
        else:  # transformer pilot or Phase3A-format file
            entry.update({k: v for k, v in m.items() if k not in {"dev"}})
            if "dev" in m:
                entry["dev"] = slim(m["dev"])
        out["runs"][run.name] = entry
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=Path, default=Path("M:/dataset/phase3_runs"))
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    data = collect(args.runs)
    write_json(args.out, data)
    for run, e in data["runs"].items():
        for name, r in e.get("models", {}).items():
            d = r["dev"]
            print(f"{run:18s} {name:28s} n={d['n']:5d} acc {d['accuracy']:.3f} mF1 {d['macro_f1']:.3f} wF1 {d['weighted_f1']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
