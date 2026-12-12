"""Steward review window, annotation window and the batch pipeline: no automatic approval, no label leakage to B,
no text before every item is steward-approved, validation on every save, idempotent re-runs. SYNTHETIC DATA ONLY."""
import csv
import json
import shutil

import pandas as pd
import pytest

from ml.indian_stance import annotate_gui as AG
from ml.indian_stance import batch_pipeline as BP
from ml.indian_stance import label_transfer as LT
from ml.indian_stance import materialize_text as MT
from ml.indian_stance import review_gui as RG
from ml.indian_stance import steward_review as SR
from test_indian_data_prep import _mygov_batch, source_root  # noqa: F401  (fixture re-export)


# ---- suggestions and highlighting -----------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Good initiative.\nRegards, Ravi Kumar", "Good initiative.\nRegards, [NAME]"),
    ("Submitted by Mr. Arun Mehta for review", "Submitted by [NAME] for review"),
    ("My name is Priya Sharma and I support it", "My name is [NAME] and I support it"),
    ("Shri Gupta says the licence helps", "[NAME] says the licence helps"),
    ("The Government should publish data", "The Government should publish data"),   # no name: unchanged
])
def test_suggestion_replaces_obvious_names_only(text, expected):
    assert RG.suggest_redaction({"suggested_redaction": text}) == expected


def test_hint_spans_mark_identifiers_and_capitalised_words():
    text = "Contact a@b.org. Regards, Ravi on behalf of Delhi Traders"
    kinds = {text[s:e]: k for s, e, k in RG.hint_spans(text)}
    assert any("a@b.org" in span and k == "identifier" for span, k in kinds.items()) and kinds["Ravi"] == "identifier"
    assert "on behalf of" in kinds and kinds["Delhi"] == "capital"


# ---- steward review session -------------------------------------------------------------------------------------

