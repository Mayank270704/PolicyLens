"""Local-only steward review of MyGov comment text before annotation (MyGov condition 1: names, usernames,
email IDs and other identifiers removed before annotation).

A human steward reads each selected comment, removes identifiers, and approves the redacted text. Nothing is
approved or redacted automatically: regex hits are shown as SUGGESTIONS only, every item starts PENDING with a
blank redacted_text, and there is no bulk approval.

    # 1. create the local review workbench (49 pilot items; original text, so it stays on this machine)
    python -m ml.indian_stance.steward_review prepare --subset pilot_50
    # 2. review item by item (opens each comment in an editor; type APPROVE to approve)
    python -m ml.indian_stance.steward_review review --workbench <dir> --steward "<steward name or initials>"
    # 3. progress, without printing any text
    python -m ml.indian_stance.steward_review status --workbench <dir>
    # 4. once every item is APPROVED: write the two-column file for materialize_text --steward-redactions
    python -m ml.indian_stance.steward_review export --workbench <dir>

Storage: the default folder is outside the repository and outside OneDrive
(%LOCALAPPDATA%/PolicyLens/steward_review/...). Folders inside the repository must be gitignored; folders under a
OneDrive (cloud-synced) root are refused unless --allow-synced-storage is given. The workbench, edit buffers and
export hold comment text: never commit, upload, paste into chat/AI tools, or email them.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

import pandas as pd

from ml.indian_stance.common import (AADHAAR_RE, EMAIL_RE, PAN_RE, PHONE_RE, REPO_ROOT, SIGNOFF_RE, URL_RE,
                                     SourceError, resolve_source_root, sha256_file, sha256_text, utc_now, write_json)
from ml.indian_stance.materialize_text import (NAMED_SIGNOFF_RE, MaterializeError, is_gitignored, redact,
                                               select_subset)

DEFAULT_SHEET = REPO_ROOT / "data" / "annotations" / "indian" / "mygov_batch_v2" / "mygov_batch_v2_annotator_A.csv"
WORKBENCH = "review_workbench.csv"
EXPORT = "steward_redactions.csv"
WB_COLUMNS = ["item_id", "annotation_order", "pii_handling", "possible_truncation", "has_attachment", "original_text",
              "suggested_redaction", "redacted_text", "status", "reviewed_by", "reviewed_utc", "approved_text_sha256",
              "reviewer_note"]
PENDING, APPROVED, HOLD = "PENDING", "APPROVED", "HOLD"
RESIDUAL_CHECKS = {"email": EMAIL_RE, "phone_like": PHONE_RE, "aadhaar_like": AADHAAR_RE, "pan_like": PAN_RE,
                   "url": URL_RE, "named_signoff": NAMED_SIGNOFF_RE}
# Display-only hint: capitalised words that do not start a sentence. Noisy by design; the steward reads everything.
NAME_HINT_RE = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b")


class ReviewError(RuntimeError):
    pass


# ---- storage safety ---------------------------------------------------------

def default_out_dir(subset: str) -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "PolicyLens" / "steward_review" / f"mygov_{subset}_review_v1"


def synced_roots() -> list[Path]:
    return [Path(v).resolve() for k in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
            if (v := os.environ.get(k))]


def check_storage(path: Path, allow_synced: bool = False) -> None:
    p = Path(path).resolve()
    if p.is_relative_to(REPO_ROOT) and not is_gitignored(p):
        raise ReviewError(f"{p} is inside the repository but not gitignored; refusing to write comment text there")
    if not allow_synced:
        for root in synced_roots():
            if p.is_relative_to(root):
                raise ReviewError(f"{p} is under the cloud-synced folder {root}; comment text must stay on this "
                                  "machine. Use the default folder, or pass --allow-synced-storage only if your "
                                  "institution has approved that storage")


# ---- workbench I/O -----------------------------------------------------------

def read_workbench(wb_dir: Path) -> pd.DataFrame:
    p = Path(wb_dir) / WORKBENCH
    if not p.is_file():
        raise ReviewError(f"no {WORKBENCH} in {wb_dir}; run 'prepare' first")
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    if list(df.columns) != WB_COLUMNS:
        raise ReviewError(f"{WORKBENCH} columns were changed; expected {WB_COLUMNS}")
    return df


def write_workbench(wb_dir: Path, df: pd.DataFrame) -> None:
    """Atomic replace, so an interrupted save never leaves a half-written workbench."""
    p = Path(wb_dir) / WORKBENCH
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=WB_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(df[WB_COLUMNS].to_dict("records"))
    os.replace(tmp, p)


def residual_identifiers(text: str) -> list[str]:
    return [name for name, rx in RESIDUAL_CHECKS.items() if rx.search(text or "")]


# ---- prepare -----------------------------------------------------------------

def prepare(sheet: Path, out_dir: Path, source_root: Path, subset: str = "pilot_50", allow_synced: bool = False) -> dict:
    sheet = Path(sheet)
    full = pd.read_csv(sheet, dtype=str, keep_default_na=False)
    source = full.source.iloc[0]
    if source != "mygov":
        raise ReviewError("steward review is defined for MyGov sheets only")
    try:
        sel = select_subset(full, source, subset)          # same selection logic as materialize_text
    except MaterializeError as e:
        raise ReviewError(str(e)) from e
    check_storage(out_dir, allow_synced)
    clean_path = source_root / "processed" / "mygov_comments_clean.csv"
    clean = pd.read_csv(clean_path, dtype=str, keep_default_na=False).set_index("comment_id")
    missing = sorted(set(sel.representative_comment_id) - set(clean.index))
    if missing:
        raise ReviewError(f"{len(missing)} representative comment(s) not found in the clean source file")
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists; a workbench is never overwritten. Use a new folder name.")
    rows = []
    for _, r in sel.iterrows():
        text = clean.comment_text[r.representative_comment_id]
        rows.append({"item_id": r.item_id, "annotation_order": r.annotation_order, "pii_handling": r.pii_handling,
                     "possible_truncation": r.possible_truncation, "has_attachment": r.has_attachment,
                     "original_text": text, "suggested_redaction": redact(text)[0], "redacted_text": "",
                     "status": PENDING, "reviewed_by": "", "reviewed_utc": "", "approved_text_sha256": "",
                     "reviewer_note": ""})
    out_dir.mkdir(parents=True)
    write_workbench(out_dir, pd.DataFrame(rows, columns=WB_COLUMNS))
    summary = {"items": len(rows), "subset": subset, "pii_handling": sel.pii_handling.value_counts().to_dict(),
               "status": {PENDING: len(rows)}}
    write_json(out_dir / "prepare_manifest.json", {
        "created_utc": utc_now(), "contains_comment_text": True, "do_not_share": True,
        "inputs": {"sheet": {"path": str(sheet), "sha256": sha256_file(sheet)},
                   "clean": {"path": str(clean_path), "sha256": sha256_file(clean_path)}},
        "item_ids": [r["item_id"] for r in rows], "summary": summary})
    return {**summary, "out_dir": str(out_dir)}


# ---- human decisions ---------------------------------------------------------

def approve(wb_dir: Path, item_id: str, redacted_text: str, steward: str, note: str = "") -> None:
    """Record ONE human approval. The caller (the review loop or a test) supplies text the steward has read."""
    if not str(steward or "").strip():
        raise ReviewError("an approval needs the steward's name or initials (--steward)")
    text = (redacted_text or "").strip()
    if not text:
        raise ReviewError("redacted text is empty; use 'hold' for items that cannot be released")
    left = residual_identifiers(text)
    if left:
        raise ReviewError(f"redacted text still matches identifier patterns {left}; replace them with "
                          "[EMAIL], [PHONE], [URL], [ID_NUMBER] or [NAME]")
    df = read_workbench(wb_dir)
    if item_id not in set(df.item_id):
        raise ReviewError(f"{item_id} is not in this workbench")
    i = df.index[df.item_id == item_id][0]
    df.loc[i, ["redacted_text", "status", "reviewed_by", "reviewed_utc", "approved_text_sha256", "reviewer_note"]] = [
        text, APPROVED, steward.strip(), utc_now(), sha256_text(text), note]
    write_workbench(wb_dir, df)


def hold(wb_dir: Path, item_id: str, steward: str, note: str) -> None:
    """Mark an item as not releasable yet (e.g. cannot be de-identified without destroying the stance)."""
    if not str(steward or "").strip():
        raise ReviewError("a hold needs the steward's name or initials (--steward)")
    df = read_workbench(wb_dir)
    i = df.index[df.item_id == item_id][0]
    df.loc[i, ["redacted_text", "status", "reviewed_by", "reviewed_utc", "approved_text_sha256", "reviewer_note"]] = [
        "", HOLD, steward.strip(), utc_now(), "", note]
    write_workbench(wb_dir, df)


def status(wb_dir: Path) -> dict:
    """Counts only; never prints text."""
    df = read_workbench(wb_dir)
    return {"items": len(df), "status": df.status.value_counts().to_dict(),
            "pending_item_ids": df.item_id[df.status == PENDING].tolist(),
            "held_item_ids": df.item_id[df.status == HOLD].tolist()}


def export(wb_dir: Path) -> Path:
    """Write the two-column file (item_id,redacted_text) consumed by materialize_text --steward-redactions."""
    wb_dir = Path(wb_dir)
    df = read_workbench(wb_dir)
    man = json.loads((wb_dir / "prepare_manifest.json").read_text(encoding="utf-8"))
    if sorted(df.item_id) != sorted(man["item_ids"]) or df.item_id.duplicated().any():
        raise ReviewError("workbench items differ from the prepared selection (rows added, removed or duplicated)")
    not_done = df.item_id[df.status != APPROVED].tolist()
    if not_done:
        raise ReviewError(f"{len(not_done)}/{len(df)} item(s) are not APPROVED (e.g. {not_done[:3]}); every selected "
                          "item needs a human-approved redaction before export")
    problems = []
    for _, r in df.iterrows():
        if not r.reviewed_by.strip():
            problems.append(f"{r.item_id}: no reviewer recorded")
        elif sha256_text(r.redacted_text.strip()) != r.approved_text_sha256:
            problems.append(f"{r.item_id}: text changed after approval; re-approve it")
        elif residual_identifiers(r.redacted_text):
            problems.append(f"{r.item_id}: identifier patterns remain {residual_identifiers(r.redacted_text)}")
    if problems:
        raise ReviewError("export refused: " + "; ".join(problems[:5]) + (" ..." if len(problems) > 5 else ""))
    out = wb_dir / EXPORT
    if out.exists():
        raise FileExistsError(f"{out} already exists; exports are write-once. Prepare a new workbench to redo review.")
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["item_id", "redacted_text"])
        w.writerows(zip(df.item_id, df.redacted_text.str.strip()))
    write_json(wb_dir / "export_manifest.json", {
        "created_utc": utc_now(), "contains_comment_text": True, "do_not_share": True,
        "file": EXPORT, "sha256": sha256_file(out), "rows": len(df),
        "reviewers": sorted(set(df.reviewed_by)), "workbench_sha256": sha256_file(wb_dir / WORKBENCH)})
    return out


# ---- interactive loop --------------------------------------------------------

def edit_in_editor(initial: str, work_dir: Path) -> str:
    """Open text in the steward's editor (EDITOR, else Notepad on Windows / nano elsewhere); buffer is deleted after."""
    editor = os.environ.get("EDITOR") or ("notepad" if os.name == "nt" else "nano")
    fd, name = tempfile.mkstemp(suffix=".txt", prefix="edit_", dir=work_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(initial)
        subprocess.run([*editor.split(), name], check=False)
        return Path(name).read_text(encoding="utf-8-sig")
    finally:
        Path(name).unlink(missing_ok=True)


def show(r, out: Callable[[str], None]) -> None:
    hints = sorted(set(NAME_HINT_RE.findall(r.original_text)))
    flags = [n for n, rx in {**RESIDUAL_CHECKS, "signoff_or_on_behalf_of": SIGNOFF_RE}.items() if rx.search(r.original_text)]
    out("=" * 78)
    out(f"{r.item_id}  (order {r.annotation_order})  pii_handling={r.pii_handling}  truncated?={r.possible_truncation}"
        f"  attachment={r.has_attachment}  status={r.status}")
    out(f"pattern flags: {flags or 'none'}")
    out(f"capitalised words to check for names (heuristic only, read the whole text): {hints or 'none'}")
    out("-" * 30 + " ORIGINAL " + "-" * 38)
    out(r.original_text)
    out("-" * 30 + " REGEX SUGGESTION (not approved) " + "-" * 15)
    out(r.suggested_redaction)


def review(wb_dir: Path, steward: str, ask: Callable[[str], str] = input, out: Callable[[str], None] = print,
           editor: Callable[[str, Path], str] = edit_in_editor, include_held: bool = False) -> dict:
    if not str(steward or "").strip():
        raise ReviewError("--steward is required (your name or initials, as recorded for this review)")
    wb_dir = Path(wb_dir)
    todo = [r for _, r in read_workbench(wb_dir).iterrows() if r.status == PENDING or (include_held and r.status == HOLD)]
    out(f"{len(todo)} item(s) to review. Nothing is approved unless you type APPROVE.")
    for r in todo:
        show(r, out)
        while True:
            c = ask("[e]dit from original / [s]tart from regex suggestion / [h]old / [n]ext (skip) / [q]uit > ").strip().lower()
            if c in ("q", "quit"):
                return status(wb_dir)
            if c in ("n", "next"):
                break
            if c in ("h", "hold"):
                hold(wb_dir, r.item_id, steward, ask("reason for hold (no identifiers) > "))
                break
            if c in ("e", "s"):
                text = editor(r.original_text if c == "e" else r.suggested_redaction, wb_dir)
                left = residual_identifiers(text)
                out("-" * 30 + " YOUR REDACTED TEXT " + "-" * 28)
                out(text.strip())
                if left:
                    out(f"!! still matches identifier patterns: {left}. Edit again.")
                    continue
                if ask("Type APPROVE to approve this text, anything else to discard > ").strip() == "APPROVE":
                    approve(wb_dir, r.item_id, text, steward)
                    out(f"{r.item_id} APPROVED")
                    break
                out("not approved")
    return status(wb_dir)


# ---- CLI ---------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="create the local review workbench")
    p.add_argument("--sheet", default=str(DEFAULT_SHEET))
    p.add_argument("--subset", default="pilot_50")
    p.add_argument("--out-dir")
    p.add_argument("--source-root")
    p.add_argument("--allow-synced-storage", action="store_true")
    for name in ("review", "status", "export"):
        q = sub.add_parser(name)
        q.add_argument("--workbench", required=True, help="folder created by 'prepare'")
        if name == "review":
            q.add_argument("--steward", required=True)
            q.add_argument("--include-held", action="store_true")
            q.add_argument("--allow-synced-storage", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "prepare":
            out_dir = Path(a.out_dir) if a.out_dir else default_out_dir(a.subset)
            res = prepare(Path(a.sheet), out_dir, resolve_source_root(a.source_root), a.subset, a.allow_synced_storage)
        elif a.cmd == "review":
            check_storage(Path(a.workbench), a.allow_synced_storage)
            res = review(Path(a.workbench), a.steward, include_held=a.include_held)
        elif a.cmd == "status":
            res = status(Path(a.workbench))
        else:
            res = {"exported": str(export(Path(a.workbench)))}
    except (ReviewError, SourceError, FileExistsError) as e:
        print(f"[REFUSED] {e}", file=sys.stderr)
        return 2
    print(res)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
