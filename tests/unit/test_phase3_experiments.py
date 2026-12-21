"""Phase 3 experiment pipeline: synthetic fixtures only (no external or MyGov data)."""
import csv
import json

import numpy as np
import pytest

from ml.experiments.phase3 import data as D
from ml.experiments.phase3 import models as M
from ml.experiments.phase3 import run as R
from ml.experiments.phase3.leakage import LeakageError, separate, verify
from ml.experiments.phase3.metrics import score


def ex(uid, text, label, target="t", group="", topic="t", **kw):
    return D.Example(uid, text, target, label, group=group or uid, topic=topic, **kw)


# ---- data -------------------------------------------------------------------------------------------

def test_dedupe_keeps_one_copy_and_drops_conflicts():
    rows = [ex("a", "Same text.", "pro"), ex("b", "same  TEXT.", "pro"), ex("c", "other", "pro"),
            ex("d", "other", "con"), ex("e", "fine", "con", target="")]
    kept, removed = D.dedupe(rows)
    assert [r.uid for r in kept] == ["a"]
    assert removed == {"empty": 1, "duplicates": 1, "conflicts": 2}


def write_vast(root, name, rows):
    (root / "vast").mkdir(exist_ok=True)
    with (root / "vast" / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["post", "new_topic", "topic_str", "label", "type_idx", "seen?"])
        # topic_str: the borrowed topic for a synthetic pair; for real pairs a processed copy of new_topic
        w.writerows([[r[0], r[1], r[5] if len(r) > 5 else r[1], *r[2:5]] for r in rows])


def vast_fixture(root):
    words = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu".split()
    train = []
    for i in range(36):
        label = i % 3
        kind = 4 if i % 9 == 8 else (1 if i % 2 else 2)
        label = 2 if kind == 4 else label
        cue = ["love great support", "hate awful reject", "report states data"][label]
        train.append([f"post {words[i % 12]} {i} {cue}", f"topic {i % 4}", f"{label}.0", f"{kind}.0", "1.0",
                      f"borrowed {i}" if kind == 4 else f"topic {i % 4}"])
    dev = [[f"dev post {i} {['love great', 'hate awful', 'report data'][i % 3]}", f"topic {i % 6}", str(i % 3),
            "4" if i == 11 else "1", "1" if i % 6 < 4 else "0"] for i in range(12)]
    write_vast(root, "vast_train.csv", train)
    write_vast(root, "vast_dev.csv", dev)


def test_vast_loader_maps_codes_and_keeps_synthetic_out_of_primary(tmp_path):
    vast_fixture(tmp_path)
    task = D.load_vast(tmp_path)
    assert not any(r.synthetic for r in task.train + task.dev)
    assert len(task.extra_eval["dev_synthetic_neutral"]) == 1
    assert {r.label for r in task.dev} == {"pro", "con", "neutral"}
    first = next(r for r in task.dev if r.uid == "vast:dev:0")
    assert first.label == "con" and first.seen == "1"  # 0 = con in the authors' coding
    assert task.notes["synthetic_type4"] == {"train": 4, "dev": 1}
    with_synth = D.load_vast(tmp_path, synthetic_train=True)
    synth = [r for r in with_synth.train if r.synthetic]
    assert len(synth) == 4 and all(r.target.startswith("borrowed") for r in synth)  # topic_str, not new_topic
    assert not any(r.synthetic for r in with_synth.dev)


def test_vast_loader_rejects_unknown_codes(tmp_path):
    write_vast(tmp_path, "vast_train.csv", [["p", "t", "7", "1", "1"]])  # label code 7 does not exist
    write_vast(tmp_path, "vast_dev.csv", [["p", "t", "0", "1", "1"]])
    with pytest.raises(D.DataError):
        D.load_vast(tmp_path)


def test_xstance_requires_noncommercial_confirmation(tmp_path):
    with pytest.raises(D.DataError):
        D.load_xstance(tmp_path, noncommercial=False)


