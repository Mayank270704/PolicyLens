"""Train Indian stance baselines on ADJUDICATED HUMAN labels; select on validation only.

    python -m ml.indian_stance.train --data <labels from agreement build-labels> --config configs/indian_stance/first_model_v1.json
        (run folder defaults to models/stance/<config_version>.<label-file hash prefix>; --out-dir overrides)
    python -m ml.indian_stance.train --data <labels.csv> --config ... --check-only   # readiness, no fitting

Config options: exclude_annotation_phases (e.g. the old-protocol pilot_50), require_label_manifest (only the unedited
output of `agreement build-labels`), split.group_near_duplicates (near-identical texts share one split).

Refuses: missing/blank labels, sentiment or pseudo labels, non-adjudicated rows, context-only sources,
unjustified multi-source merges, split leakage, too few examples per class, and output folders git could track
(models embed vocabulary from private text). The test split is never passed to a model here; use
ml.indian_stance.evaluate once, after selection is final.
"""
from __future__ import annotations

import argparse
import itertools
import json
import platform
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import f1_score
from sklearn.model_selection import StratifiedGroupKFold

from ml.indian_stance.annotation_schema import STANCE_LABELS
from ml.indian_stance.common import REPO_ROOT, git_commit, new_output_dir, sha256_file, utc_now, write_csv, write_json
from ml.indian_stance.data_loader import LabelValidationError, load_labelled
from ml.indian_stance.evaluate import metrics
from ml.indian_stance.modeling import (build_pipeline, calibrate, class_scores, expected_calibration_error,
                                       review_flags, top_margin)
from ml.indian_stance.preprocess import TOKEN_PATTERN  # noqa: F401  (re-exported; tests and docs refer to it)
from ml.indian_stance.splits import LeakageError, assign_splits, check_leakage

DEFAULTS = {"calibration": {"enabled": False}, "review": {"margin_quantile": 0.2, "min_probability": 0.6},
            "recommended": {"min_per_class_train": 30, "min_per_class_test": 10}}


class TrainingRefused(RuntimeError):
    pass


def grid(model: dict):
    keys = list(model["grid"])
    for values in itertools.product(*(model["grid"][k] for k in keys)):
        yield dict(zip(keys, values))


def macro_f1(y_true, y_pred) -> float:
    return float(f1_score(y_true, y_pred, labels=list(STANCE_LABELS), average="macro", zero_division=0))


def check_private_output(path: Path) -> None:
    from ml.indian_stance.materialize_text import is_gitignored
    p = Path(path).resolve()
    if p.is_relative_to(REPO_ROOT) and not is_gitignored(p):
        raise TrainingRefused(f"{p} is inside the repository but not gitignored; trained models embed vocabulary "
                              "from private comments. Use models/stance/<run_name> (gitignored).")


def check_label_manifest(data: Path, rows: int) -> dict:
    """The label file must be the unedited output of `agreement build-labels` (agreed or adjudicated labels on
    steward-approved text): its sidecar manifest must exist and match the file's hash and row count."""
    data = Path(data)
    man_p = data.with_suffix(".manifest.json")
    if not man_p.is_file():
        raise TrainingRefused(f"{data.name} has no {man_p.name}. This config trains only on label files written by "
                              "`python -m ml.indian_stance.agreement build-labels` from adjudicated, steward-approved "
                              "annotator sheets; a labelled file alone is not evidence of approval")
    man = json.loads(man_p.read_text(encoding="utf-8"))
    if man.get("sha256") != sha256_file(data):
        raise TrainingRefused(f"{data.name} differs from its build-labels manifest (edited after it was built?)")
    if int(man.get("rows", -1)) != rows:
        raise TrainingRefused(f"{data.name} has {rows} rows but its manifest records {man.get('rows')}")
    return {"manifest": man_p.name, "matches_label_file": True, "built_utc": man.get("created_utc")}


def default_out_dir(cfg: dict, data: Path) -> Path:
    """Versioned run folder: models/stance/<config_version>.<first 8 hex of the label file's SHA-256>."""
    return REPO_ROOT / "models" / "stance" / f"{cfg.get('config_version', 'unversioned')}.{sha256_file(data)[:8]}"