@pytest.fixture
def batch(source_root, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(SR, "synced_roots", lambda: [])
    monkeypatch.setattr(MT, "is_gitignored", lambda p: True)
    out = _mygov_batch(source_root, tmp_path)
    wb = tmp_path / "wb"
    SR.prepare(out / "mygov_batch_v2_annotator_A.csv", wb, source_root, "main_01")
    return {"out": out, "wb": wb, "root": source_root}


def test_opening_a_session_approves_nothing(batch):
    before = (batch["wb"] / SR.WORKBENCH).read_bytes()
    s = RG.ReviewSession(batch["wb"], "Test Steward")
    assert s.counts() == {"total": 3, "APPROVED": 0, "PENDING": 3, "HOLD": 0}
    assert (batch["wb"] / SR.WORKBENCH).read_bytes() == before


def test_each_approval_is_one_explicit_call_through_steward_review(batch):
    s = RG.ReviewSession(batch["wb"], "Test Steward")
    i = s.ids.index(next(i for i, r in zip(s.ids, s.df.original_text) if "Ravi" in r))
    s.approve(i, s.starting_text(i))
    row = SR.read_workbench(batch["wb"]).set_index("item_id").loc[s.ids[i]]
    assert row.status == "APPROVED" and row.reviewed_by == "Test Steward" and "Ravi" not in row.redacted_text
    assert s.counts()["APPROVED"] == 1 and s.next_pending(0) is not None
    with pytest.raises(SR.ReviewError, match="identifier patterns"):           # same checks as the terminal tool
        s.approve(s.next_pending(0), "write to someone@example.org")
    nameless = RG.ReviewSession(batch["wb"], "")
    nameless.steward = ""                         # (the existing reviewer's name would otherwise be pre-filled)
    with pytest.raises(SR.ReviewError, match="steward"):
        nameless.approve(nameless.next_pending(0), "fine synthetic text")


def test_export_requires_every_item_approved_by_a_person(batch):
    s = RG.ReviewSession(batch["wb"], "Test Steward")
    with pytest.raises(SR.ReviewError, match="not APPROVED"):
        s.export()
    for i in range(len(s.ids)):
        s.approve(i, s.starting_text(i))
    out = s.export()
    assert out.exists() and s.export() == out                                 # second call reuses, never rewrites


# ---- the pipeline behind the Finish button ----------------------------------------------------------------------

def _approved_batch_with_transfer(batch, tmp_path):
    s = RG.ReviewSession(batch["wb"], "Test Steward")
    for i in range(len(s.ids)):
        s.approve(i, s.starting_text(i))
    v1 = tmp_path / "v1"
    v1.mkdir()
    rows = pd.read_csv(batch["wb"] / SR.WORKBENCH, dtype=str, keep_default_na=False)
    rows.assign(status="COMPLETE", stance=["Support", "Oppose", "Neutral"][: len(rows)]).to_csv(
        v1 / SR.WORKBENCH, index=False)
    LT.propose(v1, batch["wb"], tmp_path / "transfer")
    return {"workbench": str(batch["wb"]), "subset": "main_01",
            "base_sheets": {s_: str(batch["out"] / f"mygov_batch_v2_annotator_{s_}.csv") for s_ in "AB"},
            "out_dirs": {s_: str(tmp_path / f"sheets_{s_}") for s_ in "AB"},
            "transfer_labels": str(tmp_path / "transfer" / "preliminary_labels_A.csv"),
            "annotator_a_id": "annotator_A", "v1": str(v1), "source_root": str(batch["root"])}


def test_pipeline_creates_both_sheets_prefills_only_a_and_validates(batch, tmp_path):
    cfg = _approved_batch_with_transfer(batch, tmp_path)
    r = BP.prepare_sheets(cfg)
    a, b, pref = pd.read_csv(r["sheet_A"], dtype=str, keep_default_na=False), \
        pd.read_csv(r["sheet_B"], dtype=str, keep_default_na=False), \
        pd.read_csv(r["sheet_A_prefilled"], dtype=str, keep_default_na=False)
    assert r["validation"]["A"]["ok"] and r["validation"]["B"]["ok"] and r["validation"]["B"]["annotated_rows"] == 0
    assert (b.stance == "").all() and (a.stance == "").all()                    # B's sheet carries no label at all
    assert pref.stance.tolist() == ["Support", "Oppose", "Neutral"]             # A's copy carries A's labels exactly
    assert not r["validation"]["A_prefilled"]["ok"]                             # incomplete until A confirms
    folder_b = " ".join(p.read_text(encoding="utf-8") for p in (tmp_path / "sheets_B").iterdir())
    assert "transferred_stance" not in folder_b and not any("prefilled" in p.name for p in (tmp_path / "sheets_B").iterdir())
    again = BP.prepare_sheets(cfg)                                              # re-running keeps finished work
    assert set(again["steps"].values()) == {"already existed (kept)"}


def test_pipeline_writes_nothing_until_every_item_is_steward_approved(batch, tmp_path):
    s = RG.ReviewSession(batch["wb"], "Test Steward")
    s.approve(0, s.starting_text(0))                                            # one of three approved
    cfg = {"workbench": str(batch["wb"]), "subset": "main_01", "source_root": str(batch["root"]),
           "base_sheets": {s_: str(batch["out"] / f"mygov_batch_v2_annotator_{s_}.csv") for s_ in "AB"},
           "out_dirs": {s_: str(tmp_path / f"sheets_{s_}") for s_ in "AB"}}
    with pytest.raises(SR.ReviewError, match="not APPROVED"):
        BP.prepare_sheets(cfg)
    assert not (tmp_path / "sheets_A").exists() and not (tmp_path / "sheets_B").exists()
    assert not (batch["wb"] / SR.EXPORT).exists()                               # not even the export was written


# ---- annotation session ------------------------------------------------------------------------------------------

@pytest.fixture
def sheets(batch, tmp_path):
    cfg = _approved_batch_with_transfer(batch, tmp_path)
    return BP.prepare_sheets(cfg)


def test_a_sees_preliminary_labels_and_b_never_does(sheets):
    a = AG.AnnotationSession(sheets["sheet_A_prefilled"])
    b = AG.AnnotationSession(sheets["sheet_B"], "annotator_B")
    assert {p["transferred_stance"] for p in a.preliminary.values()} == {"Support", "Oppose", "Neutral"}
    assert b.preliminary == {} and a.annotator_id == "annotator_A"
    assert a.counts()["complete"] == 0 and b.counts()["complete"] == 0


def test_invalid_rows_are_never_saved_and_valid_ones_are(sheets):
    path = sheets["sheet_A_prefilled"]
    s = AG.AnnotationSession(path)
    before = open(path, "rb").read()
    problems = s.save(0, decision="Support", confidence="3", rationale="")      # rationale missing
    assert problems and open(path, "rb").read() == before
    assert s.save(0, decision="Support", confidence="3", rationale="Q8 for: welcomes the licence") == []
    fresh = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert (fresh.stance[0], fresh.confidence[0], fresh.needs_review[0]) == ("Support", "3", "no")
    assert list(fresh.columns) == s.columns and fresh.stance.tolist()[1:] == ["Oppose", "Neutral"]
    assert AG.AnnotationSession(path).counts()["complete"] == 1


def test_unclear_needs_a_reason_and_deferral_needs_a_rationale(sheets):
    s = AG.AnnotationSession(sheets["sheet_B"], "annotator_B")
    assert any("unclear_reason" in p for p in s.save(0, decision="Unclear", confidence="1", rationale="torn both ways here"))
    assert s.save(0, decision="Unclear", unclear_reason="MIXED", confidence="1", rationale="torn both ways here") == []
    assert s.save(1, decision=AG.DEFER, rationale="cannot read this script") == []
    row = pd.read_csv(sheets["sheet_B"], dtype=str, keep_default_na=False).iloc[1]
    assert (row.stance, row.exclusion_code, row.needs_review, row.needs_review_reason) == ("", "", "yes", "LANGUAGE")


# ---- windows open and close (skipped only where no display exists) ----------------------------------------------

def _tk():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tk")
    root.withdraw()
    return root


def test_review_window_builds_without_approving_anything(batch):
    root = _tk()
    before = (batch["wb"] / SR.WORKBENCH).read_bytes()
    RG.run_app(RG.ReviewSession(batch["wb"], "Test Steward"), tk_root=root)
    root.update()
    root.destroy()
    assert (batch["wb"] / SR.WORKBENCH).read_bytes() == before


def test_annotation_window_builds_for_a_and_b(sheets):
    for p in (sheets["sheet_A_prefilled"], sheets["sheet_B"]):
        root = _tk()
        before = open(p, "rb").read()
        AG.run_app(AG.AnnotationSession(p, "annotator_X"), tk_root=root)
        root.update()
        root.destroy()
        assert open(p, "rb").read() == before
