"""Reuse annotator A's existing stance labels (an extra `stance` column in a v1 steward workbench) as PRELIMINARY
annotator A labels, without repeating the annotation and without weakening any safeguard.

    # 1. now: proposal + text-free copy of the labels (both workbenches are only read)
    python -m ml.indian_stance.label_transfer propose --v1 <v1 workbench dir> --v2 <v2 workbench dir> [--out-dir <dir>]
    # 2. after steward approval, export and materialisation: pre-fill A's OWN sheet (never B's) into a new file
    python -m ml.indian_stance.label_transfer apply --labels <proposal dir>\\preliminary_labels_A.csv \\
        --sheet <A's ..._with_text.csv> --annotator-id <A's id> --out <new file> [--v1 <v1 workbench dir>]
    # 3. after A has confirmed and completed that sheet: list every label A changed (IDs only)
    python -m ml.indian_stance.label_transfer compare --labels <...preliminary_labels_A.csv> --sheet <A's completed sheet>

What this tool never does:
- approve any privacy review (that stays with steward_review), adjudicate, or touch annotator B's sheet;
- change a label: labels are copied exactly; a label that is not exactly one of the four is marked INELIGIBLE, not fixed;
- fill confidence, needs_review, rationale or unclear_reason: those are A's judgments, so the validator keeps the
  pre-filled sheet invalid until A has completed every row;
- print or write comment text: every output holds item IDs, labels, flags and hashes only.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

from ml.indian_stance import annotation_schema as S
from ml.indian_stance import steward_review as SR
from ml.indian_stance.common import REPO_ROOT, new_output_dir, sha256_file, sha256_text, utc_now, write_csv, write_json

PROPOSAL_FIELDS = ["item_id", "annotation_order", "existing_stance", "transfer_eligibility", "flags", "required_action"]
LABEL_FIELDS = ["item_id", "stance"]
CHECK_FIELDS = ["item_id", "transferred_stance", "prefilled", "text_changed_by_redaction", "flags", "required_action"]
SHORT_WORDS = 5
ELIGIBLE, RECHECK, INELIGIBLE = "ELIGIBLE_PRELIMINARY", "ELIGIBLE_PRELIMINARY_RECHECK", "INELIGIBLE"
PROVENANCE = ("Labels were assigned in the v1 steward workbench on UNREVIEWED original text: no steward approval or "
              "redacted text existed at the time, and no ethics decision had been recorded. MyGov condition 1 asks for "
              "identifiers to be removed before annotation. Treat every label as PRELIMINARY: annotator A confirms or "
              "changes it on the steward-approved text, and the deviation should be disclosed to the ethics body.")
ACTIONS = {
    "ALL": "confirm the label on the approved text in A's sheet; fill confidence, needs_review, rationale",
    "UNCLEAR_NEEDS_REASON": "add unclear_reason (codebook v2 section 5)",
    "PII_AUTO_REDACT": "steward: check the automatic redaction; then re-check the label on the redacted text",
    "PII_MANUAL_REVIEW": "steward: remove names/sign-offs by hand; then re-check the label on the redacted text",
    "REDACTION_CHANGES_TEXT": "the approved text will differ from the text you labelled",
    "ATTACHMENT": "Q4: if only the attachment carries the content, the outcome is ATTACHMENT_ONLY (exclusion)",
    "POSSIBLY_TRUNCATED": "V2-R10: cut before a verdict or inside a contrast clause -> Unclear / TRUNCATED",
    "VERY_SHORT": "Q4 / V2-R9: acknowledgement only -> NON_SUBSTANTIVE; evaluative reaction -> keep",
}


class TransferError(RuntimeError):
    pass


def default_out_dir(v2: Path) -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "PolicyLens" / "label_transfer" / f"{Path(v2).name}_A_transfer_v1"


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return list(r.fieldnames or []), list(r)


def _read_v1(v1: Path) -> list[dict]:
    p = Path(v1) / SR.WORKBENCH
    if not p.is_file():
        raise TransferError(f"no {SR.WORKBENCH} in {v1}")
    header, rows = _read_csv_rows(p)
    missing = [c for c in SR.WB_COLUMNS + ["stance"] if c not in header]
    if missing:
        raise TransferError(f"v1 workbench lacks column(s) {missing}; expected the tool columns plus 'stance'")
    return rows


def _flags(r: dict) -> list[str]:
    f = []
    if r["pii_handling"] == "AUTO_REDACT":
        f.append("PII_AUTO_REDACT")
    if r["pii_handling"] == "MANUAL_REVIEW":
        f.append("PII_MANUAL_REVIEW")
    if r["suggested_redaction"] != r["original_text"]:
        f.append("REDACTION_CHANGES_TEXT")
    if r["has_attachment"] == "True":
        f.append("ATTACHMENT")
    if r["possible_truncation"] == "True":
        f.append("POSSIBLY_TRUNCATED")
    if len(re.findall(r"\w+", r["original_text"])) <= SHORT_WORDS:
        f.append("VERY_SHORT")
    if r["stance"] == "Unclear":
        f.append("UNCLEAR_NEEDS_REASON")
    return f


def propose(v1: Path, v2: Path, out_dir: Path | None = None) -> dict:
    v1, v2 = Path(v1), Path(v2)
    inputs = [v1 / SR.WORKBENCH, v2 / SR.WORKBENCH, v2 / "prepare_manifest.json"]
    before = {str(p): sha256_file(p) for p in inputs if p.is_file()}
    rows1 = _read_v1(v1)
    SR.read_workbench(v2)                                           # the recovered workbench must pass the tool's check
    _, rows2 = _read_csv_rows(v2 / SR.WORKBENCH)                     # same reader as v1, so texts compare like for like
    man2 = json.loads((v2 / "prepare_manifest.json").read_text(encoding="utf-8"))
    ids1, ids2 = [r["item_id"] for r in rows1], [r["item_id"] for r in rows2]
    if ids1 != ids2 or ids2 != man2["item_ids"]:
        raise TransferError("item IDs or their order differ between v1, v2 and v2's prepare manifest; refusing")
    text2 = {r["item_id"]: r["original_text"] for r in rows2}
    moved = [r["item_id"] for r in rows1 if sha256_text(r["original_text"]) != sha256_text(text2[r["item_id"]])]
    if moved:
        raise TransferError(f"{len(moved)} item(s) have different comment text in v1 and v2 (e.g. {moved[:3]}); a label "
                            "would no longer refer to the text it was given for")
    out_dir = Path(out_dir) if out_dir else default_out_dir(v2)
    SR.check_storage(out_dir)                                       # private labels: not in git, not in OneDrive
    proposal, labels = [], []
    for r in rows1:
        stance = r["stance"]
        flags = _flags(r)
        if stance not in S.STANCE_LABELS:
            elig, flags = INELIGIBLE, [f"LABEL_NOT_ONE_OF_THE_FOUR('{stance[:20]}')"] + flags
            action = "label is blank or not exactly Support/Oppose/Neutral/Unclear: annotate this item in A's sheet"
        else:
            specific = [f for f in flags if f != "UNCLEAR_NEEDS_REASON"]
            elig = RECHECK if specific else ELIGIBLE
            action = "; ".join([ACTIONS["ALL"]] + [ACTIONS[f] for f in flags])
        proposal.append({"item_id": r["item_id"], "annotation_order": r["annotation_order"], "existing_stance": stance,
                         "transfer_eligibility": elig, "flags": ";".join(flags), "required_action": action})
        labels.append({"item_id": r["item_id"], "stance": stance})
    out_dir = new_output_dir(out_dir)
    write_csv(out_dir / "transfer_proposal.csv", proposal, PROPOSAL_FIELDS)
    write_csv(out_dir / "preliminary_labels_A.csv", labels, LABEL_FIELDS)
    flag_counts = Counter(f for p in proposal for f in p["flags"].split(";") if f)
    summary = {
        "created_utc": utc_now(), "contains_comment_text": False, "contains_private_labels": True,
        "do_not_share_with_annotator_B": True, "provenance": PROVENANCE,
        "inputs": {str(p): before.get(str(p)) for p in inputs},
        "items": len(proposal), "item_ids_match_v2_in_order": True, "comment_text_identical_v1_v2": True,
        "labels": dict(Counter(l["stance"] for l in labels)),
        "label_hash_item_id_stance": sha256_text("\n".join(f"{l['item_id']}:{l['stance']}" for l in labels)),
        "preliminary_labels_sha256": sha256_file(out_dir / "preliminary_labels_A.csv"),
        "transfer_eligibility": dict(Counter(p["transfer_eligibility"] for p in proposal)),
        "flags": dict(sorted(flag_counts.items())),
        "rows_needing_specific_recheck": [p["item_id"] for p in proposal if p["transfer_eligibility"] == RECHECK],
        "status_column_in_v1": dict(Counter(r["status"] for r in rows1)),
        "note_on_status": "a v1 status such as COMPLETE is not a steward approval; approvals exist only via steward_review",
        "not_done_by_this_tool": ["privacy approval", "adjudication", "confidence/needs_review/rationale/unclear_reason",
                                  "any change to a label", "anything in annotator B's sheet"],
    }
    after = {str(p): sha256_file(p) for p in inputs if p.is_file()}
    if after != before:
        raise TransferError("an input workbench changed while it was being read; discard this proposal")
    write_json(out_dir / "transfer_summary.json", summary)
    return {**summary, "out_dir": str(out_dir)}


def _read_labels(path: Path) -> dict:
    header, rows = _read_csv_rows(Path(path))
    if header != LABEL_FIELDS:
        raise TransferError(f"{Path(path).name} must have exactly the columns {LABEL_FIELDS}")
    ids = [r["item_id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise TransferError("preliminary labels repeat an item_id")
    return {r["item_id"]: r["stance"] for r in rows}


def _private_out(path: Path) -> None:
    from ml.indian_stance.materialize_text import is_gitignored
    p = Path(path).resolve()
    if p.exists():
        raise FileExistsError(f"{p} already exists; transfer outputs are write-once")
    if p.is_relative_to(REPO_ROOT) and not is_gitignored(p.parent):
        raise TransferError(f"{p} is inside the repository but not gitignored; refusing to write comment text there")


def apply(labels: Path, sheet: Path, annotator_id: str, out: Path, v1: Path | None = None) -> dict:
    """Pre-fill annotator A's materialised sheet with the preliminary labels, into a NEW file."""
    sheet, out = Path(sheet), Path(out)
    if "_annotator_b" in sheet.name.lower():
        raise TransferError("this looks like annotator B's sheet; A's labels must never reach B")
    if not str(annotator_id or "").strip():
        raise TransferError("--annotator-id is required (annotator A's own ID)")
    df = pd.read_csv(sheet, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in S.MYGOV_BATCH_FIELDS + ["display_text"] if c not in df.columns]
    if missing:
        raise TransferError(f"{sheet.name} is not a materialised annotator sheet (missing {missing[:4]}); run "
                            "materialize_text after steward approval first")
    labelled = [r["item_id"] for r in df.to_dict("records") if S.is_annotated(r, "mygov")]
    if labelled:
        raise TransferError(f"{sheet.name} already carries labels on {len(labelled)} row(s); refusing to overwrite them")
    prelim = _read_labels(labels)
    if set(df.item_id) != set(prelim):
        raise TransferError(f"item IDs differ between the sheet ({len(df)}) and the preliminary labels ({len(prelim)})")
    _private_out(out)
    v1_text = {}
    if v1:
        v1_text = {r["item_id"]: sha256_text(r["original_text"]) for r in _read_v1(v1)}
    proposal_p = Path(labels).parent / "transfer_proposal.csv"      # the proposal written beside the labels, if present
    prop = {r["item_id"]: r for r in _read_csv_rows(proposal_p)[1]} if proposal_p.is_file() else {}
    out_df = df.copy()
    checks = []
    for i, r in out_df.iterrows():
        stance, has_text = prelim[r.item_id], bool(r.display_text.strip())
        ok = has_text and stance in S.STANCE_LABELS
        if ok:
            out_df.at[i, "stance"] = stance
            out_df.at[i, "annotator_id"] = annotator_id.strip()
        changed = "no_text" if not has_text else "unknown" if r.item_id not in v1_text else (
            "yes" if sha256_text(r.display_text) != v1_text[r.item_id] else "no")
        base = prop.get(r.item_id, {}).get("required_action") or ACTIONS["ALL"]
        action = (base + ("; the approved text differs from the text you labelled: re-check the label"
                          if changed == "yes" else "")) if ok else \
            ("no text shown (withheld): not pre-filled" if not has_text else "label not one of the four: annotate here")
        checks.append({"item_id": r.item_id, "transferred_stance": stance if ok else "", "prefilled": "yes" if ok else "no",
                       "text_changed_by_redaction": changed, "flags": prop.get(r.item_id, {}).get("flags", ""),
                       "required_action": action})
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, out_df.to_dict("records"), list(out_df.columns))
    write_csv(out.with_suffix(".transfer_check.csv"), checks, CHECK_FIELDS)
    problems = sum(1 for r in out_df.to_dict("records") if S.validate_label_row(r, "mygov"))
    return {"output": str(out), "rows": len(out_df), "prefilled": sum(c["prefilled"] == "yes" for c in checks),
            "not_prefilled": sum(c["prefilled"] == "no" for c in checks),
            "text_changed_by_redaction": sum(c["text_changed_by_redaction"] == "yes" for c in checks),
            "rows_still_incomplete": problems,
            "next": "fill confidence, needs_review, rationale (and unclear_reason) on every pre-filled row, then run "
                    "validate_annotations; nothing in this file is approved or adjudicated"}


