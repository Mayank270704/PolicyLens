"""First working ML engine (configs/indian_stance/first_model_v1.json): Model A vs Model B, provenance gate,
pilot exclusion, near-duplicate grouping, versioned save/load and batch prediction.
SYNTHETIC DATA ONLY: no result here is a research result."""
import json
import subprocess
import sys

import joblib
import pandas as pd
import pytest

from ml.indian_stance import data_loader, predict, splits, train
from ml.indian_stance.common import REPO_ROOT, sha256_file
from test_indian_training import labelled

CONFIG = REPO_ROOT / "configs" / "indian_stance" / "first_model_v1.json"
TEXT_MARKER = "zqsynth"


def labels_file(tmp_path, df=None, name="labels.csv", manifest=True):
    df = labelled() if df is None else df
    if "annotation_phase" not in df.columns:
        df = df.assign(annotation_phase="main_01")
    p = tmp_path / name
    df.to_csv(p, index=False)
    if manifest:  # what `agreement build-labels` writes beside its output
        p.with_suffix(".manifest.json").write_text(json.dumps(
            {"created_utc": "synthetic", "sha256": sha256_file(p), "rows": len(df)}), encoding="utf-8")
    return p


def cfg():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


# ---- configuration -------------------------------------------------------------------------------------

def test_config_defines_exactly_model_a_and_model_b():
    models = cfg()["models"]
    assert [m["name"] for m in models] == ["model_a_tfidf_word_logreg", "model_b_tfidf_word_linearsvc"]
    assert [m["classifier"]["type"] for m in models] == ["logreg", "linearsvc"]
    for m in models:
        assert m["features"] == "word" and m["word_ngram_range"] == [1, 2]
        assert m["grid"]["class_weight"] == ["balanced"] and len(m["grid"]["C"]) <= 3
    c = cfg()
    assert c["exclude_annotation_phases"] == ["pilot_50"] and c["require_label_manifest"] is True
    assert c["split"]["group_near_duplicates"] is True


# ---- training: compare A and B on validation, save a versioned run ------------------------------------

def test_trains_both_models_selects_on_validation_and_saves_the_run(tmp_path):
    data = labels_file(tmp_path)
    m = train.run(data, CONFIG, tmp_path / "run")
    sel = json.loads((tmp_path / "run" / "selection_results.json").read_text())
    assert {r["model"] for r in sel} == {"model_a_tfidf_word_logreg", "model_b_tfidf_word_linearsvc"} and len(sel) == 6
    assert m["selected"]["model"] in {r["model"] for r in sel}
    assert m["selected"]["val_macro_f1"] == max(r["val_macro_f1"] for r in sel)
    assert m["model_version"].startswith("indian_stance_first_model_v1.") and m["test_evaluations_performed"] == 0
    assert m["class_distribution"] == {"Support": 12, "Oppose": 12, "Neutral": 12, "Unclear": 12}
    assert m["label_provenance"]["matches_label_file"] is True
    meta = json.loads((tmp_path / "run" / "model_metadata.json").read_text())
    assert meta["label_mapping"]["labels"] == ["Support", "Oppose", "Neutral", "Unclear"]
    assert meta["training_data_sha256"] == sha256_file(data) and meta["confidence_reported"] is False
    assert m["config"]["content"]["config_version"] == "indian_stance_first_model_v1"
    model = joblib.load(tmp_path / "run" / "model.joblib")                     # save/load round trip
    assert set(model.predict(["welcome endorse", "withdraw reject"])) <= {"Support", "Oppose", "Neutral", "Unclear"}


def test_default_run_folder_is_versioned_under_models_stance(tmp_path):
    data = labels_file(tmp_path)
    out = train.default_out_dir(cfg(), data)
    assert out == REPO_ROOT / "models" / "stance" / f"indian_stance_first_model_v1.{sha256_file(data)[:8]}"
    train.check_private_output(out)                                            # gitignored: allowed
    assert not out.exists()


# ---- provenance gate and pilot exclusion ---------------------------------------------------------------

