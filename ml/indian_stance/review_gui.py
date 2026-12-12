"""Steward review window (Tkinter, local, no terminal needed once launched).

    python -m ml.indian_stance.review_gui --workbench <steward workbench dir> [--steward NAME] [--config <pipeline json>]

Shows one comment at a time: the original text with suspected identifiers highlighted, and an editable box pre-filled
with a SUGGESTED redaction (regex placeholders plus obvious names after honorifics, sign-offs and "my name is"
replaced by [NAME]). Nothing is approved automatically: every approval is one click by the steward, recorded through
steward_review.approve (same hashes and checks, so export validation is unchanged). When every item is approved, the
Finish button exports, and, if a pipeline config is given, creates the annotator sheets. Comment text is shown only in this local window; it is never printed or logged.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from pathlib import Path

from ml.indian_stance import steward_review as SR

HONORIFIC_NAME_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof|Shri|Smt|Sri|Kumari|Er|Adv|Capt|Col)\.?\s+"
                               r"[A-Z][a-zA-Z]*\.?(?:\s+[A-Z][a-zA-Z]*\.?){0,2}")
SIGNOFF_NAME_RE = re.compile(r"(\b(?i:regards|thanks|thank you|sincerely|yours (?:truly|faithfully|sincerely)|"
                             r"warm regards|best regards)\s*[,:\-]?\s*\n?\s*)([A-Z][a-z]+(?:\s+[A-Z][a-z.]*){0,3})")
MY_NAME_RE = re.compile(r"(\b(?i:my name is)\s+)([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")
ON_BEHALF_RE = re.compile(r"\b(?i:on behalf of)\b")


def suggest_redaction(row: dict) -> str:
    """Starting text for the steward: the workbench's regex suggestion, plus obvious personal names -> [NAME].
    A suggestion only; the steward edits and approves it."""
    t = row.get("suggested_redaction") or row.get("original_text") or ""
    t = HONORIFIC_NAME_RE.sub("[NAME]", t)
    t = SIGNOFF_NAME_RE.sub(lambda m: m.group(1) + "[NAME]", t)
    return MY_NAME_RE.sub(lambda m: m.group(1) + "[NAME]", t)


def hint_spans(text: str) -> list[tuple[int, int, str]]:
    """(start, end, kind) spans to highlight: 'identifier' (patterns and obvious names), 'behalf', 'capital'."""
    spans = []
    for rx in list(SR.RESIDUAL_CHECKS.values()) + [HONORIFIC_NAME_RE, MY_NAME_RE]:
        spans += [(m.start(), m.end(), "identifier") for m in rx.finditer(text)]
    spans += [(m.start(2), m.end(2), "identifier") for m in SIGNOFF_NAME_RE.finditer(text)]
    spans += [(m.start(), m.end(), "behalf") for m in ON_BEHALF_RE.finditer(text)]
    spans += [(m.start(), m.end(), "capital") for m in SR.NAME_HINT_RE.finditer(text)]
    return sorted(spans)


class ReviewSession:
    """All decisions go through steward_review; this class never approves anything on its own."""

    def __init__(self, workbench: Path, steward: str = ""):
        self.wb = Path(workbench)
        self.steward = steward
        self.reload()
        if not self.steward:
            names = sorted(set(self.df.reviewed_by[self.df.reviewed_by.str.strip() != ""]))
            self.steward = names[0] if len(names) == 1 else ""

    def reload(self):
        self.df = SR.read_workbench(self.wb)
        self.ids = self.df.item_id.tolist()

    def row(self, i: int) -> dict:
        return self.df.iloc[i].to_dict()

    def counts(self) -> dict:
        c = self.df.status.value_counts().to_dict()
        return {"total": len(self.df), "APPROVED": int(c.get(SR.APPROVED, 0)), "PENDING": int(c.get(SR.PENDING, 0)),
                "HOLD": int(c.get(SR.HOLD, 0))}

    def next_pending(self, start: int = 0) -> int | None:
        n = len(self.ids)
        for k in range(n):
            i = (start + k) % n
            if self.df.status.iloc[i] == SR.PENDING:
                return i
        return None

    def starting_text(self, i: int) -> str:
        r = self.row(i)
        return r["redacted_text"] if r["status"] == SR.APPROVED and r["redacted_text"] else suggest_redaction(r)

    def approve(self, i: int, text: str) -> None:
        if not self.steward.strip():
            raise SR.ReviewError("enter the steward's name first")
        SR.approve(self.wb, self.ids[i], text, self.steward)
        self.reload()

    def hold(self, i: int, reason: str) -> None:
        if not self.steward.strip():
            raise SR.ReviewError("enter the steward's name first")
        SR.hold(self.wb, self.ids[i], self.steward, reason)
        self.reload()

    def export(self) -> Path:
        out = self.wb / SR.EXPORT
        return out if out.exists() else SR.export(self.wb)


def run_app(session: ReviewSession, on_finish=None, tk_root=None):
    import tkinter as tk
    from tkinter import messagebox, simpledialog

    root = tk_root or tk.Tk()
    root.title(f"PolicyLens steward review - {session.wb.name}")
    root.geometry("1100x760")
    state = {"i": session.next_pending(0) or 0}

    top = tk.Frame(root)
    top.pack(fill="x", padx=8, pady=4)
    progress = tk.Label(top, font=("Segoe UI", 11, "bold"))
    progress.pack(side="left")
    tk.Label(top, text="   Steward name:").pack(side="left")
    steward_var = tk.StringVar(value=session.steward)
    tk.Entry(top, textvariable=steward_var, width=20).pack(side="left")
    info = tk.Label(root, anchor="w", justify="left", font=("Segoe UI", 10))
    info.pack(fill="x", padx=8)
    tk.Label(root, text="Original comment (read only). Red = likely identifier, orange = 'on behalf of', "
                        "yellow = capitalised word to check for names", anchor="w").pack(fill="x", padx=8)
    orig = tk.Text(root, height=12, wrap="word", font=("Segoe UI", 11), bg="#f7f7f7")
    orig.pack(fill="both", expand=True, padx=8)
    orig.tag_configure("identifier", background="#ffb3b3")
    orig.tag_configure("behalf", background="#ffd59e")
    orig.tag_configure("capital", background="#fff3a8")
    tk.Label(root, text="Text annotators will see (edit: replace names with [NAME], organisations that identify "
                        "someone with [ORGANISATION]):", anchor="w").pack(fill="x", padx=8, pady=(6, 0))
    edit = tk.Text(root, height=10, wrap="word", font=("Segoe UI", 11))
    edit.pack(fill="both", expand=True, padx=8)
    msg = tk.Label(root, anchor="w", fg="#b00020", font=("Segoe UI", 10))
    msg.pack(fill="x", padx=8, pady=2)
    bar = tk.Frame(root)
    bar.pack(fill="x", padx=8, pady=6)

    def show(i):
        state["i"] = i
        r = session.row(i)
        c = session.counts()
        progress.config(text=f"Approved {c['APPROVED']} / {c['total']}   Pending {c['PENDING']}   Held {c['HOLD']}")
        flags = [f for f, on in (("personal-info flag: " + r["pii_handling"], r["pii_handling"] != "NONE"),
                                 ("possibly truncated", r["possible_truncation"] == "True"),
                                 ("has attachment", r["has_attachment"] == "True")) if on]
        info.config(text=f"{r['item_id']}  (item {i + 1} of {len(session.ids)})   status: {r['status']}   "
                         + ("   ".join(flags) if flags else "no flags"))
        orig.config(state="normal")
        orig.delete("1.0", "end")
        orig.insert("1.0", r["original_text"])
        for s, e, kind in hint_spans(r["original_text"]):
            orig.tag_add(kind, f"1.0+{s}c", f"1.0+{e}c")
        orig.config(state="disabled")
        edit.delete("1.0", "end")
        edit.insert("1.0", session.starting_text(i))
        msg.config(text="")
        finish_btn.config(state="normal" if c["APPROVED"] == c["total"] else "disabled")

    def approve(_event=None):
        session.steward = steward_var.get().strip()
        try:
            session.approve(state["i"], edit.get("1.0", "end-1c"))
        except SR.ReviewError as e:
            msg.config(text=str(e))
            return "break"
        nxt = session.next_pending(state["i"] + 1)
        show(nxt if nxt is not None else state["i"])
        if nxt is None:
            msg.config(fg="#1b5e20", text="Every item is approved. Click 'Finish' to export.")
        return "break"

    def hold():
        session.steward = steward_var.get().strip()
        reason = simpledialog.askstring("Hold", "Why can this comment not be released? (no names)", parent=root)
        if reason:
            try:
                session.hold(state["i"], reason)
            except SR.ReviewError as e:
                msg.config(text=str(e))
                return
            go_next_pending()

    def go_next_pending():
        nxt = session.next_pending(state["i"] + 1)
        show(nxt if nxt is not None else state["i"])

    def finish():
        try:
            path = session.export()
            result = on_finish(session.wb) if on_finish else {"export": str(path)}
        except Exception as e:  # noqa: BLE001 - shown to the user, never logged with text
            messagebox.showerror("Not finished", str(e), parent=root)
            return
        messagebox.showinfo("Finished", json.dumps(result, indent=1, default=str), parent=root)

    for label, cmd in (("< Previous", lambda: show(max(0, state["i"] - 1))),
                       ("Next >", lambda: show(min(len(session.ids) - 1, state["i"] + 1))),
                       ("Next pending", go_next_pending),
                       ("Reset to suggestion", lambda: (edit.delete("1.0", "end"),
                                                        edit.insert("1.0", suggest_redaction(session.row(state["i"]))))),
                       ("Hold...", hold)):
        tk.Button(bar, text=label, command=cmd).pack(side="left", padx=3)
    tk.Button(bar, text="Approve and next   (Ctrl+Enter)", bg="#2e7d32", fg="white",
              font=("Segoe UI", 10, "bold"), command=approve).pack(side="left", padx=12)
    finish_btn = tk.Button(bar, text="Finish: export and create annotator sheets", command=finish)
    finish_btn.pack(side="right", padx=3)
    root.bind("<Control-Return>", approve)
    show(state["i"])
    return root


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workbench")
    ap.add_argument("--steward", default="")
    ap.add_argument("--config", help="pipeline config JSON; enables creating the annotator sheets on Finish")
    a = ap.parse_args(argv)
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8")) if a.config else {}
    wb = Path(a.workbench or cfg.get("workbench", ""))
    try:
        session = ReviewSession(wb, a.steward or cfg.get("steward", ""))
        on_finish = None
        if cfg:
            from ml.indian_stance.batch_pipeline import prepare_sheets
            on_finish = lambda _wb: prepare_sheets(cfg)  # noqa: E731
        run_app(session, on_finish).mainloop()
    except Exception as e:  # noqa: BLE001
        _report_startup_error(e)
        return 2
    return 0


def _report_startup_error(e: Exception) -> None:
    """A window launched without a console still has to show why it could not start (no comment text included)."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("PolicyLens", f"{type(e).__name__}: {e}")
        r.destroy()
    except Exception:  # noqa: BLE001
        pass
    print(f"[ERROR] {type(e).__name__}: {e}", file=sys.stderr)
    traceback.print_exc(limit=0)


if __name__ == "__main__":
    raise SystemExit(main())
