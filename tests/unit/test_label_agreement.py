"""Label-only inter-annotator agreement (agreement.compare-labels): hand-checked kappa, strict item_id matching,
case-only normalisation, read-only inputs, aggregate-only report. SYNTHETIC DATA ONLY."""
import pandas as pd
import pytest

from ml.indian_stance import agreement as AG

S, O, N, U = "Support", "Oppose", "Neutral", "Unclear"
# 20 items, hand-computed below: po = 15/20, pe = (8*8 + 4*3 + 4*5 + 4*4) / 400 = 0.28
A20 = [S] * 8 + [O] * 4 + [N] * 4 + [U] * 4
B20 = [S] * 7 + [U] + [O] * 3 + [N] + [N] * 3 + [U] + [U] * 2 + [S, N]
TEXT_MARKER = "LEAKTEXT synthetic comment body"


def write(path, ids, labels, col, extra_text=True, order=None):
    df = pd.DataFrame({"item_id": ids, col: labels})
    if extra_text:
        df.insert(1, "original_text", [f"{TEXT_MARKER} {i}" for i in range(len(ids))])
        df.insert(2, "redacted_text", "")
    if order is not None:
        df = df.iloc[order]
    df.to_csv(path, index=False)
    return path


def ids(n):
    return [f"MYG2-{i + 1:04d}" for i in range(n)]


def test_hand_computed_kappa_confusion_and_per_class():
    g = AG.label_agreement(A20, B20)
    assert g["observed_agreement"] == 0.75 and g["chance_agreement"] == 0.28
    assert g["cohen_kappa"] == round((0.75 - 0.28) / 0.72, 4) == 0.6528 and g["kappa_formula_check"]
    assert g["confusion_a_rows_b_cols"]["matrix"] == [[7, 0, 0, 1], [0, 3, 1, 0], [0, 0, 3, 1], [1, 0, 1, 2]]
    pc = g["per_class"]
    assert [pc[c]["specific_agreement"] for c in (S, O, N, U)] == [0.875, 0.8571, 0.6667, 0.5]
    assert [pc[c]["precision_b_vs_a"] for c in (S, O, N, U)] == [0.875, 1.0, 0.6, 0.5]
    assert [pc[c]["recall_b_vs_a"] for c in (S, O, N, U)] == [0.875, 0.75, 0.75, 0.5]
    assert all(pc[c]["f1_b_vs_a"] == pc[c]["specific_agreement"] for c in pc)
    d = g["disagreements"]
    assert d["total"] == 5 and sum(x["count"] for x in d["a_to_b"]) == 5
    assert {x["pair"]: x["count"] for x in d["unordered"]} == {"Support / Unclear": 2, "Neutral / Unclear": 2,
                                                                "Oppose / Neutral": 1}
    assert g["min_disagreements_given_marginals"] == 1
    assert g["kappa_max_given_marginals"] == round((0.95 - 0.28) / 0.72, 4)


def test_bootstrap_ci_is_deterministic_and_brackets_kappa():
    g1, g2 = AG.label_agreement(A20, B20), AG.label_agreement(A20, B20)
    lo, hi = g1["cohen_kappa_95ci_bootstrap"]
    assert g1["cohen_kappa_95ci_bootstrap"] == g2["cohen_kappa_95ci_bootstrap"] and lo <= g1["cohen_kappa"] <= hi
    assert AG.label_agreement(A20[:9], B20[:9])["cohen_kappa_95ci_bootstrap"] is None      # too few for a CI


def test_end_to_end_matches_by_item_id_not_row_order_and_leaves_inputs_untouched(tmp_path):
    a = write(tmp_path / "a.csv", ids(20), [x.lower() for x in A20], "human_label")
    shuffled = list(reversed(range(20)))
    b = write(tmp_path / "b.csv", ids(20), [x.upper() if i % 2 else x for i, x in enumerate(B20)], "stance",
              order=shuffled)
    before = (a.read_bytes(), b.read_bytes())
    out = tmp_path / "report.md"
    rc = AG.main(["compare-labels", "--a", str(a), "--a-label-col", "human_label", "--b", str(b), "--b-label-col",
                  "stance", "--expect-n", "20", "--out", str(out), "--note", "synthetic context note"])
    assert rc == 0 and (a.read_bytes(), b.read_bytes()) == before
    res = AG.compare_labels(a, "human_label", b, "stance", 20)
    assert res["agreement"]["cohen_kappa"] == 0.6528                  # same as the aligned hand-computed case
    assert res["inputs"]["A"]["case_normalised_rows"] == 20 and res["inputs"]["B"]["case_normalised_rows"] == 10
    assert res["inputs"]["A"]["columns_read"] == ["item_id", "human_label"]
    md = out.read_text(encoding="utf-8")
    assert TEXT_MARKER not in md and "LEAKTEXT" not in md                # no comment text in the report
    assert "0.653" in md and "Confusion matrix" in md and "synthetic context note" in md
    assert "MYG2-0001 … MYG2-0020" in md
    with pytest.raises(FileExistsError):
        AG.write_label_report(res, out, "again")


def test_read_label_column_returns_two_columns_only(tmp_path):
    p = write(tmp_path / "a.csv", ids(3), ["support", "oppose", "neutral"], "human_label")
    df, header = AG.read_label_column(p, "human_label")
    assert list(df.columns) == ["item_id", "label"] and "original_text" in header
    assert TEXT_MARKER not in df.to_csv()


