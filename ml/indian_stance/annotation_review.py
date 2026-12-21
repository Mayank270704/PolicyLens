"""Private work lists for a labelled sheet, and corrected copies of it. Nothing is approved or relabelled here.

    # item ids, row numbers and reasons; a blank sheet for the steward; a blank provenance form
    python -m ml.indian_stance.annotation_review queue --out-dir data/annotations/indian/mygov_sprint_250_review_v1
    # after a named steward has re-reviewed and exported the flagged items (steward_review)
    python -m ml.indian_stance.annotation_review apply-corrections --export <dir>/steward_redactions.csv --out-dir <new folder>

Output folders are write-once and must be gitignored, or outside the repository and outside OneDrive."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from ml.indian_stance import annotation_schema as S
from ml.indian_stance.common import new_output_dir, sha256_file, utc_now, write_csv, write_json
from ml.indian_stance.labelling_sprint import SprintError, _private_dir, read_approved_export
from ml.indian_stance.stance_audit import LABELLED, METHODS, decisions
from ml.indian_stance.validate_annotations import read_csv

QUEUE_FIELDS = ["row_number", "item_id", "reasons"]
RARE = 10


def review_reasons(df: pd.DataFrame, earlier: pd.DataFrame | None = None) -> dict[str, list[str]]:
    """item_id -> reasons, privacy first. A rare class is listed whole: one wrong label there changes the result."""
    d = decisions(df).set_axis(df.item_id)
    old = decisions(earlier).set_axis(earlier.item_id).to_dict() if earlier is not None else {}
    n = df.stance.value_counts()
    out: dict[str, list[str]] = {}
    for r in df.to_dict("records"):
        i, why = r["item_id"], []
        if r["needs_review"] == "yes":
            why.append(r["needs_review_reason"] or "UNSPECIFIED")
        if r["stance"] and n[r["stance"]] < RARE:
            why.append("RARE_CLASS")
        if old.get(i) and d[i] and old[i] != d[i]:
            why.append("DIFFERS_FROM_EARLIER_LABEL")
        if S.validate_label_row(r, "mygov") or not d[i]:
            why.append("INCOMPLETE_OR_INVALID")
        if why:
            out[i] = sorted(why, key=lambda x: (x != "PRIVACY", x))
    return out


def queue(sheet: Path, out_dir: Path, earlier: Path | None = None) -> dict:
    _private_dir(out_dir)
    df = read_csv(sheet)
    why = review_reasons(df, read_csv(earlier) if earlier else None)
    row = {i: n for n, i in enumerate(df.item_id, 2)}   # record number in a spreadsheet: the header is row 1
    rows = [{"row_number": row[i], "item_id": i, "reasons": ";".join(w)} for i, w in why.items()]
    private = [r for r in rows if "PRIVACY" in r["reasons"].split(";")]
    out_dir = new_output_dir(out_dir)
    write_csv(out_dir / "review_queue.csv", rows, QUEUE_FIELDS)
    write_csv(out_dir / "privacy_queue.csv", private, QUEUE_FIELDS)
    blank = df[df.item_id.isin({r["item_id"] for r in private})].reindex(columns=S.MYGOV_BATCH_FIELDS).copy()
    blank[S.label_fields("mygov")] = ""
    blank["text_status"] = S.TEXT_STATUS_PENDING
    write_csv(out_dir / "privacy_recheck_sheet.csv", blank.to_dict("records"), S.MYGOV_BATCH_FIELDS)
    write_csv(out_dir / "annotation_provenance.csv", [{"row_number": row[i], "item_id": i} for i in df.item_id],
              ["row_number", "item_id", "annotation_method", "tool_if_assisted", "recorded_by"])
    by_reason = pd.Series([x for w in why.values() for x in w], dtype=str).value_counts().to_dict()
    res = {"items": len(df), "queued": len(rows), "privacy": len(private), "by_reason": by_reason}
    write_json(out_dir / "manifest.json", {"created_utc": utc_now(), "contains_comment_text": False, "summary": res,
                                            "annotation_method_values": METHODS,
                                            "inputs": {Path(p).name: sha256_file(p) for p in (sheet, earlier) if p}})
    return res


def apply_corrections(sheet: Path, export: Path, out_dir: Path) -> dict:
    """A new version of the sheet with the steward's corrected text for the exported items. Labels and flags are
    copied as they are; the source sheet is not touched."""
    _private_dir(out_dir)
    before = sha256_file(sheet)
    df, fixed = read_csv(sheet), read_approved_export(export)
    if "display_text" not in df.columns:
        raise SprintError("the sheet has no display_text column")
    unknown = set(fixed) - set(df.item_id)
    if unknown:
        raise SprintError(f"{len(unknown)} corrected item(s) are not in the sheet")
    new = df.copy()
    new["display_text"] = [fixed.get(i, t) for i, t in zip(df.item_id, df.display_text)]
    flagged = set(df.item_id[df.needs_review_reason == "PRIVACY"])
    out_dir = new_output_dir(out_dir)
    out = out_dir / Path(sheet).name
    write_csv(out, new.to_dict("records"), list(new.columns))
    if sha256_file(sheet) != before:
        raise RuntimeError("the source sheet changed while it was being copied")
    res = {"items": len(df), "corrected_items": len(fixed), "texts_changed": int((new.display_text != df.display_text).sum()),
           "privacy_flags_still_without_correction": len(flagged - set(fixed))}
    write_json(out_dir / "manifest.json", {
        "created_utc": utc_now(), "contains_comment_text": True, "do_not_share": True, "summary": res,
        "inputs": {"sheet": before, "steward_export": sha256_file(export)},
        "outputs": {out.name: {"sha256": sha256_file(out), "rows": len(new)}}})
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("queue", "apply-corrections"):
        p = sub.add_parser(name)
        p.add_argument("--sheet", type=Path, default=LABELLED)
        p.add_argument("--out-dir", type=Path, required=True)
    sub.choices["queue"].add_argument("--earlier", type=Path, help="older labelled sheet; items whose label changed are queued")
    sub.choices["apply-corrections"].add_argument("--export", type=Path, required=True, help="steward_redactions.csv of the re-review")
    a = ap.parse_args(argv)
    try:
        res = queue(a.sheet, a.out_dir, a.earlier) if a.cmd == "queue" else apply_corrections(a.sheet, a.export, a.out_dir)
    except (SprintError, FileExistsError, FileNotFoundError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 -- a parser message could quote a row, so only its type is shown
        print(f"[ERROR] {type(e).__name__} (details withheld: the message may quote the data)", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
