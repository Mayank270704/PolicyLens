"""Reusing annotator A's existing labels as PRELIMINARY labels: exact preservation, per-row eligibility, no text in any
output, refusals, never touching annotator B, pre-filled rows invalid until completed, and every change reported.
SYNTHETIC DATA ONLY."""
import csv
import json

import pandas as pd
import pytest

from ml.indian_stance import annotation_schema as S
from ml.indian_stance import label_transfer as LT
from ml.indian_stance import steward_review as SR
from ml.indian_stance.common import REPO_ROOT

MARK = "zqsynthtext"
LABELS = ["Support", "Oppose", "Neutral", "Unclear", "Support", "Support", "Neutral", "Oppose"]


def _wb_rows(n=8):
    rows = []
    for i in range(n):
        t = f"{MARK} synthetic comment number {i} about the draft licence and its clauses"
        r = {c: "" for c in SR.WB_COLUMNS}
        r.update(item_id=f"MYG2-{50 + i:04d}", annotation_order=str(50 + i), pii_handling="NONE",
                 possible_truncation="False", has_attachment="False", original_text=t, suggested_redaction=t,
                 status="PENDING")
        rows.append(r)
    t1 = rows[1]["original_text"]
    rows[1].update(pii_handling="AUTO_REDACT", original_text=t1 + " mail a@b.org", suggested_redaction=t1 + " mail [EMAIL]")
    rows[2]["pii_handling"] = "MANUAL_REVIEW"
    rows[3]["has_attachment"] = "True"
    rows[4]["possible_truncation"] = "True"
    rows[5].update(original_text=f"{MARK} excellent", suggested_redaction=f"{MARK} excellent")
    return rows


def _write(path, rows, fields):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def make(tmp_path, labels=LABELS, v1_rows=None, v2_rows=None, manifest_ids=None):
    v1, v2 = tmp_path / "wb_v1", tmp_path / "wb_v2"
    v1.mkdir()
    v2.mkdir()
    r2 = v2_rows or _wb_rows()
    _write(v2 / SR.WORKBENCH, r2, list(r2[0].keys()))
    (v2 / "prepare_manifest.json").write_text(json.dumps({"item_ids": manifest_ids or [r["item_id"] for r in r2]}),
                                              encoding="utf-8")
    r1 = v1_rows or [{**r, "status": "COMPLETE", "stance": s} for r, s in zip(_wb_rows(), labels)]
    _write(v1 / SR.WORKBENCH, r1, list(r1[0].keys()))
    return v1, v2


def read(p):
    return pd.read_csv(p, dtype=str, keep_default_na=False)


def all_bytes(*dirs):
    return {p.name + str(d): p.read_bytes() for d in dirs for p in d.iterdir()}


# ---- propose ---------------------------------------------------------------------------------------------------

def test_propose_reports_every_row_without_text_and_preserves_both_workbenches(tmp_path):
    v1, v2 = make(tmp_path)
    before = all_bytes(v1, v2)
    s = LT.propose(v1, v2, tmp_path / "out")
    prop = read(tmp_path / "out" / "transfer_proposal.csv")
    assert prop.item_id.tolist() == [f"MYG2-{50 + i:04d}" for i in range(8)]
    assert prop.existing_stance.tolist() == LABELS
    assert prop.transfer_eligibility.tolist() == [LT.ELIGIBLE] + [LT.RECHECK] * 5 + [LT.ELIGIBLE] * 2
    flags = dict(zip(prop.item_id, prop["flags"]))
    assert {"PII_AUTO_REDACT", "REDACTION_CHANGES_TEXT"} <= set(flags["MYG2-0051"].split(";"))
    assert flags["MYG2-0052"] == "PII_MANUAL_REVIEW"
    assert set(flags["MYG2-0053"].split(";")) == {"ATTACHMENT", "UNCLEAR_NEEDS_REASON"}
    assert flags["MYG2-0054"] == "POSSIBLY_TRUNCATED" and flags["MYG2-0055"] == "VERY_SHORT"
    labels = read(tmp_path / "out" / "preliminary_labels_A.csv")
    assert list(labels.columns) == ["item_id", "stance"] and labels.stance.tolist() == LABELS
    for p in (tmp_path / "out").iterdir():
        body = p.read_text(encoding="utf-8")
        assert MARK not in body and "a@b.org" not in body, p.name               # no comment text anywhere
    assert s["do_not_share_with_annotator_B"] is True and s["contains_comment_text"] is False
    assert s["status_column_in_v1"] == {"COMPLETE": 8} and "not a steward approval" in s["note_on_status"]
    assert s["transfer_eligibility"] == {LT.ELIGIBLE: 3, LT.RECHECK: 5}
    assert all_bytes(v1, v2) == before                                          # both workbenches untouched
    with pytest.raises(FileExistsError):
        LT.propose(v1, v2, tmp_path / "out")