def test_label_file_without_a_build_labels_manifest_is_refused(tmp_path):
    data = labels_file(tmp_path, manifest=False)
    with pytest.raises(train.TrainingRefused, match="build-labels"):
        train.run(data, CONFIG, tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_label_file_edited_after_its_manifest_is_refused(tmp_path):
    data = labels_file(tmp_path)
    df = pd.read_csv(data, dtype=str, keep_default_na=False)
    df.loc[0, "stance"] = "Oppose"
    df.to_csv(data, index=False)
    with pytest.raises(train.TrainingRefused, match="differs from its build-labels manifest"):
        train.run(data, CONFIG, tmp_path / "run")


def test_old_protocol_pilot_rows_are_excluded_and_counted(tmp_path):
    pilot = labelled(n_per_class=2).assign(annotation_phase="pilot_50")
    pilot["item_id"] = "P-" + pilot.item_id
    pilot["text_group_id"] = "P-" + pilot.text_group_id
    pilot["text"] = pilot.text + " pilotonly"
    data = labels_file(tmp_path, pd.concat([labelled().assign(annotation_phase="main_01"), pilot], ignore_index=True))
    m = train.run(data, CONFIG, tmp_path / "run")
    assert m["excluded_annotation_phases"] == {"pilot_50": 8} and m["data"]["rows"] == 48
    split_ids = pd.read_csv(tmp_path / "run" / "splits.csv", dtype=str).item_id
    assert not split_ids.str.startswith("P-").any()                           # never in train, val or test


def test_missing_annotation_phase_column_is_refused(tmp_path):
    p = tmp_path / "labels.csv"
    labelled().to_csv(p, index=False)                                         # no annotation_phase column
    p.with_suffix(".manifest.json").write_text(json.dumps({"sha256": sha256_file(p), "rows": 48}), encoding="utf-8")
    with pytest.raises(train.TrainingRefused, match="annotation_phase"):
        train.run(p, CONFIG, tmp_path / "run")


# ---- validation of labels and input ------------------------------------------------------------------------

@pytest.mark.parametrize("column,value,match", [
    ("stance", "Mixed", "Mixed"),                          # the old fifth label is refused
    ("stance", "Undecided", "invalid stance labels"),
    ("stance", "support", "invalid stance labels"),        # exact four labels; no silent case-folding
    ("stance", "positive", "sentiment"),
    ("stance", "", "no stance label"),
    ("text", "", "empty text"),
])
def test_invalid_labels_and_empty_comments_are_refused(tmp_path, column, value, match):
    df = labelled().assign(annotation_phase="main_01")
    df.loc[0, column] = value
    with pytest.raises(data_loader.LabelValidationError, match=match):
        train.run(labels_file(tmp_path, df), CONFIG, tmp_path / "run")


def test_missing_required_columns_are_refused(tmp_path):
    df = labelled().drop(columns=["text_group_id"]).assign(annotation_phase="main_01")
    with pytest.raises(data_loader.LabelValidationError, match="missing required columns"):
        train.run(labels_file(tmp_path, df), CONFIG, tmp_path / "run")


# ---- leakage prevention -------------------------------------------------------------------------------------

def test_near_duplicates_are_joined_into_one_component():
    df = pd.DataFrame({"item_id": ["a", "b", "c"], "text_group_id": ["g1", "g2", "g3"],
                       "text": ["the draft licence should be withdrawn now",
                                "The draft licence should be withdrawn now please",
                                "open data helps small firms grow"]})
    plain, grouped = splits.components(df), splits.components(df, near_dup_threshold=0.8)
    assert plain[0] != plain[1]
    assert grouped[0] == grouped[1] and grouped[0] != grouped[2]


def test_grouped_split_keeps_every_near_duplicate_pair_together():
    df = labelled(n_per_class=20)
    twins = df.copy()
    twins["item_id"] = "T-" + twins.item_id
    twins["text_group_id"] = "T-" + twins.text_group_id                    # different groups: only text links them
    twins["text"] = twins.text + " again"
    both = pd.concat([df, twins], ignore_index=True)
    out = splits.assign_splits(both, seed=7, near_dup_threshold=0.8)
    by_id = dict(zip(out.item_id, out.assigned_split))
    assert all(by_id[i] == by_id["T-" + i] for i in df.item_id)
    assert splits.check_leakage(out, near_dup_threshold=0.8)["near_duplicate_pairs_val_vs_train"] == 0


def test_leakage_checker_also_catches_validation_vs_train_near_duplicates():
    df = pd.DataFrame({"item_id": ["a", "b", "c"], "text_group_id": ["1", "2", "3"], "author_group_id": ["", "", ""],
                       "text": ["withdraw the licence now", "withdraw the licence now please", "metro is great"],
                       "assigned_split": ["train", "val", "test"]})
    with pytest.raises(splits.LeakageError, match="validation and train"):
        splits.check_leakage(df, near_dup_threshold=0.75)


# ---- batch prediction CLI -------------------------------------------------------------------------------------

@pytest.fixture
def run_dir(tmp_path):
    train.run(labels_file(tmp_path), CONFIG, tmp_path / "run")
    return tmp_path / "run"


def test_prediction_without_an_id_column_numbers_the_rows(run_dir, tmp_path, capsys):
    inp = tmp_path / "comments.csv"
    pd.DataFrame({"text": [f"welcome endorse {TEXT_MARKER}{i}" for i in range(7)] + [""]}).to_csv(inp, index=False)
    rc = predict.main(["--run-dir", str(run_dir), "--input", str(inp), "--output", str(tmp_path / "p.csv"),
                       "--text-col", "text", "--chunksize", "3"])
    out = pd.read_csv(tmp_path / "p.csv", dtype=str, keep_default_na=False)
    assert rc == 0 and list(out.columns) == ["row_number", "predicted_stance", "confidence", "needs_review",
                                             "review_reason", "model_version"]
    assert out.row_number.tolist() == [str(i) for i in range(1, 9)]             # numbering continues across chunks
    assert out.review_reason.iloc[-1] == "EMPTY_TEXT" and out.needs_review.iloc[-1] == "yes"
    assert set(out.confidence) == {""}                                       # uncalibrated: confidence left blank
    printed = capsys.readouterr()
    assert TEXT_MARKER not in printed.out + printed.err                       # no comment text in the terminal


def test_prediction_with_a_custom_id_column_and_missing_text_column(run_dir, tmp_path):
    inp = tmp_path / "c.csv"
    pd.DataFrame({"ref": ["r1", "r2"], "body": ["welcome endorse", "withdraw reject"]}).to_csv(inp, index=False)
    s = predict.predict_file(run_dir, inp, tmp_path / "p.csv", id_col="ref", text_col="body")
    out = pd.read_csv(tmp_path / "p.csv", dtype=str, keep_default_na=False)
    assert s["rows"] == 2 and out.comment_id.tolist() == ["r1", "r2"]
    with pytest.raises(predict.PredictionError, match="missing required column"):
        predict.predict_file(run_dir, inp, tmp_path / "p2.csv", text_col="comment_text")


def test_saved_run_reloads_in_a_fresh_python_process(run_dir, tmp_path):
    inp = tmp_path / "c.csv"
    pd.DataFrame({"comment_id": ["x1", "x2"], "comment_text": ["welcome endorse", "withdraw reject"]}).to_csv(inp, index=False)
    predict.predict_file(run_dir, inp, tmp_path / "a.csv")
    code = "import sys; from ml.indian_stance import predict; predict.predict_file(sys.argv[1], sys.argv[2], sys.argv[3])"
    subprocess.run([sys.executable, "-c", code, str(run_dir), str(inp), str(tmp_path / "b.csv")], check=True,
                   cwd=REPO_ROOT, capture_output=True)
    assert (tmp_path / "a.csv").read_text() == (tmp_path / "b.csv").read_text()
