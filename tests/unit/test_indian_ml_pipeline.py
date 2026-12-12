"""End-to-end ML pipeline: preprocessing, training artefacts, calibration gate, persistence across a Python restart,
batch prediction, evaluation report, agreement/adjudication, label building and batch selection.
SYNTHETIC DATA ONLY: no real comment appears in these fixtures."""
import json
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from ml.indian_stance import agreement, evaluate, materialize_text, predict, report, train
from ml.indian_stance.common import REPO_ROOT
from ml.indian_stance.data_loader import load_labelled
from ml.indian_stance.modeling import build_pipeline, review_flags
from ml.indian_stance.preprocess import clean_input_rows, normalise_for_model
from test_indian_training import VOCAB, labelled, save

V2 = REPO_ROOT / "configs" / "indian_stance" / "baseline_v2.json"
LABELS = ["Support", "Oppose", "Neutral", "Unclear"]


def cfg_file(tmp_path, calibration=False, cal_min=30):
    cfg = json.loads(V2.read_text(encoding="utf-8"))
    cfg["models"] = cfg["models"][:1] + cfg["models"][2:3]        # one LogReg + one LinearSVC
    for m in cfg["models"]:
        m["grid"] = {k: v[:1] for k, v in m["grid"].items()}
    cfg["calibration"] = {**cfg["calibration"], "enabled": calibration, "min_per_class_train": cal_min}
    p = tmp_path / f"cfg_{calibration}_{cal_min}.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return p


@pytest.fixture
def run(tmp_path):
    data = save(labelled(), tmp_path)
    m = train.run(data, cfg_file(tmp_path), tmp_path / "run")
    return {"dir": tmp_path / "run", "data": data, "manifest": m}


def comments(tmp_path, rows, name="comments.csv"):
    p = tmp_path / name
    pd.DataFrame(rows).to_csv(p, index=False)
    return p


def cue_comments():
    """One clearly-cued synthetic comment per class (new tokens, so not copies of training rows)."""
    return [{"comment_id": f"c{i}", "comment_text": f"{w.split()[0]} {w.split()[1]} {w.split()[3]} zz{i}"}
            for i, w in enumerate(VOCAB.values())]


# ---- preprocessing ---------------------------------------------------------------

def test_normalisation_is_light_and_keeps_negation():
    assert normalise_for_model("  The  ﬁle\n\tIS   fine ") == "the file is fine"
    assert normalise_for_model("We DON’T accept; can't agree") == "we do not accept; ca not agree"
    assert normalise_for_model("mail [EMAIL] now") == "mail phemail now"
    assert normalise_for_model(None) == "" and normalise_for_model(float("nan")) == ""


def test_vectoriser_keeps_negations_policy_terms_and_devanagari():
    cfg = json.loads(V2.read_text(encoding="utf-8"))
    pipe = build_pipeline(cfg["models"][0], {"C": 1.0, "min_df": 1, "class_weight": None}, 1)
    texts = ["do not adopt clause 4", "never no licence", "मुझे यह पसंद नहीं", "open data licence good"]
    pipe.fit(texts, ["Oppose", "Oppose", "Oppose", "Support"])
    vocab = pipe.named_steps["features"].vocabulary_
    assert {"not", "no", "never", "licence", "clause", "नहीं", "पसंद", "do not"} <= set(vocab)


def test_clean_input_rows_flags_but_keeps_bad_rows():
    df = pd.DataFrame({"comment_id": ["a", "", "c"], "comment_text": ["fine text", "x y", "   "]})
    out, s = clean_input_rows(df, "comment_id", "comment_text")
    assert list(out._problem) == ["", "MISSING_ID", "EMPTY_TEXT"] and s == {"rows": 3, "usable": 1, "empty_text": 1, "missing_id": 1}
    with pytest.raises(ValueError, match="missing required column"):
        clean_input_rows(df.rename(columns={"comment_text": "text"}), "comment_id", "comment_text")


# ---- training artefacts ------------------------------------------------------------------

