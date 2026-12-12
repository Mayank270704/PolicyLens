"""After the steward review of a batch: export, create annotator A's and B's sheets, pre-fill A's own sheet with the
preliminary labels, and validate. Every step reuses the existing modules and their safeguards; nothing is bypassed.

    python -m ml.indian_stance.batch_pipeline --config <pipeline json>

Config keys: workbench, subset, base_sheets {A, B}, out_dirs {A, B}, transfer_labels (optional),
annotator_a_id, a_prefilled (optional), v1 (optional), source_root (optional).

- Text comes only from the steward export, which refuses unless every item is human-approved.
- B's sheet is made from the blank base sheet; A's preliminary labels only ever go into A's pre-filled copy.
- Re-running is safe: finished steps are detected and kept, never overwritten.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ml.indian_stance import label_transfer as LT
from ml.indian_stance import materialize_text as MT
from ml.indian_stance import steward_review as SR
from ml.indian_stance import validate_annotations as V
from ml.indian_stance.common import resolve_source_root


def _summary(r: dict) -> dict:
    return {k: r[k] for k in ("items", "annotated_rows", "error_count", "ok", "provenance_checked")}


def prepare_sheets(cfg: dict) -> dict:
    wb, subset = Path(cfg["workbench"]), cfg["subset"]
    root = resolve_source_root(cfg.get("source_root"))
    export = wb / SR.EXPORT
    if not export.exists():
        SR.export(wb)                                          # refuses unless every item is human-approved
    sheets, steps = {}, {}
    for s in ("A", "B"):
        base = Path(cfg["base_sheets"][s])
        out_dir = Path(cfg["out_dirs"][s])
        target = out_dir / base.name.replace(".csv", f"_{subset}_with_text.csv")
        if target.exists():
            steps[f"sheet_{s}"] = "already existed (kept)"
        else:
            MT.materialize(base, out_dir, root, export, subset=subset)
            steps[f"sheet_{s}"] = "created"
        sheets[s] = target
    result = {"steps": steps, "sheet_A": str(sheets["A"]), "sheet_B": str(sheets["B"]),
              "validation": {s: _summary(V.validate(p, root)) for s, p in sheets.items()}}
    if cfg.get("transfer_labels"):
        pref = Path(cfg.get("a_prefilled") or sheets["A"].with_name(f"annotator_A_{subset}_prefilled.csv"))
        if pref.exists():
            steps["a_prefilled"] = "already existed (kept)"
        else:
            LT.apply(Path(cfg["transfer_labels"]), sheets["A"], cfg.get("annotator_a_id", "annotator_A"), pref,
                     Path(cfg["v1"]) if cfg.get("v1") else None)
            steps["a_prefilled"] = "created"
        v = V.validate(pref, root)
        result["sheet_A_prefilled"] = str(pref)
        result["validation"]["A_prefilled"] = {**_summary(v), "note": "errors are expected until annotator A has "
                                               "confirmed every row (confidence, needs_review, rationale)"}
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    try:
        print(json.dumps(prepare_sheets(json.loads(Path(a.config).read_text(encoding="utf-8"))), indent=1))
    except (MT.MaterializeError, SR.ReviewError, LT.TransferError, FileExistsError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
