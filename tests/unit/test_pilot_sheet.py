"""Annotator B pilot sheet: identical item IDs and order to A's pilot, no label/text leakage, A's file untouched.
SYNTHETIC DATA ONLY."""
from pathlib import Path

import pandas as pd
import pytest

from ml.indian_stance import annotation_schema as S
from ml.indian_stance import materialize_text, pilot_sheet
from test_indian_data_prep import _mygov_batch, source_root  # noqa: F401  (fixture re-export)

N, PILOT = 60, 10
LEAK_MARKERS = ["LEAKSTANCE", "LEAKRATIONALE", "LEAKTEXT", "LEAKREVIEWER", "LEAKNOTE"]


def base_sheet(path, labelled=False):
    rows = []
    for i in range(N):
        r = {f: "" for f in S.MYGOV_BATCH_FIELDS}
        r.update({"item_id": f"MYG2-{i + 1:04d}", "source": "mygov", "batch_version": "mygov_batch_v2_PROPOSED",
                  "annotation_order": str(i + 1), "legacy_annotation_batch": "pilot_50" if i < PILOT else "main",
                  "representative_comment_id": str(1000 + i), "member_comment_ids": str(1000 + i), "group_size": "1",
                  "pii_handling": "NONE", "normalised_text_sha256": f"h{i}", "text_status": S.TEXT_STATUS_PENDING,
                  "stance_target": S.MYGOV_STANCE_TARGET})
        rows.append(r)
    df = pd.DataFrame(rows, columns=S.MYGOV_BATCH_FIELDS).sample(frac=1, random_state=3)   # file order shuffled
    if labelled:
        df.iloc[0, df.columns.get_loc("stance")] = "Support"
    df.to_csv(path, index=False)
    return path