def test_training_writes_versioned_artefacts_without_text(run):
    d = run["dir"]
    for f in ("model.joblib", "model_metadata.json", "label_mapping.json", "run_manifest.json", "splits.csv",
              "selection_results.json", "validation_report.json", "validation_errors.csv"):
        assert (d / f).is_file(), f
    meta = json.loads((d / "model_metadata.json").read_text(encoding="utf-8"))
    assert meta["model_version"].startswith("indian_stance_baseline_v2.") and len(meta["training_data_sha256"]) == 64
    assert meta["label_mapping"]["labels"] == LABELS and meta["confidence_reported"] is False
    assert meta["review_policy"]["basis"] == "uncalibrated_decision_margin" and meta["calibration"]["applied"] is False
    val = json.loads((d / "validation_report.json").read_text(encoding="utf-8"))["metrics"]
    assert {"accuracy", "macro_f1", "weighted_f1", "per_class", "confusion_matrix", "classification_report"} <= set(val)
    assert set(val["per_class"]) == set(LABELS)
    names = {r["model"] for r in json.loads((d / "selection_results.json").read_text())}
    assert names == {"tfidf_word_logreg", "tfidf_word_linearsvc"}       # both baselines compared on validation
    errs = (d / "validation_errors.csv").read_text(encoding="utf-8")
    assert "welcome" not in errs and "withdraw" not in errs              # IDs and labels only


def test_same_data_same_config_gives_same_model_version_and_predictions(tmp_path, run):
    m2 = train.run(run["data"], cfg_file(tmp_path), tmp_path / "run2")
    assert m2["model_version"] == run["manifest"]["model_version"] and m2["selected"] == run["manifest"]["selected"]
    inp = comments(tmp_path, cue_comments())
    a = predict.predict_file(run["dir"], inp, tmp_path / "p1.csv")
    b = predict.predict_file(tmp_path / "run2", inp, tmp_path / "p2.csv")
    assert (tmp_path / "p1.csv").read_text() == (tmp_path / "p2.csv").read_text() and a["by_stance"] == b["by_stance"]


def test_calibration_only_with_enough_data(tmp_path):
    few = train.run(save(labelled(), tmp_path), cfg_file(tmp_path, calibration=True), tmp_path / "few")
    assert few["calibration"]["applied"] is False and "skipped" in few["calibration"]["reason"]
    many = train.run(save(labelled(n_per_class=50), tmp_path, "many.csv"), cfg_file(tmp_path, calibration=True),
                     tmp_path / "many")
    assert many["calibration"]["applied"] and many["calibration"]["method"] == "sigmoid"
    meta = json.loads((tmp_path / "many" / "model_metadata.json").read_text(encoding="utf-8"))
    assert meta["review_policy"]["basis"] == "calibrated_probability" and meta["confidence_reported"]
    assert 0 <= meta["calibration"]["val_expected_calibration_error"] <= 1
    predict.predict_file(tmp_path / "many", comments(tmp_path, cue_comments()), tmp_path / "pc.csv")
    conf = pd.read_csv(tmp_path / "pc.csv", dtype=str).confidence.astype(float)
    assert conf.between(0, 1).all()


def test_refuses_model_output_where_git_could_track_it(tmp_path):
    target = REPO_ROOT / "docs" / "probe_model_run"
    with pytest.raises(train.TrainingRefused, match="not gitignored"):
        train.run(save(labelled(), tmp_path), cfg_file(tmp_path), target)
    assert not target.exists()