def semeval_fixture(root):
    d = root / "semeval2016"
    d.mkdir()
    recs, elig = [], []
    for i in range(60):
        split = "test_a" if i >= 50 else ("trial" if i >= 45 else "train")
        status = {"train": "train_candidate", "trial": "reserved_validation", "test_a": "reserved_test"}[split]
        recs.append({"record_id": f"semeval2016:{i}", "split": split, "original_text": f"@user tweet number {i} #SemST",
                     "target": f"Target {i % 2}", "target_id": f"T{i % 2}",
                     "original_stance_label": ["FAVOR", "AGAINST", "NONE"][i % 3],
                     "original_sentiment_label": ["POSITIVE", "NEGATIVE", "NEITHER"][i % 3]})
        elig.append({"record_id": f"semeval2016:{i}", "status": status, "reasons": []})
    for name, rows in (("records.jsonl", recs), ("eligibility.jsonl", elig)):
        (d / name).write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def test_semeval_loader_locks_tests_and_cleans_tweets(tmp_path):
    semeval_fixture(tmp_path)
    task = D.load_semeval(tmp_path)
    uids = {r.uid for r in task.train + task.dev + task.extra_eval["trial_previously_reported"]}
    assert not any(int(u.split(":")[1]) >= 50 for u in uids)  # test_a never loaded
    assert len(task.train) + len(task.dev) == 45 and len(task.extra_eval["trial_previously_reported"]) == 5
    assert all("@" not in r.text and "#SemST" not in r.text for r in task.train)
    assert {r.uid for r in task.train}.isdisjoint(r.uid for r in task.dev)
    sentiment = D.load_semeval(tmp_path, "sentiment")
    assert {r.label for r in sentiment.train} <= set(D.SENTIMENT_LABELS)


# ---- leakage -----------------------------------------------------------------------------------------

def test_separate_removes_exact_group_and_near_duplicates():
    evals = [ex("e1", "the council should withdraw this parking levy now", "con", group="g1"),
             ex("e2", "unrelated evaluation sentence about trains", "pro", group="g2")]
    train = [ex("t1", "The  Council should withdraw this parking levy NOW", "con"),           # exact after norm
             ex("t2", "different words entirely here", "pro", group="g2"),                    # shared group
             ex("t3", "the council should withdraw this parking levy now please", "con"),     # near duplicate
             ex("t4", "a clean independent training sentence", "pro")]
    kept, rep = separate(train, evals)
    assert [r.uid for r in kept] == ["t4"]
    assert (rep["exact_text"], rep["shared_group"], rep["near_duplicate"]) == (1, 1, 1)


def test_verify_raises_on_overlap():
    with pytest.raises(LeakageError):
        verify([ex("a", "x y", "pro", group="g")], [ex("b", "other", "pro", group="g")])


# ---- metrics -----------------------------------------------------------------------------------------

def test_score_reports_both_macro_variants_and_weighted():
    s = score(["a", "a", "b", "b"], ["a", "b", "b", "c"], ["a", "b", "c"], bootstrap=50)
    assert s["per_class"]["c"]["support"] == 0
    assert s["macro_f1"] < s["macro_f1_present"]
    assert 0 <= s["weighted_f1"] <= 1 and s["confusion_true_by_pred"][0] == [1, 1, 0]
    assert s["ci95"]["accuracy"][0] <= s["accuracy"] <= s["ci95"]["accuracy"][1]


# ---- models ------------------------------------------------------------------------------------------

def test_tfidf_keeps_negations_and_target_mode_ignores_text():
    rows = [ex(str(i), f"I do not support it {i % 2}", "con", target="plan a") for i in range(4)]
    f = M.TfidfFeatures("text").fit(rows)
    assert "not" in f.word.vocabulary_ and "do not" in f.word.vocabulary_
    t = M.TfidfFeatures("target").fit(rows)
    a = t.transform([ex("x", "completely different", "pro", target="plan a")]).toarray()
    b = t.transform([ex("y", "something else", "pro", target="plan a")]).toarray()
    assert np.array_equal(a, b)


def test_classical_pair_model_learns_cues():
    rows = [ex(str(i), ["great support yes", "awful reject no"][i % 2] + f" w{i}", ["pro", "con"][i % 2],
               target=f"topic {i % 3}") for i in range(40)]
    m = M.ClassicalModel("pair", "logreg").fit(rows, [r.label for r in rows])
    assert m.predict([ex("q", "great support yes", "pro", target="topic 1")]) == ["pro"]


class FakeNli:
    def __init__(self, fn):
        self.fn, self.calls = fn, 0

    def _entailment_logits(self, pairs):
        self.calls += 1
        return [self.fn(premise, hyp) for premise, hyp in pairs]