def a_labelled_reference(path, ids=None, orders=None):
    """Mimics A's labelled pilot workbench: labels, rationale, original text and reviewer fields, all marked."""
    ids = ids or [f"MYG2-{i + 1:04d}" for i in range(PILOT)]
    orders = orders or list(range(1, len(ids) + 1))
    pd.DataFrame({"item_id": ids, "annotation_order": orders,
                  "original_text": [f"LEAKTEXT synthetic comment {i}" for i in range(len(ids))],
                  "suggested_redaction": "LEAKTEXT", "redacted_text": "", "status": "PENDING",
                  "reviewed_by": "LEAKREVIEWER", "reviewer_note": "LEAKNOTE",
                  "human_label": ["support", "oppose"] * (len(ids) // 2) + ["unclear"] * (len(ids) % 2),
                  "stance": "LEAKSTANCE", "rationale": "LEAKRATIONALE", "confidence": "3"}).to_csv(path, index=False)
    return path


@pytest.fixture
def files(tmp_path):
    return {"a": base_sheet(tmp_path / "base_A.csv"), "b": base_sheet(tmp_path / "base_B.csv"),
            "ref": a_labelled_reference(tmp_path / "review_workbench_labeled.csv")}


def make(files, tmp_path, **kw):
    return pilot_sheet.prepare(kw.pop("ref", files["ref"]), tmp_path / kw.pop("out", "out"),
                               kw.pop("b", files["b"]), kw.pop("a", files["a"]), **kw)


def test_b_sheet_has_identical_ids_and_order(files, tmp_path):
    res = make(files, tmp_path)
    b = pd.read_csv(res["output"], dtype=str, keep_default_na=False)
    ref = pd.read_csv(files["ref"], dtype=str, keep_default_na=False)
    assert res["rows"] == PILOT == len(b)
    assert b.item_id.tolist() == ref.item_id.tolist()
    assert b.annotation_order.tolist() == ref.annotation_order.tolist() == [str(i) for i in range(1, PILOT + 1)]
    assert res["checks"] == {"reference_a_vs_b": True, "base_a_vs_b": True}
    assert set(b.legacy_annotation_batch) == {"pilot_50"}


def test_no_label_rationale_text_or_reviewer_leakage(files, tmp_path):
    res = make(files, tmp_path)
    b = pd.read_csv(res["output"], dtype=str, keep_default_na=False)
    assert list(b.columns) == S.MYGOV_BATCH_FIELDS                       # nothing from A's file was added
    for f in S.label_fields("mygov"):
        assert (b[f] == "").all(), f
    raw = Path(res["output"]).read_text(encoding="utf-8")
    manifest = (tmp_path / "out" / "manifest.json").read_text(encoding="utf-8")
    for marker in LEAK_MARKERS:
        assert marker not in raw and marker not in manifest, marker
    cells = {v.lower() for v in b.to_numpy().ravel()}
    assert not cells & {"support", "oppose", "neutral", "unclear"}       # A's human_label values never copied
    assert "display_text" not in b.columns and "original_text" not in b.columns


def test_a_reference_file_is_not_modified(files, tmp_path):
    before = files["ref"].read_bytes()
    make(files, tmp_path)
    assert files["ref"].read_bytes() == before


@pytest.mark.parametrize("case", ["missing_id", "extra_id", "reordered", "order_values"])
def test_mismatched_reference_is_refused(files, tmp_path, case):
    ids = [f"MYG2-{i + 1:04d}" for i in range(PILOT)]
    orders = list(range(1, PILOT + 1))
    if case == "missing_id":
        ids, orders = ids[:-1], orders[:-1]
    elif case == "extra_id":
        ids, orders = ids + ["MYG2-0011"], orders + [11]
    elif case == "reordered":
        ids[0], ids[1] = ids[1], ids[0]
    else:
        orders = [o + 1 for o in orders]
    ref = a_labelled_reference(tmp_path / f"ref_{case}.csv", ids, orders)
    with pytest.raises(pilot_sheet.PilotSheetError, match="differ"):
        make(files, tmp_path, ref=ref)
    assert not (tmp_path / "out").exists()


def test_labelled_base_sheet_for_b_is_refused(files, tmp_path):
    bad = base_sheet(tmp_path / "base_B_labelled.csv", labelled=True)
    with pytest.raises(pilot_sheet.PilotSheetError, match="already carries labels"):
        make(files, tmp_path, b=bad)


def test_b_sheet_disagreeing_with_a_base_sheet_is_refused(files, tmp_path):
    a = pd.read_csv(files["a"], dtype=str, keep_default_na=False)
    a.loc[a.item_id == "MYG2-0011", "legacy_annotation_batch"] = "pilot_50"
    a.to_csv(tmp_path / "base_A_other.csv", index=False)
    with pytest.raises(pilot_sheet.PilotSheetError, match="base_a_vs_b"):
        make(files, tmp_path, a=tmp_path / "base_A_other.csv")


def test_output_is_write_once(files, tmp_path):
    make(files, tmp_path)
    with pytest.raises(FileExistsError):
        make(files, tmp_path)


def test_cli_refuses_with_clear_message(files, tmp_path, capsys):
    rc = pilot_sheet.main(["--reference-a", str(tmp_path / "nope.csv"), "--out-dir", str(tmp_path / "o")])
    assert rc == 2 and "[REFUSED]" in capsys.readouterr().err


def test_text_is_added_later_only_through_the_gate_and_ids_still_match(source_root, tmp_path, monkeypatch):  # noqa: F811
    """B's metadata-only pilot sheet can later receive text ONLY via materialize_text (steward-reviewed text)."""
    out = _mygov_batch(source_root, tmp_path)
    a_base, b_base = out / "mygov_batch_v2_annotator_A.csv", out / "mygov_batch_v2_annotator_B.csv"
    ref = tmp_path / "ref.csv"
    pd.read_csv(a_base, dtype=str, keep_default_na=False).query("legacy_annotation_batch == 'pilot_50'")[
        ["item_id", "annotation_order"]].to_csv(ref, index=False)
    res = pilot_sheet.prepare(ref, tmp_path / "b_pilot", b_base, a_base)
    b_pilot = pd.read_csv(res["output"], dtype=str, keep_default_na=False)
    assert "someone@example.org" not in open(res["output"], encoding="utf-8").read()
    monkeypatch.setattr(materialize_text, "is_gitignored", lambda p: True)
    with pytest.raises(materialize_text.MaterializeError, match="selected items"):   # no steward text -> no text
        materialize_text.materialize(Path(res["output"]), tmp_path / "m", source_root, subset="pilot_50")
    st = tmp_path / "steward.csv"
    pd.DataFrame({"item_id": b_pilot.item_id, "redacted_text": "Synthetic approved text"}).to_csv(st, index=False)
    materialize_text.materialize(Path(res["output"]), tmp_path / "m", source_root, st,
                                 subset="pilot_50")
    m = pd.read_csv(next((tmp_path / "m").glob("*_with_text.csv")), dtype=str, keep_default_na=False)
    assert m.item_id.tolist() == b_pilot.item_id.tolist() and set(m.display_text) == {"Synthetic approved text"}