def prepare_data(data: Path, cfg: dict, allow_multi_source=False, merge_justification="") -> tuple[pd.DataFrame, dict]:
    """Load, filter, split and leakage-check; return the frame and a sufficiency report. No model is fitted here."""
    seed = int(cfg["seed"])
    df = load_labelled(data, allow_multi_source, merge_justification)
    provenance = check_label_manifest(data, len(df)) if cfg.get("require_label_manifest") else None
    excluded = {}
    phases = list(cfg.get("exclude_annotation_phases") or [])
    if phases:
        if "annotation_phase" not in df.columns:
            raise TrainingRefused("the label file has no annotation_phase column, so excluded phases "
                                  f"{phases} (e.g. the old-protocol pilot) cannot be verified as absent")
        excluded = {p: int((df.annotation_phase == p).sum()) for p in phases}
        df = df[~df.annotation_phase.isin(phases)].reset_index(drop=True)
        if df.empty:
            raise TrainingRefused(f"no labelled rows remain after excluding annotation phases {phases}")
    s = cfg["split"]
    thr = s.get("near_duplicate_jaccard", 0.8)
    df = assign_splits(df, seed, s["test_fraction"], s["val_fraction"], s.get("use_locked_test_column", True),
                       near_dup_threshold=thr if s.get("group_near_duplicates") else None)
    leak = check_leakage(df, near_dup_threshold=thr)
    counts = {sp: df[df.assigned_split == sp].stance.value_counts().reindex(STANCE_LABELS, fill_value=0).astype(int).to_dict()
              for sp in ("train", "val", "test")}
    rec = {**DEFAULTS["recommended"], **cfg.get("recommended", {})}
    floor = int(cfg.get("min_per_class_train", 5))
    blockers = []
    short = {k: v for k, v in counts["train"].items() if v < floor}
    if short:
        blockers.append(f"too few training examples per class (min {floor}): {short}")
    for sp in ("val", "test"):
        if min(counts[sp].values()) == 0:
            blockers.append(f"{'validation' if sp == 'val' else 'test'} split lacks a class: {counts[sp]}")
    warnings = []
    thin_train = {k: v for k, v in counts["train"].items() if v < rec["min_per_class_train"]}
    if thin_train:
        warnings.append(f"fewer than {rec['min_per_class_train']} training examples for {thin_train}: estimates will be "
                        "unstable and calibration is skipped")
    thin_test = {k: v for k, v in counts["test"].items() if v < rec["min_per_class_test"]}
    if thin_test:
        warnings.append(f"fewer than {rec['min_per_class_test']} test examples for {thin_test}: per-class test F1 is "
                        "very imprecise; report it with that caveat")
    overall = df.stance.value_counts().reindex(STANCE_LABELS, fill_value=0).astype(int).to_dict()
    return df, {"rows": int(len(df)), "class_distribution": overall, "excluded_annotation_phases": excluded,
                "leakage_components": int(df.component.nunique()), "label_provenance": provenance,
                "label_counts_by_split": counts, "leakage_check": leak,
                "blockers": blockers, "data_sufficiency_warnings": warnings, "ready_to_train": not blockers}


