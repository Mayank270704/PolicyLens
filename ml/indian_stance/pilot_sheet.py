"""Prepare annotator B's PILOT sheet: the same item IDs in the same annotation order as annotator A's pilot,
with every label field blank and no comment text.

    python -m ml.indian_stance.pilot_sheet --reference-a "<A's labelled pilot file>" \
        --out-dir data/annotations/indian/mygov_pilot_50_B_v1

No leakage by construction:
- rows come from the BLANK base sheet for B (refused if it carries any label);
- from A's file only the columns item_id and annotation_order are read, never labels, rationale or text,
  and A's file is hashed before and after to prove it was not modified;
- the output has exactly the base-sheet columns, all label fields blank.

No text: comment text is added only by ml.indian_stance.materialize_text, which requires steward-approved
redactions. This tool never reads the comment source.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from ml.indian_stance import annotation_schema as S
from ml.indian_stance.common import REPO_ROOT, new_output_dir, sha256_file, utc_now, write_csv, write_json
from ml.indian_stance.materialize_text import MaterializeError, select_subset

BATCH = REPO_ROOT / "data" / "annotations" / "indian" / "mygov_batch_v2"
DEFAULT_BASE_B = BATCH / "mygov_batch_v2_annotator_B.csv"
DEFAULT_BASE_A = BATCH / "mygov_batch_v2_annotator_A.csv"


class PilotSheetError(RuntimeError):
    pass


def _sequence(df: pd.DataFrame) -> list[tuple[str, int]]:
    return list(zip(df.item_id.str.strip(), df.annotation_order.astype(int)))


def _pilot(base: pd.DataFrame, subset: str) -> pd.DataFrame:
    try:
        sel = select_subset(base, "mygov", subset)
    except MaterializeError as e:
        raise PilotSheetError(str(e)) from e
    return sel.assign(_o=sel.annotation_order.astype(int)).sort_values("_o").drop(columns="_o")


def prepare(reference_a: Path, out_dir: Path, base_b: Path = DEFAULT_BASE_B, base_a: Path | None = DEFAULT_BASE_A,
            subset: str = "pilot_50") -> dict:
    reference_a, base_b = Path(reference_a), Path(base_b)
    ref_hash = sha256_file(reference_a)
    ref = pd.read_csv(reference_a, dtype=str, keep_default_na=False, encoding="utf-8-sig",
                      usecols=lambda c: c in ("item_id", "annotation_order"))
    if list(ref.columns) != ["item_id", "annotation_order"]:
        raise PilotSheetError(f"{reference_a.name} must have item_id and annotation_order columns")
    ref_seq = _sequence(ref)
    if len(set(i for i, _ in ref_seq)) != len(ref_seq):
        raise PilotSheetError("A's reference file repeats an item_id")

    base = pd.read_csv(base_b, dtype=str, keep_default_na=False)
    if list(base.columns) != S.MYGOV_BATCH_FIELDS or set(base.source) != {"mygov"}:
        raise PilotSheetError(f"{base_b.name} is not a blank MyGov batch sheet (unexpected columns or source)")
    labelled = [r["item_id"] for r in base.to_dict("records") if S.is_annotated(r, "mygov")]
    if labelled:
        raise PilotSheetError(f"base sheet for B already carries labels on {len(labelled)} row(s); refusing")
    pilot = _pilot(base, subset)
    b_seq = _sequence(pilot)

    checks = {"reference_a_vs_b": ref_seq == b_seq}
    if base_a:
        a_seq = _sequence(_pilot(pd.read_csv(base_a, dtype=str, keep_default_na=False), subset))
        checks["base_a_vs_b"] = a_seq == b_seq
    if not all(checks.values()):
        missing = sorted({i for i, _ in ref_seq} - {i for i, _ in b_seq})
        extra = sorted({i for i, _ in b_seq} - {i for i, _ in ref_seq})
        raise PilotSheetError(f"pilot item IDs/order differ {checks}: in A not B {missing[:3]}, in B not A {extra[:3]}; "
                              "refusing to create a sheet that does not mirror A's pilot")

    out = pilot[S.MYGOV_BATCH_FIELDS].copy()
    for f in S.label_fields("mygov"):
        out[f] = ""
    out_dir = new_output_dir(out_dir)
    name = base_b.name.replace(".csv", f"_{subset}.csv")
    write_csv(out_dir / name, out.to_dict("records"), S.MYGOV_BATCH_FIELDS)
    if sha256_file(reference_a) != ref_hash:
        raise PilotSheetError("A's reference file changed while the sheet was being built")  # should never happen
    summary = {"rows": len(out), "subset": subset, "first_order": int(b_seq[0][1]), "last_order": int(b_seq[-1][1]),
               "checks": checks, "labels_included": False, "text_included": False}
    write_json(out_dir / "manifest.json", {
        "created_utc": utc_now(), "purpose": "annotator B pilot sheet mirroring annotator A's pilot item set",
        "inputs": {"base_sheet_b": {"path": str(base_b), "sha256": sha256_file(base_b)},
                   "base_sheet_a": {"path": str(base_a), "sha256": sha256_file(base_a)} if base_a else None,
                   "reference_a": {"path": str(reference_a), "sha256_before": ref_hash,
                                   "sha256_after": sha256_file(reference_a),
                                   "columns_read": ["item_id", "annotation_order"]}},
        "item_ids_in_order": [i for i, _ in b_seq], "summary": summary,
        "text_status": "no comment text; add it only via materialize_text after steward approval"})
    return {**summary, "output": str(out_dir / name)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reference-a", required=True, help="A's pilot file (only item_id and annotation_order are read)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--base-sheet-b", default=str(DEFAULT_BASE_B))
    ap.add_argument("--base-sheet-a", default=str(DEFAULT_BASE_A))
    ap.add_argument("--subset", default="pilot_50")
    a = ap.parse_args(argv)
    try:
        res = prepare(Path(a.reference_a), Path(a.out_dir), Path(a.base_sheet_b), Path(a.base_sheet_a), a.subset)
    except (PilotSheetError, FileExistsError, FileNotFoundError, ValueError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