@pytest.mark.parametrize("case,match", [
    ("dup_a", "duplicate item_id"), ("missing_b", "in A but not in B"), ("extra_b", "in B but not in A"),
    ("blank_id", "blank item_id"), ("expect", "expected exactly 21"),
])
def test_strict_matching_refusals(tmp_path, case, match):
    a_ids, b_ids, a_lab, b_lab = ids(20), ids(20), list(A20), list(B20)
    expect = 20
    if case == "dup_a":
        a_ids[1] = a_ids[0]
    elif case == "missing_b":
        b_ids, b_lab = b_ids[:-1], b_lab[:-1]
    elif case == "extra_b":
        b_ids, b_lab = b_ids + ["MYG2-0099"], b_lab + [S]
    elif case == "blank_id":
        a_ids[0] = ""
    else:
        expect = 21
    a = write(tmp_path / "a.csv", a_ids, a_lab, "human_label")
    b = write(tmp_path / "b.csv", b_ids, b_lab, "stance")
    with pytest.raises(AG.AgreementError, match=match):
        AG.compare_labels(a, "human_label", b, "stance", expect)
    assert AG.main(["compare-labels", "--a", str(a), "--a-label-col", "human_label", "--b", str(b), "--b-label-col",
                    "stance", "--expect-n", str(expect), "--out", str(tmp_path / "r.md")]) == 2
    assert not (tmp_path / "r.md").exists()


@pytest.mark.parametrize("bad,match", [
    ("Mixed", "'Mixed' is not a stance label"), ("positive", "'positive' is not a stance label"),
    ("", "blank label"), (" Support", "whitespace"), ("4", "'4' is not a stance label"),
])
def test_only_letter_case_is_normalised(tmp_path, bad, match):
    b_lab = list(B20)
    b_lab[3] = bad
    a = write(tmp_path / "a.csv", ids(20), A20, "human_label")
    b = write(tmp_path / "b.csv", ids(20), b_lab, "stance")
    with pytest.raises(AG.AgreementError, match=match) as e:
        AG.compare_labels(a, "human_label", b, "stance", 20)
    assert "MYG2-0004" in str(e.value)


def test_long_invalid_value_is_not_echoed(tmp_path):
    b_lab = list(B20)
    b_lab[0] = f"{TEXT_MARKER} pasted into the label column by mistake"
    a = write(tmp_path / "a.csv", ids(20), A20, "human_label")
    b = write(tmp_path / "b.csv", ids(20), b_lab, "stance")
    with pytest.raises(AG.AgreementError) as e:
        AG.compare_labels(a, "human_label", b, "stance")
    assert "LEAKTEXT" not in str(e.value) and "not shown" in str(e.value)


def test_missing_label_column_or_file_is_refused(tmp_path):
    a = write(tmp_path / "a.csv", ids(20), A20, "human_label")
    b = write(tmp_path / "b.csv", ids(20), B20, "label")
    with pytest.raises(AG.AgreementError, match=r"missing required column\(s\) \['stance'\]"):
        AG.compare_labels(a, "human_label", b, "stance")
    with pytest.raises(AG.AgreementError, match="file not found"):
        AG.compare_labels(tmp_path / "nope.csv", "human_label", b, "label")


def test_undefined_precision_is_reported_as_na(tmp_path):
    a_lab = [S] * 10 + [O] * 5 + [N] * 5
    b_lab = [S] * 10 + [N] * 5 + [N] * 5          # B never says Oppose
    g = AG.label_agreement(a_lab, b_lab)
    assert g["per_class"][O]["precision_b_vs_a"] is None and g["per_class"][O]["recall_b_vs_a"] == 0.0
    assert g["per_class"][U]["specific_agreement"] is None            # neither used Unclear
    res = {"created_utc": "t", "agreement": g, "matching": {"matched_items": 20, "unique_ids_a": 20, "unique_ids_b": 20,
           "missing_in_a": 0, "missing_in_b": 0, "duplicates": 0, "item_ids": ids(20)},
           "inputs": {s: {"path": "x", "label_column": "c", "rows": 20, "sha256": "0", "unchanged_after_analysis": True,
                          "raw_label_values": {}, "case_normalised_rows": 0, "annotation_metadata_columns_present": []}
                      for s in "AB"}}
    md = AG.render_label_report(res, "t")
    assert "| Oppose | 5 | 0 | 0 | 0.000 | n/a | 0.000 | 0.000 |" in md
    assert "| Unclear | 0 | 0 | 0 | n/a | n/a | n/a | n/a |" in md


def test_interpretation_follows_the_interval():
    base = {"created_utc": "t", "matching": {"matched_items": 20, "unique_ids_a": 20, "unique_ids_b": 20,
            "missing_in_a": 0, "missing_in_b": 0, "duplicates": 0, "item_ids": ids(20)},
            "inputs": {s: {"path": "x", "label_column": "c", "rows": 20, "sha256": "0", "unchanged_after_analysis": True,
                           "raw_label_values": {}, "case_normalised_rows": 0, "annotation_metadata_columns_present": ["annotator_id"]}
                       for s in "AB"}}
    spans = AG.render_label_report({**base, "agreement": AG.label_agreement(A20, B20)}, "t")
    assert "does **not** establish that agreement meets it" in spans
    perfect = AG.render_label_report({**base, "agreement": AG.label_agreement(A20, A20)}, "t")
    assert "whole interval is at or above" in perfect and "almost perfect" in perfect
    assert "cannot be verified from the file" not in perfect           # metadata present -> no such caveat