def _decision(r: dict) -> str:
    if r.get("stance", "").strip():
        return r["stance"].strip()
    if r.get("exclusion_code", "").strip():
        return "EXCLUDE:" + r["exclusion_code"].strip()
    return ""


def compare(labels: Path, sheet: Path) -> dict:
    """Every label A changed during confirmation, so no change is silent (IDs and labels only)."""
    prelim = _read_labels(labels)
    df = pd.read_csv(sheet, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    now = {r["item_id"]: _decision(r) for r in df.to_dict("records")}
    changed = [{"item_id": i, "preliminary": p, "now": now.get(i, "")} for i, p in prelim.items()
               if now.get(i, "") not in ("", p)]
    return {"items": len(prelim), "unchanged": sum(1 for i, p in prelim.items() if now.get(i) == p),
            "changed": len(changed), "now_excluded": sum(1 for c in changed if c["now"].startswith("EXCLUDE:")),
            "not_yet_labelled": sum(1 for i in prelim if not now.get(i)), "changes": changed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose")
    p.add_argument("--v1", required=True)
    p.add_argument("--v2", required=True)
    p.add_argument("--out-dir")
    a_ = sub.add_parser("apply")
    a_.add_argument("--labels", required=True)
    a_.add_argument("--sheet", required=True)
    a_.add_argument("--annotator-id", required=True)
    a_.add_argument("--out", required=True)
    a_.add_argument("--v1")
    c = sub.add_parser("compare")
    c.add_argument("--labels", required=True)
    c.add_argument("--sheet", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "propose":
            s = propose(Path(a.v1), Path(a.v2), Path(a.out_dir) if a.out_dir else None)
            print(json.dumps({k: s[k] for k in ("out_dir", "items", "labels", "transfer_eligibility", "flags")}, indent=1))
        elif a.cmd == "apply":
            print(json.dumps(apply(Path(a.labels), Path(a.sheet), a.annotator_id, Path(a.out),
                                   Path(a.v1) if a.v1 else None), indent=1))
        else:
            r = compare(Path(a.labels), Path(a.sheet))
            print(json.dumps({k: v for k, v in r.items() if k != "changes"} | {"changed_ids": [x["item_id"] for x in r["changes"]]}, indent=1))
    except (TransferError, SR.ReviewError, FileExistsError, FileNotFoundError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
