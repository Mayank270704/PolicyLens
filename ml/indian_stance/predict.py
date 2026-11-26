"""Batch stance prediction with a trained run.

    python -m ml.indian_stance.predict --run-dir models/stance/<run_name> --input <comments.csv> --output <predictions.csv>
    (--model models/stance/<run_name>/model.joblib is accepted in place of --run-dir)

Input CSV: comment_text (required; --text-col to rename) and comment_id (optional; --id-col to rename). Without an
ID column, rows are identified by a 1-based `row_number`. Other columns are ignored and NOT copied.
Output CSV: comment_id (or row_number), [comment_text with --include-text], predicted_stance, confidence,
            needs_review, review_reason, model_version

- confidence is filled ONLY for a calibrated model; otherwise it is blank (raw SVM/LogReg scores are not
  probabilities, and an uncalibrated LogReg on little data is overconfident).
- needs_review = yes means the MODEL is uncertain (or the row is unusable). It is not the stance class
  "Unclear", which the model may predict with confidence.
- Rows with empty text or a missing ID get no prediction and needs_review = yes; nothing is dropped silently.
- Streams the input in chunks (low memory). Output is write-once. Output containing text must not be written where
  git could track it.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from ml.indian_stance.common import REPO_ROOT, sha256_file
from ml.indian_stance.modeling import class_scores, review_flags
from ml.indian_stance.preprocess import clean_input_rows

ID_COL, TEXT_COL = "comment_id", "comment_text"
OUT_COLUMNS = [ID_COL, TEXT_COL, "predicted_stance", "confidence", "needs_review", "review_reason", "model_version"]


class PredictionError(RuntimeError):
    pass


def load_run(run_dir: Path):
    """Load model + metadata and verify the model file against its recorded hash."""
    run_dir = Path(run_dir)
    meta_p, man_p, model_p = run_dir / "model_metadata.json", run_dir / "run_manifest.json", run_dir / "model.joblib"
    for p in (meta_p, man_p, model_p):
        if not p.is_file():
            raise PredictionError(f"{run_dir} is not a complete training run: {p.name} missing")
    man = json.loads(man_p.read_text(encoding="utf-8"))
    if sha256_file(model_p) != man["model_sha256"]:
        raise PredictionError("model.joblib does not match the hash recorded at training time; refusing to use it")
    return joblib.load(model_p), json.loads(meta_p.read_text(encoding="utf-8"))


def predict_frame(model, meta: dict, df: pd.DataFrame) -> pd.DataFrame:
    rows, _ = clean_input_rows(df, ID_COL, TEXT_COL)
    out = pd.DataFrame({ID_COL: rows[ID_COL], TEXT_COL: rows[TEXT_COL], "predicted_stance": "", "confidence": "",
                        "needs_review": "yes", "review_reason": rows["_problem"], "model_version": meta["model_version"]})
    ok = rows["_problem"] == ""
    if ok.any():
        scores, classes = class_scores(model, rows.loc[ok, TEXT_COL])
        pred = np.array(classes)[scores.argmax(axis=1)]
        flags, _ = review_flags(scores, meta["review_policy"])
        out.loc[ok, "predicted_stance"] = pred
        out.loc[ok, "needs_review"] = np.where(flags, "yes", "no")
        out.loc[ok, "review_reason"] = np.where(flags, "LOW_MODEL_CERTAINTY", "")
        if meta.get("confidence_reported") and meta["review_policy"]["basis"] == "calibrated_probability":
            out.loc[ok, "confidence"] = [f"{v:.3f}" for v in scores.max(axis=1)]
    return out


def _check_output(path: Path, include_text: bool) -> None:
    from ml.indian_stance.materialize_text import is_gitignored
    p = Path(path).resolve()
    if p.exists():
        raise PredictionError(f"{p} already exists; prediction outputs are write-once")
    if include_text and p.is_relative_to(REPO_ROOT) and not is_gitignored(p.parent):
        raise PredictionError(f"{p} is inside the repository but not gitignored; refusing to write comment text there")


def predict_file(run_dir: Path, inp: Path, out: Path, include_text: bool = False, chunksize: int = 5000,
                 id_col: str = ID_COL, text_col: str = TEXT_COL) -> dict:
    """Predict for every row of a CSV. The ID column is optional: without one, rows are identified by a 1-based
    `row_number` in the output. The text column is required."""
    model, meta = load_run(run_dir)
    if not Path(inp).is_file():
        raise PredictionError(f"input file not found: {inp}")
    _check_output(out, include_text)
    head = pd.read_csv(inp, dtype=str, keep_default_na=False, nrows=0, encoding="utf-8-sig")
    if text_col not in head.columns:
        raise PredictionError(f"input is missing required column(s) ['{text_col}']; found {list(head.columns)}")
    has_id = id_col in head.columns
    out_id = ID_COL if has_id else "row_number"
    cols = [out_id] + [c for c in OUT_COLUMNS[1:] if include_text or c != TEXT_COL]
    seen: set[str] = set()
    summary = {"rows": 0, "predicted": 0, "needs_review": 0, "by_stance": {}, "id_column": id_col if has_id else "row_number"}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(out) + ".partial")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
            w.writeheader()
            for chunk in pd.read_csv(inp, dtype=str, keep_default_na=False, chunksize=chunksize, encoding="utf-8-sig",
                                     usecols=[id_col, text_col] if has_id else [text_col]):
                if has_id:
                    chunk = chunk.rename(columns={id_col: ID_COL, text_col: TEXT_COL})
                    ids = pd.Series([i.strip() for i in chunk[ID_COL] if i.strip()], dtype=object)
                    dup = (set(ids) & seen) | set(ids[ids.duplicated()])
                    if dup:
                        raise PredictionError(f"duplicate {id_col}(s) in input, e.g. {sorted(dup)[:3]}; IDs must be unique")
                    seen.update(ids)
                else:
                    start = summary["rows"] + 1
                    chunk = chunk.rename(columns={text_col: TEXT_COL}).assign(
                        **{ID_COL: [str(n) for n in range(start, start + len(chunk))]})
                res = predict_frame(model, meta, chunk).rename(columns={ID_COL: out_id})
                w.writerows(res.to_dict("records"))
                summary["rows"] += len(res)
                summary["predicted"] += int((res.predicted_stance != "").sum())
                summary["needs_review"] += int((res.needs_review == "yes").sum())
                for k, v in res.predicted_stance[res.predicted_stance != ""].value_counts().items():
                    summary["by_stance"][k] = summary["by_stance"].get(k, 0) + int(v)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    return {**summary, "model_version": meta["model_version"], "confidence_reported": bool(meta.get("confidence_reported")),
            "output": str(out)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--run-dir")
    where.add_argument("--model", help="path to a run's model.joblib (its folder is the run)")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--include-text", action="store_true", help="copy comment_text into the output (local use only)")
    ap.add_argument("--chunksize", type=int, default=5000)
    ap.add_argument("--id-col", default=ID_COL, help="ID column (optional in the input; default comment_id)")
    ap.add_argument("--text-col", default=TEXT_COL, help="text column (required; default comment_text)")
    a = ap.parse_args(argv)
    run_dir = Path(a.run_dir) if a.run_dir else Path(a.model).parent
    try:
        print(json.dumps(predict_file(run_dir, Path(a.input), Path(a.output), a.include_text, a.chunksize,
                                      a.id_col, a.text_col), indent=1))
    except (PredictionError, ValueError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