def test_check_only_reports_readiness_and_writes_nothing(tmp_path, capsys):
    ok = save(labelled(), tmp_path, "ok.csv")
    assert train.main(["--data", str(ok), "--config", str(cfg_file(tmp_path)), "--check-only"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["ready_to_train"] and rep["data_sufficiency_warnings"]      # 12/class is "ready" but thin
    thin = save(labelled(n_per_class=4), tmp_path, "thin.csv")
    assert train.main(["--data", str(thin), "--config", str(cfg_file(tmp_path)), "--check-only"]) == 3
    assert "too few" in json.loads(capsys.readouterr().out)["blockers"][0]
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == []


def test_refuses_when_test_split_lacks_a_class(tmp_path):
    df = labelled()
    df.loc[df.stance == "Support", "split"] = ["locked_test"] * 3 + [""] * 9   # locked test: Support only
    with pytest.raises(train.TrainingRefused, match="test split lacks a class"):
        train.run(save(df, tmp_path), cfg_file(tmp_path), tmp_path / "r")


# ---- persistence + prediction ---------------------------------------------------------------

def test_model_reloads_in_a_fresh_python_process(run, tmp_path):
    inp = comments(tmp_path, cue_comments())
    predict.predict_file(run["dir"], inp, tmp_path / "in_process.csv")
    code = ("import sys; from ml.indian_stance import predict; "
            "predict.predict_file(sys.argv[1], sys.argv[2], sys.argv[3])")
    subprocess.run([sys.executable, "-c", code, str(run["dir"]), str(inp), str(tmp_path / "fresh.csv")],
                   check=True, cwd=REPO_ROOT, capture_output=True)
    assert (tmp_path / "fresh.csv").read_text() == (tmp_path / "in_process.csv").read_text()


def test_prediction_output_format_and_all_four_classes(run, tmp_path):
    s = predict.predict_file(run["dir"], comments(tmp_path, cue_comments()), tmp_path / "p.csv")
    out = pd.read_csv(tmp_path / "p.csv", dtype=str, keep_default_na=False)
    assert list(out.columns) == ["comment_id", "predicted_stance", "confidence", "needs_review", "review_reason", "model_version"]
    assert sorted(out.predicted_stance) == sorted(LABELS) and s["by_stance"] == {k: 1 for k in LABELS}
    assert set(out.confidence) == {""}                                 # uncalibrated: no confidence claimed
    assert set(out.needs_review) <= {"yes", "no"} and set(out.model_version) == {run["manifest"]["model_version"]}
    assert ((out.needs_review == "yes") == (out.review_reason == "LOW_MODEL_CERTAINTY")).all()


def test_text_is_only_copied_on_request(run, tmp_path):
    inp = comments(tmp_path, cue_comments())
    predict.predict_file(run["dir"], inp, tmp_path / "no_text.csv")
    assert "zz0" not in (tmp_path / "no_text.csv").read_text(encoding="utf-8")
    predict.predict_file(run["dir"], inp, tmp_path / "with_text.csv", include_text=True)
    assert "comment_text" in pd.read_csv(tmp_path / "with_text.csv").columns
    with pytest.raises(predict.PredictionError, match="not gitignored"):
        predict.predict_file(run["dir"], inp, REPO_ROOT / "reports" / "probe_predictions.csv", include_text=True)
    assert not (REPO_ROOT / "reports" / "probe_predictions.csv").exists()


def test_unusable_rows_are_kept_and_flagged(run, tmp_path):
    rows = cue_comments() + [{"comment_id": "e1", "comment_text": "   "}, {"comment_id": "", "comment_text": "welcome"}]
    s = predict.predict_file(run["dir"], comments(tmp_path, rows), tmp_path / "p.csv")
    out = pd.read_csv(tmp_path / "p.csv", dtype=str, keep_default_na=False)
    assert s["rows"] == 6 and s["predicted"] == 4
    bad = out.tail(2)
    assert list(bad.review_reason) == ["EMPTY_TEXT", "MISSING_ID"] and set(bad.predicted_stance) == {""}
    assert set(bad.needs_review) == {"yes"}


@pytest.mark.parametrize("case,match", [("columns", "missing required column"), ("dup", "duplicate comment_id"),
                                        ("missing_file", "not found")])
def test_malformed_input_is_refused_without_output(run, tmp_path, case, match):
    if case == "columns":
        inp = comments(tmp_path, [{"id": "a", "text": "welcome"}])
    elif case == "dup":
        inp = comments(tmp_path, cue_comments() + cue_comments()[:1])
    else:
        inp = tmp_path / "nope.csv"
    with pytest.raises(predict.PredictionError, match=match):
        predict.predict_file(run["dir"], inp, tmp_path / "p.csv", chunksize=2)
    assert not (tmp_path / "p.csv").exists() and not (tmp_path / "p.csv.partial").exists()


def test_output_is_write_once_and_chunking_does_not_change_results(run, tmp_path):
    inp = comments(tmp_path, cue_comments() * 1 + [{"comment_id": f"x{i}", "comment_text": f"welcome endorse x{i}"}
                                                    for i in range(20)])
    predict.predict_file(run["dir"], inp, tmp_path / "big.csv", chunksize=5000)
    predict.predict_file(run["dir"], inp, tmp_path / "small.csv", chunksize=3)
    assert (tmp_path / "big.csv").read_text() == (tmp_path / "small.csv").read_text()
    with pytest.raises(predict.PredictionError, match="write-once"):
        predict.predict_file(run["dir"], inp, tmp_path / "big.csv")


def test_tampered_model_is_refused(run, tmp_path):
    with open(run["dir"] / "model.joblib", "ab") as f:
        f.write(b"tamper")
    with pytest.raises(predict.PredictionError, match="hash"):
        predict.predict_file(run["dir"], comments(tmp_path, cue_comments()), tmp_path / "p.csv")


def test_low_certainty_is_not_the_unclear_class():
    scores = np.array([[0.0, 0.0, 0.0, 5.0],      # confident Unclear -> not flagged
                       [1.0, 0.95, 0.0, 0.0]])    # Support by a hair -> flagged
    flags, _ = review_flags(scores, {"basis": "uncalibrated_decision_margin", "margin_threshold": 0.5})
    assert flags.tolist() == [False, True]
    flags, _ = review_flags(np.array([[0.1, 0.1, 0.1, 0.7]]), {"basis": "calibrated_probability", "min_probability": 0.6})
    assert flags.tolist() == [False]


def test_predict_cli_accepts_model_path(run, tmp_path, capsys):
    rc = predict.main(["--model", str(run["dir"] / "model.joblib"), "--input", str(comments(tmp_path, cue_comments())),
                       "--output", str(tmp_path / "cli.csv")])
    assert rc == 0 and json.loads(capsys.readouterr().out)["rows"] == 4
    assert predict.main(["--run-dir", str(tmp_path / "missing"), "--input", "x.csv", "--output", "y.csv"]) == 2


# ---- evaluation report ------------------------------------------------------------------------

def test_evaluate_cli_and_aggregate_report(run, tmp_path):
    assert "Not evaluated yet" in report.render(run["dir"])
    rep = tmp_path / "reports" / "ML_TEST.md"
    rc = evaluate.main(["--model", str(run["dir"] / "model.joblib"), "--data", str(run["data"]), "--report", str(rep)])
    assert rc == 0
    md = rep.read_text(encoding="utf-8")
    assert "Locked test" in md and "macro-F1" in md and "Confusion matrix" in md
    assert "Sup0" not in md and "welcome" not in md                   # no item IDs, no text
    tm = json.loads((run["dir"] / "test_evaluation" / "test_metrics.json").read_text(encoding="utf-8"))
    assert "top_confusions_true_to_pred" in tm["overall"]
    assert evaluate.main(["--run-dir", str(run["dir"]), "--data", str(run["data"])]) == 2      # single use


# ---- agreement, adjudication, label building -------------------------------------------------

def sheet(tmp_path, name, annotator, decisions, phase=None, texts=None, needs=None):
    rows = []
    for i, d in enumerate(decisions):
        excl = d.startswith("EXCLUDE:")
        stance = "" if excl else d
        rows.append({"item_id": f"MYG2-{i + 1:04d}", "source": "mygov", "annotation_order": str(i + 1),
                     "legacy_annotation_batch": (phase or ["pilot_50"] * len(decisions))[i],
                     "normalised_text_sha256": f"hash{i}", "text_status": "MATERIALISED",
                     "display_text": (texts or [f"synthetic comment {i}"] * len(decisions))[i] if texts else f"synthetic comment {i}",
                     "exclusion_code": d.split(":")[1] if excl else "", "stance": stance,
                     "unclear_reason": "MIXED" if stance == "Unclear" else "", "confidence": "2",
                     "needs_review": (needs or ["no"] * len(decisions))[i],
                     "needs_review_reason": "BORDERLINE" if needs and needs[i] == "yes" else "",
                     "rationale": "synthetic rationale for test", "annotator_id": annotator,
                     "clause_referenced": "", "concern_type": "", "requested_action": ""})
    p = tmp_path / f"{name}.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    return p


A_DEC = ["Support"] * 6 + ["Oppose"] * 6 + ["Neutral"] * 4 + ["Unclear"] * 3 + ["EXCLUDE:OFF_TOPIC"]
B_DEC = ["Support"] * 5 + ["Neutral"] + ["Oppose"] * 6 + ["Neutral"] * 3 + ["Unclear"] + ["Unclear"] * 3 + ["EXCLUDE:OFF_TOPIC"]


def test_perfect_agreement_needs_no_adjudication(tmp_path):
    a, b = sheet(tmp_path, "a", "ann_A", A_DEC), sheet(tmp_path, "b", "ann_B", A_DEC)
    s = agreement.measure([a], [b], tmp_path / "agr")
    assert s["agreement"]["observed_agreement"] == 1.0 and s["agreement"]["cohen_kappa_decisions"] == 1.0
    assert s["adjudication"]["items"] == 0


def test_disagreements_and_review_flags_go_to_adjudication(tmp_path):
    needs = ["no"] * 20
    needs[0] = "yes"                                    # agreed, but flagged by A
    a, b = sheet(tmp_path, "a", "ann_A", A_DEC, needs=needs), sheet(tmp_path, "b", "ann_B", B_DEC)
    s = agreement.measure([a], [b], tmp_path / "agr")
    assert s["agreement"]["observed_agreement"] == 0.9 and 0 < s["agreement"]["cohen_kappa_decisions"] < 1
    assert s["adjudication"]["by_reason"] == {"DISAGREEMENT": 2, "NEEDS_REVIEW_FLAG": 1}
    lo, hi = s["agreement"]["cohen_kappa_decisions_95ci_bootstrap"]
    assert lo <= s["agreement"]["cohen_kappa_decisions"] <= hi
    md = (tmp_path / "agr" / "agreement.md").read_text(encoding="utf-8")
    assert "synthetic comment" not in md and "Cohen's kappa" in md
    assert agreement.measure([a], [b], tmp_path / "agr2")["agreement"] == s["agreement"]   # deterministic CI


def test_same_person_on_both_sides_is_refused(tmp_path):
    a, b = sheet(tmp_path, "a", "ann_A", A_DEC), sheet(tmp_path, "b", "ann_A", A_DEC)
    with pytest.raises(agreement.AgreementError, match="different people"):
        agreement.measure([a], [b], tmp_path / "agr")


def test_different_text_shown_to_annotators_is_refused(tmp_path):
    a = sheet(tmp_path, "a", "ann_A", A_DEC)
    b = sheet(tmp_path, "b", "ann_B", A_DEC, texts=[f"other text {i}" for i in range(20)])
    with pytest.raises(agreement.AgreementError, match="different text"):
        agreement.measure([a], [b], tmp_path / "agr")


def test_invalid_annotation_is_refused(tmp_path):
    a, b = sheet(tmp_path, "a", "ann_A", ["Positive"] + A_DEC[1:]), sheet(tmp_path, "b", "ann_B", A_DEC)
    with pytest.raises(agreement.AgreementError, match="invalid annotation"):
        agreement.measure([a], [b], tmp_path / "agr")


def _fill_adjudication(tmp_path, adj_path, adjudicator="ann_C"):
    adj = pd.read_csv(adj_path, dtype=str, keep_default_na=False)
    adj["adjudicated_stance"] = ["Support", "Neutral", "Support"][: len(adj)]
    adj["adjudicator_id"] = adjudicator
    out = tmp_path / "adjudicated.csv"
    adj.to_csv(out, index=False)
    return out


def test_build_labels_requires_adjudication_then_passes_training_checks(tmp_path):
    needs = ["no"] * 20
    needs[0] = "yes"
    a, b = sheet(tmp_path, "a", "ann_A", A_DEC, needs=needs), sheet(tmp_path, "b", "ann_B", B_DEC)
    agreement.measure([a], [b], tmp_path / "agr")
    with pytest.raises(agreement.AgreementError, match="needs a human adjudication"):
        agreement.build_labels([a], [b], None, tmp_path / "labels.csv")
    blank = tmp_path / "agr" / "adjudication_sheet.csv"
    with pytest.raises(agreement.AgreementError, match="incomplete"):
        agreement.build_labels([a], [b], _fill_adjudication(tmp_path, blank, adjudicator=""), tmp_path / "labels.csv")
    assert not (tmp_path / "labels.csv").exists()
    s = agreement.build_labels([a], [b], _fill_adjudication(tmp_path, blank), tmp_path / "labels.csv")
    df = load_labelled(tmp_path / "labels.csv")                  # same checks training applies
    assert len(df) == 19 and s["dropped"]["excluded_by_code"] == 1     # the OFF_TOPIC item never becomes a stance row
    assert s["by_status"] == {"agreed": 16, "adjudicated": 3}
    assert set(df.label_source) == {"human_adjudicated"} and set(df.annotator_ids) == {"ann_A;ann_B"}
    assert set(df.adjudicator_id[df.adjudication_status == "adjudicated"]) == {"ann_C"}
    assert (tmp_path / "labels.manifest.json").is_file()


def test_adjudication_can_come_from_one_sheet_per_batch(tmp_path):
    a, b = sheet(tmp_path, "a", "ann_A", A_DEC), sheet(tmp_path, "b", "ann_B", B_DEC)
    agreement.measure([a], [b], tmp_path / "agr")
    full = pd.read_csv(_fill_adjudication(tmp_path, tmp_path / "agr" / "adjudication_sheet.csv"), dtype=str,
                       keep_default_na=False)
    p1, p2 = tmp_path / "adj1.csv", tmp_path / "adj2.csv"
    full.iloc[:1].to_csv(p1, index=False)
    full.iloc[1:].to_csv(p2, index=False)
    s = agreement.build_labels([a], [b], [p1, p2], tmp_path / "labels.csv")
    assert s["by_status"]["adjudicated"] == 2
    with pytest.raises(agreement.AgreementError, match="more than one adjudication sheet"):
        agreement.build_labels([a], [b], [p1, p1, p2], tmp_path / "labels2.csv")


def test_build_labels_can_leave_out_the_pilot(tmp_path):
    phase = ["pilot_50"] * 10 + ["main"] * 10
    a, b = sheet(tmp_path, "a", "ann_A", A_DEC, phase=phase), sheet(tmp_path, "b", "ann_B", A_DEC, phase=phase)
    s = agreement.build_labels([a], [b], None, tmp_path / "labels.csv", exclude_phases=("pilot_50",))
    assert s["dropped"]["excluded_phase"] == 10 and set(pd.read_csv(tmp_path / "labels.csv").annotation_phase) == {"main"}


# ---- annotation batches -------------------------------------------------------------------------

def test_main_phase_splits_into_numbered_batches():
    df = pd.DataFrame({"item_id": [f"I{i}" for i in range(300)], "annotation_order": [str(i + 1) for i in range(300)],
                       "legacy_annotation_batch": ["pilot_50"] * 49 + ["main"] * 251})
    df = df.sample(frac=1, random_state=0)                          # file order must not matter
    b1 = materialize_text.select_subset(df, "mygov", "main_01")
    b3 = materialize_text.select_subset(df, "mygov", "main_03")
    assert len(b1) == 100 and len(b3) == 51 and b1.annotation_order.astype(int).tolist() == list(range(50, 150))
    allb = pd.concat(materialize_text.select_subset(df, "mygov", n) for n in materialize_text.batch_names(df, "mygov"))
    assert sorted(allb.item_id) == sorted(df.item_id[df.legacy_annotation_batch == "main"])
    with pytest.raises(materialize_text.MaterializeError, match="main_01"):
        materialize_text.select_subset(df, "mygov", "main_04")