def test_zero_shot_maps_hypotheses_and_flags_low_confidence():
    def fn(premise, hyp):
        return 3.0 if ("oppose" in hyp and "against" in premise) else 0.0

    rows = [ex("1", "I am against it", "AGAINST", target="the plan"), ex("2", "hmm", "NONE", target="the plan")]
    zs = M.ZeroShot("semeval", "v2", FakeNli(fn))
    assert zs.predict(rows)[0] == "AGAINST"
    assert zs.review_flags == 1  # the flat second item is flagged, not relabelled
    app = M.ZeroShot("canada", "app", FakeNli(lambda p, h: 0.0))
    assert app.predict([ex("3", "x", "Unclear")]) == ["Unclear"]  # application's threshold rule
    v2 = M.ZeroShot("canada", "v2", FakeNli(lambda p, h: 2.0 if "mixed" in h else 0.0))
    assert v2.predict([ex("4", "x", "Unclear")]) == ["Unclear"]  # semantic Unclear hypothesis


def test_encoder_caches_vectors_not_text(tmp_path, monkeypatch):
    calls = []

    class FakeProvider:
        def embed(self, texts):
            calls.append(len(texts))
            return [[float(len(t)), 1.0] for t in texts]

    enc = M.Encoder.__new__(M.Encoder)
    enc.name, enc._provider, enc._make, enc.dir = "fake", None, FakeProvider, tmp_path
    a = enc.encode(["bb", "a", "bb"])
    assert a.shape == (3, 2) and a[0, 0] == 2.0 and calls == [2]
    enc._provider = None
    assert np.array_equal(enc.encode(["a", "bb", "bb"])[1], a[0]) and calls == [2]  # served from cache
    files = list(tmp_path.glob("*.npy"))
    assert len(files) == 1 and np.load(files[0]).dtype == np.float32


# ---- runner ------------------------------------------------------------------------------------------

def test_run_end_to_end_write_once_and_resume(tmp_path, capsys):
    vast_fixture(tmp_path)
    out = tmp_path / "run"
    argv = ["--task", "vast", "--external", str(tmp_path), "--experiments", "baselines", "classical", "--out", str(out)]
    assert R.main(argv) == 0
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    res = metrics["results"]["tfidf_pair_logreg"]
    assert res["reload_identical"] is True and res["dev"]["n"] == 11
    assert "seen?=1" in res["subsets"]["dataset_seen_flag"]
    assert res["extra_eval"]["dev_synthetic_neutral"]["n"] == 1
    manifest = json.loads((out / "split_manifest.json").read_text(encoding="utf-8"))
    assert manifest["leakage"]["train_out"] == manifest["train_rows"]
    pred = json.loads((out / "results" / "majority.pred.json").read_text(encoding="utf-8"))
    assert set(pred) == {"uids", "pred"}  # ids and labels only, no text
    with pytest.raises(SystemExit):
        R.main(argv)
    assert R.main(argv + ["--resume"]) == 0
    assert "(resumed)" in capsys.readouterr().out


def test_run_model_records_review_flags_from_the_batch_call(tmp_path):
    rows = [ex(f"d{i}", f"comment {i}", "NONE" if i % 2 else "AGAINST", target="the plan") for i in range(6)]
    task = D.TaskData("semeval", D.SEMEVAL_LABELS, [ex("t", "train row", "FAVOR")], rows)
    # Items 0, 2, 4 are confidently AGAINST; 1, 3, 5 are flat (flagged). The single-item timing calls that
    # follow the batch must not overwrite the recorded rate.
    nli = FakeNli(lambda p, h: 3.0 if ("oppose" in h and int(p.split()[1]) % 2 == 0) else 0.0)
    (tmp_path / "results").mkdir()
    res = R.run_model("zeroshot_v2", lambda: M.ZeroShot("semeval", "v2", nli), task, task.train, {}, tmp_path,
                      list(range(6)), {})
    assert res["review_flag_rate"] == 0.5
    saved = json.loads((tmp_path / "results" / "zeroshot_v2.pred.json").read_text(encoding="utf-8"))
    assert len(saved["top_prob"]) == 6


def test_collect_aggregates_without_ids(tmp_path):
    from ml.experiments.phase3 import collect

    vast_fixture(tmp_path)
    runs = tmp_path / "runs"
    R.main(["--task", "vast", "--external", str(tmp_path), "--experiments", "baselines", "--out", str(runs / "vast_v1")])
    out = tmp_path / "metrics.json"
    assert collect.main(["--runs", str(runs), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["runs"]["vast_v1"]["models"]["majority"]["dev"]["n"] == 11
    assert data["runs"]["vast_v1"]["validity"].startswith("dev metrics valid")
    assert "vast:dev:" not in text and "dev_uids" not in text  # aggregates only
    with pytest.raises(FileExistsError):
        collect.main(["--runs", str(runs), "--out", str(out)])
