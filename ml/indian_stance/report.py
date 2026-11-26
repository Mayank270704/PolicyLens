"""Aggregate-only Markdown summary of a training run (and its single test evaluation, if done).

    python -m ml.indian_stance.report --run-dir models/stance/<run_name> --out reports/ML_RUN_<run_name>.md

Contains counts and metrics only: no item IDs, no comment text, so it can live in reports/ (tracked by git).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ml.indian_stance.annotation_schema import STANCE_LABELS


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _metrics_table(m: dict) -> list[str]:
    rows = ["| Class | Precision | Recall | F1 | Support |", "|---|---|---|---|---|"]
    rows += [f"| {c} | {m['per_class'][c]['precision']:.3f} | {m['per_class'][c]['recall']:.3f} | "
             f"{m['per_class'][c]['f1']:.3f} | {m['per_class'][c]['support']} |" for c in STANCE_LABELS]
    cm = m["confusion_matrix"]
    rows += ["", "Confusion matrix (rows = human label, columns = prediction):", "",
             "| true \\ pred | " + " | ".join(cm["labels_order"]) + " |", "|---" * (len(cm["labels_order"]) + 1) + "|"]
    rows += [f"| {lab} | " + " | ".join(str(v) for v in row) + " |" for lab, row in zip(cm["labels_order"], cm["rows_true_cols_pred"])]
    return rows


def render(run_dir: Path) -> str:
    run_dir = Path(run_dir)
    man, meta = _load(run_dir / "run_manifest.json"), _load(run_dir / "model_metadata.json") or {}
    val, sel = _load(run_dir / "validation_report.json"), _load(run_dir / "selection_results.json") or []
    test = _load(run_dir / "test_evaluation" / "test_metrics.json")
    L = [f"# Stance model run — {man.get('model_version', run_dir.name)}", "",
         f"- Created: {man['created_utc']}; code commit: `{(man.get('code_git_commit') or 'n/a')[:12]}`",
         f"- Training data SHA-256 (prefix): `{man['data']['sha256'][:16]}`; rows: {man['data']['rows']}; "
         f"sources: {', '.join(man['data']['sources'])}",
         f"- Selected: **{man['selected']['model']}** {json.dumps(man['selected']['params'])} "
         f"(validation macro-F1 {man['selected']['val_macro_f1']:.3f})",
         f"- Calibration: {json.dumps(man.get('calibration', {}))}", "", "## Label counts by split", "",
         "| Split | " + " | ".join(STANCE_LABELS) + " |", "|---" * (len(STANCE_LABELS) + 1) + "|"]
    L += [f"| {sp} | " + " | ".join(str(man['label_counts_by_split'][sp][c]) for c in STANCE_LABELS) + " |"
          for sp in ("train", "val", "test")]
    if man.get("data_sufficiency_warnings"):
        L += ["", "**Data sufficiency warnings:**", ""] + [f"- {w}" for w in man["data_sufficiency_warnings"]]
    L += ["", "## Model selection (validation macro-F1; primary metric)", "", "| Model | Params | Val macro-F1 |", "|---|---|---|"]
    L += [f"| {r['model']} | `{json.dumps(r['params'])}` | {r['val_macro_f1']:.3f} |"
          for r in sorted(sel, key=lambda r: -r["val_macro_f1"])]
    if val:
        m = val["metrics"]
        L += ["", "## Validation metrics of the selected model", "",
              f"Accuracy {m['accuracy']:.3f} · macro-F1 **{m['macro_f1']:.3f}** · weighted-F1 {m['weighted_f1']:.3f} · n = {m['n']}", ""]
        L += _metrics_table(m)
        L += ["", f"Most common confusions: {json.dumps(m.get('top_confusions_true_to_pred', {}))}",
              "", f"Review policy: `{json.dumps(val['review_policy'])}`"]
    L += ["", "## Locked test (single use)", ""]
    if test:
        m = test["overall"]
        L += [f"Evaluated {test['created_utc']}. Accuracy {m['accuracy']:.3f} · macro-F1 **{m['macro_f1']:.3f}** · "
              f"weighted-F1 {m['weighted_f1']:.3f} · n = {m['n']}", ""] + _metrics_table(m)
        L += ["", f"Most common confusions: {json.dumps(m.get('top_confusions_true_to_pred', {}))}"]
    else:
        L += ["Not evaluated yet. No test result exists for this run."]
    L += ["", "_Aggregate figures only; item-level errors stay in the gitignored run folder._", ""]
    return "\n".join(L)


def write_report(run_dir: Path, out: Path) -> Path:
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"{out} already exists; reports are write-once. Choose a new name.")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(run_dir), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        print(write_report(Path(a.run_dir), Path(a.out)))
    except (FileExistsError, FileNotFoundError, KeyError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
