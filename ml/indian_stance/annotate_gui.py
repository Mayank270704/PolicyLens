"""Annotation window (Tkinter, local) for one annotator sheet, under codebook v2.

    python -m ml.indian_stance.annotate_gui --sheet <annotator sheet csv> [--annotator-id ID]

- Annotator A's pre-filled sheet: each row shows the PRELIMINARY label transferred from A's earlier work (from the
  `<sheet>.transfer_check.csv` beside it) and the row's re-check flags. A keeps or changes the label and fills the
  required fields. Nothing is confirmed automatically.
- Annotator B's sheet: starts blank. The window only ever opens the sheet it is given (and that sheet's own transfer
  check file, which B's sheet does not have), so A's labels can never appear here.
- Every save is checked with annotation_schema.validate_label_row; an invalid row is not saved.
Comment text is shown only in this local window; it is never printed or logged.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

import pandas as pd

from ml.indian_stance import annotation_schema as S
from ml.indian_stance.common import REPO_ROOT

EXCLUSIONS = [c for c in S.EXCLUSION_CODES if c != "WITHHELD_PRIVACY"]   # WITHHELD_PRIVACY is the steward's code
DEFER = "DEFER_LANGUAGE"
CONCERN_TYPES = ["", "attribution_terms", "restrictions_scope", "liability_warranty", "privacy_security", "formats_access",
                 "data_quality", "rights_ip_licensing", "commercial_use_fees", "governance_enforcement",
                 "awareness_capacity", "other", "none"]
QUICK_REFERENCE = REPO_ROOT / "docs" / "annotation" / "ANNOTATOR_QUICK_REFERENCE_v2.md"


class AnnotationError(RuntimeError):
    pass


class AnnotationSession:
    def __init__(self, sheet: Path, annotator_id: str = ""):
        self.sheet = Path(sheet)
        if not self.sheet.is_file():
            raise AnnotationError(f"sheet not found: {self.sheet}. It is created when the steward review is finished.")
        self.df = pd.read_csv(self.sheet, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        missing = [c for c in S.MYGOV_BATCH_FIELDS + ["display_text"] if c not in self.df.columns]
        if missing:
            raise AnnotationError(f"{self.sheet.name} is not a materialised annotator sheet (missing {missing[:3]})")
        self.columns = list(self.df.columns)
        check = self.sheet.with_suffix(".transfer_check.csv")
        self.preliminary = {}
        if check.is_file():
            with open(check, encoding="utf-8-sig", newline="") as f:
                self.preliminary = {r["item_id"]: r for r in csv.DictReader(f)}
        ids = sorted(set(self.df.annotator_id) - {""})
        self.annotator_id = annotator_id or (ids[0] if len(ids) == 1 else "")

    def row(self, i: int) -> dict:
        return self.df.iloc[i].to_dict()

    def problems(self, i: int) -> list[str]:
        r = self.row(i)
        if not r["display_text"].strip():
            return []                                          # withheld: nothing to annotate
        if not S.is_annotated(r, "mygov"):
            return ["not annotated yet"]
        return S.validate_label_row(r, "mygov")

    def complete(self, i: int) -> bool:
        return not self.problems(i)

    def counts(self) -> dict:
        done = sum(self.complete(i) for i in range(len(self.df)))
        return {"total": len(self.df), "complete": done, "incomplete": len(self.df) - done}

    def next_incomplete(self, start: int = 0) -> int | None:
        n = len(self.df)
        for k in range(n):
            i = (start + k) % n
            if not self.complete(i):
                return i
        return None

    def build(self, i: int, decision: str, unclear_reason: str = "", confidence: str = "", needs_review: bool = False,
              needs_review_reason: str = "", rationale: str = "", clause_referenced: str = "", concern_type: str = "",
              requested_action: str = "") -> dict:
        r = self.row(i)
        stance = decision if decision in S.STANCE_LABELS else ""
        excl = decision if decision in EXCLUSIONS else ""
        if decision == DEFER:
            confidence, needs_review, needs_review_reason, unclear_reason = "", True, S.DEFERRAL_REASON, ""
        r.update(stance=stance, exclusion_code=excl, unclear_reason=unclear_reason if stance == "Unclear" else "",
                 confidence=confidence, needs_review="yes" if needs_review else "no",
                 needs_review_reason=needs_review_reason if needs_review else "", rationale=" ".join(rationale.split()),
                 annotator_id=self.annotator_id, clause_referenced=clause_referenced.strip(),
                 concern_type=concern_type.strip(), requested_action=requested_action.strip())
        return r

    def save(self, i: int, **fields) -> list[str]:
        """Validate and save one row. Returns the problems; nothing is written if there are any."""
        if not self.annotator_id.strip():
            return ["enter your annotator ID first"]
        if not self.row(i)["display_text"].strip():
            return ["this item has no text (withheld by the steward); leave it blank"]
        r = self.build(i, **fields)
        problems = S.validate_label_row(r, "mygov")
        if problems:
            return problems
        for k, v in r.items():
            self.df.iat[i, self.df.columns.get_loc(k)] = v
        tmp = self.sheet.with_suffix(".saving.tmp")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=self.columns, lineterminator="\n")
            w.writeheader()
            w.writerows(self.df.to_dict("records"))
        os.replace(tmp, self.sheet)                            # atomic: an interrupted save never corrupts the sheet
        return []


def run_app(session: AnnotationSession, tk_root=None):
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk_root or tk.Tk()
    root.title(f"PolicyLens annotation - {session.sheet.name}")
    root.geometry("1150x820")
    state = {"i": session.next_incomplete(0) or 0}
    v = {k: tk.StringVar() for k in ("decision", "unclear", "confidence", "nr_reason", "clause", "concern", "action")}
    nr = tk.BooleanVar()

    top = tk.Frame(root)
    top.pack(fill="x", padx=8, pady=4)
    progress = tk.Label(top, font=("Segoe UI", 11, "bold"))
    progress.pack(side="left")
    tk.Label(top, text="   Annotator ID:").pack(side="left")
    ann = tk.StringVar(value=session.annotator_id)
    tk.Entry(top, textvariable=ann, width=16).pack(side="left")
    prelim = tk.Label(root, anchor="w", justify="left", fg="#0d47a1", font=("Segoe UI", 10, "bold"))
    prelim.pack(fill="x", padx=8)
    info = tk.Label(root, anchor="w", justify="left")
    info.pack(fill="x", padx=8)
    text = tk.Text(root, height=12, wrap="word", font=("Segoe UI", 11), bg="#f7f7f7")
    text.pack(fill="both", expand=True, padx=8)

    form = tk.Frame(root)
    form.pack(fill="x", padx=8, pady=4)
    tk.Label(form, text="Label:").grid(row=0, column=0, sticky="w")
    for k, lab in enumerate(list(S.STANCE_LABELS)):
        tk.Radiobutton(form, text=lab, value=lab, variable=v["decision"]).grid(row=0, column=1 + k, sticky="w")
    tk.Label(form, text="or exclusion:").grid(row=1, column=0, sticky="w")
    for k, code in enumerate(EXCLUSIONS + [DEFER]):
        tk.Radiobutton(form, text=("Cannot read the language (defer)" if code == DEFER else code), value=code,
                       variable=v["decision"]).grid(row=1, column=1 + k, sticky="w")
    tk.Label(form, text="Unclear reason:").grid(row=2, column=0, sticky="w")
    ttk.Combobox(form, textvariable=v["unclear"], values=[""] + list(S.UNCLEAR_REASONS), state="readonly",
                 width=26).grid(row=2, column=1, columnspan=2, sticky="w")
    tk.Label(form, text="Confidence:").grid(row=2, column=3, sticky="e")
    for k, c in enumerate(S.CONFIDENCE_VALUES):
        tk.Radiobutton(form, text={"1": "1 low", "2": "2 medium", "3": "3 high"}[c], value=c,
                       variable=v["confidence"]).grid(row=2, column=4 + k, sticky="w")
    tk.Checkbutton(form, text="Needs review, because:", variable=nr).grid(row=3, column=0, sticky="w")
    ttk.Combobox(form, textvariable=v["nr_reason"], values=[""] + list(S.NEEDS_REVIEW_REASONS), state="readonly",
                 width=18).grid(row=3, column=1, columnspan=2, sticky="w")
    tk.Label(form, text="Rationale (required, 3+ words, e.g. \"Q8 for: 'welcome'; Q10 none\"):").grid(
        row=4, column=0, columnspan=4, sticky="w")
    rationale = tk.Text(form, height=2, width=110, wrap="word")
    rationale.grid(row=5, column=0, columnspan=8, sticky="we")
    tk.Label(form, text="Clause(s):").grid(row=6, column=0, sticky="w")
    tk.Entry(form, textvariable=v["clause"], width=14).grid(row=6, column=1, sticky="w")
    tk.Label(form, text="Concern type:").grid(row=6, column=2, sticky="e")
    ttk.Combobox(form, textvariable=v["concern"], values=CONCERN_TYPES, state="readonly", width=22).grid(
        row=6, column=3, columnspan=2, sticky="w")
    tk.Label(form, text="Requested action:").grid(row=6, column=5, sticky="e")
    tk.Entry(form, textvariable=v["action"], width=36).grid(row=6, column=6, columnspan=2, sticky="w")
    msg = tk.Label(root, anchor="w", justify="left", fg="#b00020", wraplength=1100)
    msg.pack(fill="x", padx=8)
    bar = tk.Frame(root)
    bar.pack(fill="x", padx=8, pady=6)

    def show(i):
        state["i"] = i
        r = session.row(i)
        c = session.counts()
        progress.config(text=f"Complete {c['complete']} / {c['total']}   Still to do {c['incomplete']}")
        p = session.preliminary.get(r["item_id"])
        prelim.config(text=(f"Preliminary label from your earlier work: {p['transferred_stance']}  - keep it or change "
                            f"it.  Check: {p['required_action']}") if p and p.get("transferred_stance") else "")
        info.config(text=f"{r['item_id']}  (item {i + 1} of {c['total']})")
        text.config(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", r["display_text"] or "(no text: withheld by the data steward - leave this row blank)")
        text.config(state="disabled")
        deferred = S.is_deferred(r)
        v["decision"].set(DEFER if deferred else (r["stance"] or r["exclusion_code"]))
        v["unclear"].set(r["unclear_reason"])
        v["confidence"].set(r["confidence"])
        nr.set(r["needs_review"] == "yes")
        v["nr_reason"].set(r["needs_review_reason"])
        rationale.delete("1.0", "end")
        rationale.insert("1.0", r["rationale"])
        v["clause"].set(r["clause_referenced"])
        v["concern"].set(r["concern_type"])
        v["action"].set(r["requested_action"])
        msg.config(text="; ".join(p for p in session.problems(i) if p != "not annotated yet"))

    def save(_event=None):
        session.annotator_id = ann.get().strip()
        problems = session.save(state["i"], decision=v["decision"].get(), unclear_reason=v["unclear"].get(),
                                confidence=v["confidence"].get(), needs_review=nr.get(),
                                needs_review_reason=v["nr_reason"].get(), rationale=rationale.get("1.0", "end-1c"),
                                clause_referenced=v["clause"].get(), concern_type=v["concern"].get(),
                                requested_action=v["action"].get())
        if problems:
            msg.config(fg="#b00020", text="Not saved: " + "; ".join(problems))
            return "break"
        msg.config(fg="#b00020")
        nxt = session.next_incomplete(state["i"] + 1)
        show(nxt if nxt is not None else state["i"])
        if nxt is None:
            msg.config(fg="#1b5e20", text="Every row is complete. Click 'Check whole sheet'.")
        return "break"

    def check_sheet():
        from ml.indian_stance import validate_annotations as VA
        from ml.indian_stance.common import resolve_source_root
        try:
            res = VA.validate(session.sheet, resolve_source_root(None))
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "errors": [str(e)], "error_count": 1, "annotated_rows": "?"}
        c = session.counts()
        messagebox.showinfo("Sheet check", f"Rows complete: {c['complete']} / {c['total']}\nValidator OK: {res['ok']}\n"
                            f"Errors: {res['error_count']}\n" + "\n".join(res["errors"][:8]), parent=root)

    def reference():
        w = tk.Toplevel(root)
        w.title("Annotator quick reference v2")
        t = tk.Text(w, wrap="word", width=110, height=40)
        t.pack(fill="both", expand=True)
        t.insert("1.0", QUICK_REFERENCE.read_text(encoding="utf-8") if QUICK_REFERENCE.is_file() else "not found")
        t.config(state="disabled")

    def go(delta):
        show(min(len(session.df) - 1, max(0, state["i"] + delta)))

    def go_next_incomplete():
        nxt = session.next_incomplete(state["i"] + 1)
        show(nxt if nxt is not None else state["i"])

    for label, cmd in (("< Previous", lambda: go(-1)), ("Next >", lambda: go(1)),
                       ("Next to do", go_next_incomplete), ("Quick reference", reference),
                       ("Check whole sheet", check_sheet)):
        tk.Button(bar, text=label, command=cmd).pack(side="left", padx=3)
    tk.Button(bar, text="Save and next   (Ctrl+Enter)", bg="#2e7d32", fg="white", font=("Segoe UI", 10, "bold"),
              command=save).pack(side="right", padx=3)
    root.bind("<Control-Return>", save)
    show(state["i"])
    return root


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--annotator-id", default="")
    a = ap.parse_args(argv)
    try:
        run_app(AnnotationSession(Path(a.sheet), a.annotator_id)).mainloop()
    except Exception as e:  # noqa: BLE001
        from ml.indian_stance.review_gui import _report_startup_error
        _report_startup_error(e)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