def test_invalid_labels_are_marked_ineligible_never_fixed(tmp_path):
    v1, v2 = make(tmp_path, labels=["support", "Mixed", ""] + LABELS[3:])
    LT.propose(v1, v2, tmp_path / "out")
    prop = read(tmp_path / "out" / "transfer_proposal.csv")
    assert prop.transfer_eligibility.tolist()[:3] == [LT.INELIGIBLE] * 3
    assert prop.existing_stance.tolist()[:3] == ["support", "Mixed", ""]       # exactly as given, no case-folding
    assert read(tmp_path / "out" / "preliminary_labels_A.csv").stance.tolist()[:3] == ["support", "Mixed", ""]


@pytest.mark.parametrize("case,error", [("order", "order"), ("text", "different comment text"),
                                        ("no_stance", "stance"), ("bad_v2", "columns were changed")])
def test_propose_refuses_inputs_that_do_not_line_up(tmp_path, case, error):
    rows = _wb_rows()
    if case == "order":
        swapped = rows[:]
        swapped[0], swapped[1] = swapped[1], swapped[0]
        v1, v2 = make(tmp_path, v2_rows=swapped)
    elif case == "text":
        r1 = [{**r, "stance": s} for r, s in zip(_wb_rows(), LABELS)]
        r1[4]["original_text"] += " changed"
        v1, v2 = make(tmp_path, v1_rows=r1)
    elif case == "no_stance":
        v1, v2 = make(tmp_path, v1_rows=_wb_rows())
    else:
        v1, v2 = make(tmp_path, v2_rows=[{**r, "extra": "x"} for r in rows])
    with pytest.raises((LT.TransferError, SR.ReviewError), match=error):
        LT.propose(v1, v2, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_private_outputs_never_go_to_cloud_sync_or_git(tmp_path, monkeypatch):
    v1, v2 = make(tmp_path)
    monkeypatch.setattr(SR, "synced_roots", lambda: [(tmp_path / "OneDrive").resolve()])
    with pytest.raises(SR.ReviewError, match="cloud-synced"):
        LT.propose(v1, v2, tmp_path / "OneDrive" / "out")
    monkeypatch.setattr(SR, "synced_roots", lambda: [])
    with pytest.raises(SR.ReviewError, match="not gitignored"):
        LT.propose(v1, v2, REPO_ROOT / "docs" / "probe_label_transfer")
    assert not (REPO_ROOT / "docs" / "probe_label_transfer").exists()


def test_cli_propose_prints_no_comment_text(tmp_path, capsys):
    v1, v2 = make(tmp_path)
    assert LT.main(["propose", "--v1", str(v1), "--v2", str(v2), "--out-dir", str(tmp_path / "out")]) == 0
    out = capsys.readouterr()
    assert MARK not in out.out + out.err and '"items": 8' in out.out


# ---- apply and compare -------------------------------------------------------------------------------------------

def _materialised_sheet(tmp_path, name="mygov_batch_v2_annotator_A_main_01_with_text.csv", labelled=False):
    rows = []
    for i, w in enumerate(_wb_rows()):
        r = {f: "" for f in S.MYGOV_BATCH_FIELDS}
        r.update(item_id=w["item_id"], source="mygov", batch_version="SYNTHETIC", annotation_order=w["annotation_order"],
                 legacy_annotation_batch="main", representative_comment_id=str(900 + i), member_comment_ids=str(900 + i),
                 group_size="1", pii_handling=w["pii_handling"], normalised_text_sha256=f"h{i}",
                 text_status="MATERIALISED", stance_target=S.MYGOV_STANCE_TARGET)
        r["display_text"] = w["suggested_redaction"]                       # steward-approved text (synthetic)
        r["redaction_applied"] = "steward_reviewed"
        rows.append(r)
    rows[2]["display_text"] = rows[2]["display_text"].replace("comment", "[NAME] comment")
    rows[7]["display_text"], rows[7]["text_status"] = "", "WITHHELD_PENDING_STEWARD_REDACTION"
    if labelled:
        rows[0]["stance"] = "Support"
    p = tmp_path / name
    _write(p, rows, list(rows[0].keys()))
    return p


@pytest.fixture
def prop_dir(tmp_path):
    v1, v2 = make(tmp_path)
    LT.propose(v1, v2, tmp_path / "out")
    return tmp_path / "out", v1


def test_apply_prefills_a_copy_exactly_and_leaves_every_judgment_to_annotator_a(tmp_path, prop_dir):
    out_dir, v1 = prop_dir
    sheet = _materialised_sheet(tmp_path)
    src = sheet.read_bytes()
    s = LT.apply(out_dir / "preliminary_labels_A.csv", sheet, "annotator_A", tmp_path / "A_prefilled.csv", v1)
    df = read(tmp_path / "A_prefilled.csv")
    assert df.stance.tolist() == LABELS[:7] + [""]                          # withheld row is not pre-filled
    assert set(df.annotator_id[:7]) == {"annotator_A"} and df.annotator_id[7] == ""
    for col in ("confidence", "needs_review", "needs_review_reason", "rationale", "unclear_reason", "exclusion_code"):
        assert (df[col] == "").all(), col
    assert (s["prefilled"], s["not_prefilled"], s["rows_still_incomplete"]) == (7, 1, 7)
    assert s["text_changed_by_redaction"] == 2                               # rows 1 (email) and 2 (name)
    assert sheet.read_bytes() == src                                        # the materialised sheet itself is untouched
    chk = read(tmp_path / "A_prefilled.transfer_check.csv")
    assert chk.text_changed_by_redaction.tolist() == ["no", "yes", "yes", "no", "no", "no", "no", "no_text"]
    assert chk["flags"][3] == "ATTACHMENT;UNCLEAR_NEEDS_REASON" and "unclear_reason" in chk.required_action[3]
    assert MARK not in (tmp_path / "A_prefilled.transfer_check.csv").read_text(encoding="utf-8")
    # once annotator A completes the judgment fields, every pre-filled row validates
    rows = df.to_dict("records")
    for r in rows[:7]:
        r.update(confidence="2", needs_review="no", rationale="confirmed on the approved text")
        if r["stance"] == "Unclear":
            r["unclear_reason"] = "MIXED"
    assert all(S.validate_label_row(r, "mygov") == [] for r in rows)


@pytest.mark.parametrize("case,error", [
    ("b_sheet", "annotator B"), ("labelled", "already carries labels"), ("not_materialised", "not a materialised"),
    ("ids", "item IDs differ"), ("no_id", "annotator-id")])
def test_apply_refusals(tmp_path, prop_dir, case, error):
    out_dir, v1 = prop_dir
    if case == "b_sheet":
        sheet = _materialised_sheet(tmp_path, name="mygov_batch_v2_annotator_B_main_01_with_text.csv")
    elif case == "labelled":
        sheet = _materialised_sheet(tmp_path, labelled=True)
    elif case == "not_materialised":
        sheet = _materialised_sheet(tmp_path)
        read(sheet).drop(columns=["display_text"]).to_csv(sheet, index=False)
    elif case == "ids":
        sheet = _materialised_sheet(tmp_path)
        read(sheet).iloc[:-1].to_csv(sheet, index=False)
    else:
        sheet = _materialised_sheet(tmp_path)
    with pytest.raises(LT.TransferError, match=error):
        LT.apply(out_dir / "preliminary_labels_A.csv", sheet, "" if case == "no_id" else "annotator_A",
                 tmp_path / "A_prefilled.csv", v1)
    assert not (tmp_path / "A_prefilled.csv").exists()


def test_apply_output_is_write_once(tmp_path, prop_dir):
    out_dir, v1 = prop_dir
    sheet = _materialised_sheet(tmp_path)
    LT.apply(out_dir / "preliminary_labels_A.csv", sheet, "annotator_A", tmp_path / "A.csv", v1)
    with pytest.raises(FileExistsError):
        LT.apply(out_dir / "preliminary_labels_A.csv", sheet, "annotator_A", tmp_path / "A.csv", v1)


def test_compare_reports_every_label_annotator_a_changed(tmp_path, prop_dir):
    out_dir, v1 = prop_dir
    LT.apply(out_dir / "preliminary_labels_A.csv", _materialised_sheet(tmp_path), "annotator_A", tmp_path / "A.csv", v1)
    df = read(tmp_path / "A.csv")
    df.loc[0, "stance"] = "Neutral"                                         # A revises a label on the approved text
    df.loc[6, ["stance", "exclusion_code"]] = ["", "OFF_TOPIC"]              # and turns one into an exclusion
    df.to_csv(tmp_path / "A.csv", index=False)
    r = LT.compare(out_dir / "preliminary_labels_A.csv", tmp_path / "A.csv")
    assert (r["changed"], r["now_excluded"], r["unchanged"], r["not_yet_labelled"]) == (2, 1, 5, 1)
    assert [c["item_id"] for c in r["changes"]] == ["MYG2-0050", "MYG2-0056"]
    assert r["changes"][0] == {"item_id": "MYG2-0050", "preliminary": "Support", "now": "Neutral"}