def run(data: Path, config_path: Path, out_dir: Path, allow_multi_source=False, merge_justification="") -> dict:
    cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    seed = int(cfg["seed"])
    check_private_output(out_dir)
    df, suff = prepare_data(data, cfg, allow_multi_source, merge_justification)
    if suff["blockers"]:
        raise TrainingRefused("; ".join(suff["blockers"]))
    counts = suff["label_counts_by_split"]
    train, val = df[df.assigned_split == "train"], df[df.assigned_split == "val"]

    # 1. model selection on validation macro-F1 (ties keep the earlier, simpler configuration)
    results, best = [], None
    for model in cfg["models"]:
        for params in grid(model):
            pipe = build_pipeline(model, params, seed).fit(train.text, train.stance)
            score = macro_f1(val.stance, pipe.predict(val.text))
            per_source = {src: round(macro_f1(g.stance, pipe.predict(g.text)), 4) for src, g in val.groupby("source")}
            results.append({"model": model["name"], "params": params, "val_macro_f1": round(score, 4),
                            "val_macro_f1_by_source": per_source})
            if best is None or score > best[0]:
                best = (score, model, params, pipe)
    score, model, params, pipe = best

    # 2. calibration only when every class has enough training data; folds keep duplicate groups together
    cal_cfg = {**DEFAULTS["calibration"], **cfg.get("calibration", {})}
    cal_min = int(cal_cfg.get("min_per_class_train", 30))
    calibration = {"applied": False}
    final = pipe
    if not cal_cfg.get("enabled"):
        calibration["reason"] = "disabled in config"
    elif min(counts["train"].values()) < cal_min:
        calibration["reason"] = (f"skipped: smallest training class has {min(counts['train'].values())} examples "
                                 f"(< {cal_min}); probabilities from so few examples would be unreliable")
    else:
        k = int(cal_cfg.get("cv_folds", 3))
        folds = list(StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=seed)
                     .split(train.text, train.stance, groups=train.component))
        final = calibrate(build_pipeline(model, params, seed), train.text, train.stance, folds, cal_cfg.get("method", "sigmoid"))
        calibration = {"applied": True, "method": cal_cfg.get("method", "sigmoid"), "cv_folds": k,
                       "fold_grouping": "StratifiedGroupKFold on leakage components"}

    # 3. validation report of the final (train-only) model + review policy fixed on validation
    val_pred = final.predict(list(val.text))
    val_metrics = metrics(val.stance, val_pred)
    scores, classes = class_scores(final, val.text)
    rev = {**DEFAULTS["review"], **cfg.get("review", {})}
    if calibration["applied"]:
        policy = {"basis": "calibrated_probability", "min_probability": float(rev["min_probability"])}
        calibration["val_expected_calibration_error"] = round(expected_calibration_error(scores, classes, val.stance), 4)
    else:
        q = float(rev["margin_quantile"])
        policy = {"basis": "uncalibrated_decision_margin", "margin_quantile": q,
                  "margin_threshold": float(np.quantile(top_margin(scores), q)),
                  "note": "decision margins are NOT probabilities; no confidence value is reported"}
    flags, _ = review_flags(scores, policy)
    policy["val_flag_rate"] = round(float(flags.mean()), 4)
    policy["val_accuracy_flagged"] = round(float((val_pred[flags] == val.stance.values[flags]).mean()), 4) if flags.any() else None
    policy["val_accuracy_unflagged"] = round(float((val_pred[~flags] == val.stance.values[~flags]).mean()), 4) if (~flags).any() else None

    if cfg.get("refit_on_train_plus_val"):
        tv = df[df.assigned_split != "test"]
        final = build_pipeline(model, params, seed).fit(tv.text, tv.stance) if not calibration["applied"] else calibrate(
            build_pipeline(model, params, seed), tv.text, tv.stance,
            list(StratifiedGroupKFold(n_splits=calibration["cv_folds"], shuffle=True, random_state=seed)
                 .split(tv.text, tv.stance, groups=tv.component)), calibration["method"])

    # 4. persist (write-once folder)
    data_sha = sha256_file(data)
    version = f"{cfg.get('config_version', 'unversioned')}.{model['name']}.{data_sha[:8]}"
    out_dir = new_output_dir(out_dir)
    joblib.dump(final, out_dir / "model.joblib")
    label_mapping = {"labels": list(STANCE_LABELS), "model_classes_order": [str(c) for c in final.classes_]}
    write_json(out_dir / "label_mapping.json", label_mapping)
    write_csv(out_dir / "splits.csv", df[["item_id", "source", "component", "assigned_split"]].to_dict("records"),
              ["item_id", "source", "component", "assigned_split"])
    write_json(out_dir / "selection_results.json", results)
    write_json(out_dir / "validation_report.json", {"model_version": version, "metrics": val_metrics,
                                                     "review_policy": policy, "calibration": calibration})
    errs = [{"item_id": i, "source": s, "true_stance": t, "predicted_stance": p}
            for i, s, t, p in zip(val.item_id, val.source, val.stance, val_pred) if t != p]
    write_csv(out_dir / "validation_errors.csv", errs, ["item_id", "source", "true_stance", "predicted_stance"])
    env = {"python": platform.python_version(), "sklearn": sklearn.__version__, "numpy": np.__version__,
           "pandas": pd.__version__, "joblib": joblib.__version__}
    meta = {"model_version": version, "created_utc": utc_now(), "code_git_commit": git_commit(),
            "task": "stance toward the policy proposal (not sentiment)", "label_mapping": label_mapping,
            "training_data_sha256": data_sha, "training_rows": int(len(df)), "sources": sorted(df.source.unique()),
            "model": model["name"], "params": params, "components": "sklearn Pipeline: 'features' (TF-IDF vectoriser) + "
            "'clf' (classifier); wrapped in CalibratedClassifierCV when calibration.applied",
            "calibration": calibration, "review_policy": policy,
            "confidence_reported": bool(calibration["applied"]),
            "validation_summary": {k: val_metrics[k] for k in ("n", "accuracy", "macro_f1", "weighted_f1")},
            "test_evaluation": "not performed (run ml.indian_stance.evaluate once)", "environment": env,
            "data_sufficiency_warnings": suff["data_sufficiency_warnings"]}
    write_json(out_dir / "model_metadata.json", meta)
    manifest = {"created_utc": meta["created_utc"], "code_git_commit": meta["code_git_commit"], "model_version": version,
                "data": {"path": Path(data).as_posix(), "sha256": data_sha, "rows": len(df),
                         "sources": meta["sources"], "merge_justification": merge_justification or None},
                "config": {"path": Path(config_path).as_posix(), "sha256": sha256_file(config_path), "content": cfg},
                "seed": seed, "class_distribution": suff["class_distribution"],
                "excluded_annotation_phases": suff["excluded_annotation_phases"],
                "label_provenance": suff["label_provenance"], "leakage_components": suff["leakage_components"],
                "label_counts_by_split": counts, "leakage_check": suff["leakage_check"],
                "data_sufficiency_warnings": suff["data_sufficiency_warnings"],
                "selected": {"model": model["name"], "params": params, "val_macro_f1": round(score, 4),
                             "refit_on_train_plus_val": bool(cfg.get("refit_on_train_plus_val"))},
                "calibration": calibration, "test_evaluations_performed": 0, "environment": env,
                "model_sha256": sha256_file(out_dir / "model.joblib")}
    write_json(out_dir / "run_manifest.json", manifest)
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--out-dir", help="default: models/stance/<config_version>.<label-file hash prefix>")
    ap.add_argument("--check-only", action="store_true", help="report readiness (counts, leakage, blockers); fit nothing")
    ap.add_argument("--allow-multi-source", action="store_true")
    ap.add_argument("--merge-justification", default="")
    a = ap.parse_args(argv)
    try:
        cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
        if a.check_only:
            _, suff = prepare_data(Path(a.data), cfg, a.allow_multi_source, a.merge_justification)
            print(json.dumps(suff, indent=1))
            return 0 if suff["ready_to_train"] else 3
        if not Path(a.data).is_file():
            raise LabelValidationError(f"label file not found: {a.data}")
        out_dir = Path(a.out_dir) if a.out_dir else default_out_dir(cfg, Path(a.data))
        m = run(Path(a.data), Path(a.config), out_dir, a.allow_multi_source, a.merge_justification)
        m["out_dir"] = str(out_dir)
    except (LabelValidationError, LeakageError, TrainingRefused, FileExistsError, FileNotFoundError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    print(json.dumps({k: m[k] for k in ("model_version", "out_dir", "selected", "calibration", "class_distribution",
                                        "excluded_annotation_phases", "label_counts_by_split",
                                        "data_sufficiency_warnings")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
