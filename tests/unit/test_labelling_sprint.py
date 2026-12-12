"""MyGov labelling sprint (ml/indian_stance/labelling_sprint.py). Synthetic fixtures only: no MyGov text,
no model download (a tiny randomly initialised BERT stands in for MuRIL)."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from ml.indian_stance import labelling_sprint as LS
from ml.indian_stance import materialize_text
from ml.indian_stance.annotation_schema import MYGOV_BATCH_FIELDS, MYGOV_ITEM_FIELDS, STANCE_LABELS
from ml.indian_stance.common import sha256_file

WORDS = ["licence", "data", "open", "portal", "clause", "release", "public", "access", "terms", "reuse"]


def _items(n_pilot=10, n_main=60, dev_main=4, dev_pilot=1):
    rows = []
    for i in range(n_pilot + n_main):
        pilot = i < n_pilot
        dev = (i < dev_pilot) if pilot else (n_pilot <= i < n_pilot + dev_main)
        script = "Devanagari" if dev else ("mixed" if i == n_pilot + dev_main else "Latin")
        rows.append({f: "" for f in MYGOV_ITEM_FIELDS} | {
            "item_id": f"MYG2-{i + 1:04d}", "source": "mygov", "batch_version": "mygov_batch_v2_PROPOSED",
            "annotation_order": str(i + 1), "legacy_annotation_batch": "pilot_50" if pilot else "main",
            "representative_comment_id": str(1000 + i), "member_comment_ids": str(1000 + i),
            "group_size": "2" if i % 17 == 0 else "1", "possible_truncation": str(i % 11 == 0),
            "has_attachment": str(i % 13 == 0), "script_detected": script, "pii_handling": "NONE",
            "normalised_text_sha256": f"h{i}", "text_status": "NOT_MATERIALISED", "stance_target": "GODL_INDIA_DRAFT_2016"})
    return pd.DataFrame(rows)


def _texts(items):
    return {r: " ".join(WORDS[: 2 + int(r) % 9]) + f" synthetic {r}" for r in items.representative_comment_id}


@pytest.fixture
def setup(tmp_path):
    items = _items()
    items_csv = tmp_path / "items.csv"
    items.to_csv(items_csv, index=False)
    root = tmp_path / "src"
    (root / "processed").mkdir(parents=True)
    texts = _texts(items)
    pd.DataFrame({"comment_id": list(texts), "comment_text": list(texts.values())}).to_csv(
        root / "processed" / "mygov_comments_clean.csv", index=False)
    return items, items_csv, root, texts


def _export(dirpath, rows):
    dirpath.mkdir(parents=True)
    p = dirpath / "steward_redactions.csv"
    pd.DataFrame(rows, columns=["item_id", "redacted_text"]).to_csv(p, index=False, lineterminator="\n")
    (dirpath / "export_manifest.json").write_text(json.dumps({"sha256": sha256_file(p)}), encoding="utf-8")
    return p


# ---- sampling -----------------------------------------------------------------

def test_sample_excludes_pilot_includes_all_non_latin_and_is_seeded(setup):
    items, _, _, texts = setup
    words = {k: len(v.split()) for k, v in texts.items()}
    s = LS.sample_items(items, words, n=25)
    pilot = set(items.item_id[items.legacy_annotation_batch == "pilot_50"])
    non_latin_main = set(items.item_id[(items.legacy_annotation_batch == "main") & (items.script_detected != "Latin")])
    assert len(s) == 25 and not (set(s.item_id) & pilot) and non_latin_main <= set(s.item_id)
    assert sorted(s.sprint_order) == list(range(1, 26)) and s.item_id.is_unique
    assert s.stratum.str.startswith("non_latin|devanagari").sum() == 4
    assert LS.sample_items(items, words, n=25).item_id.tolist() == s.item_id.tolist()
    assert set(LS.sample_items(items, words, n=25, seed=1).item_id) != set(s.item_id)
    with pytest.raises(LS.SprintError):
        LS.sample_items(items, words, n=3)          # fewer than the non-Latin items that must be included


def test_largest_remainder_allocation_is_proportional_and_exact():
    q = LS._largest_remainder({"a": 50, "b": 30, "c": 20}, 7)
    assert sum(q.values()) == 7 and q == {"a": 4, "b": 2, "c": 1}


# ---- prepare, steward reuse, materialise ---------------------------------------------------

def test_prepare_writes_blank_identical_sheets_and_reuses_approved_steward_text(setup, tmp_path):
    items, items_csv, root, texts = setup
    reuse = _export(tmp_path / "old_review", [("MYG2-0015", "approved text one"), ("MYG2-0001", "pilot item text")])
    res = LS.prepare(tmp_path / "sprint", items_csv, root, n=25, reuse_steward=[reuse])
    out = tmp_path / "sprint"
    a = pd.read_csv(out / "mygov_sprint_250_annotator_A.csv", dtype=str, keep_default_na=False)
    b = pd.read_csv(out / "mygov_sprint_250_annotator_B.csv", dtype=str, keep_default_na=False)
    assert list(a.columns) == MYGOV_BATCH_FIELDS and a.equals(b) and len(a) == 25
    assert (a.legacy_annotation_batch == "sprint_250").all()
    assert not a[["stance", "exclusion_code", "confidence", "rationale", "annotator_id"]].ne("").any().any()
    need = pd.read_csv(out / "steward_needed.csv", dtype=str)
    in_sprint = "MYG2-0015" in set(a.item_id)
    assert res["steward_text_reused"] == int(in_sprint) and len(need) == 25 - int(in_sprint)
    assert "MYG2-0001" not in set(a.item_id)        # pilot: never sampled, its approval is ignored
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["contains_comment_text"] is False
    assert not any(t in (out / "mygov_sprint_250_annotator_A.csv").read_text(encoding="utf-8") for t in texts.values())
    with pytest.raises(FileExistsError):
        LS.prepare(out, items_csv, root, n=25)


def test_reused_exports_must_be_untouched_steward_exports(tmp_path):
    p = _export(tmp_path / "r1", [("MYG2-0001", "fine text")])
    assert LS.read_approved_export(p) == {"MYG2-0001": "fine text"}
    p.write_text("item_id,redacted_text\nMYG2-0001,edited later\n", encoding="utf-8")
    with pytest.raises(LS.SprintError, match="changed"):
        LS.read_approved_export(p)
    lone = tmp_path / "lone.csv"
    lone.write_text("item_id,redacted_text\nMYG2-0001,x\n", encoding="utf-8")
    with pytest.raises(LS.SprintError, match="export_manifest"):
        LS.read_approved_export(lone)
    with pytest.raises(LS.SprintError, match="sign-off"):
        LS.read_approved_export(_export(tmp_path / "r2", [("MYG2-0002", "Good idea. Regards, Ravi")]))


def test_merge_steward_needs_full_coverage_and_consistent_text(setup, tmp_path):
    _, items_csv, root, _ = setup
    LS.prepare(tmp_path / "sprint", items_csv, root, n=25)
    ids = pd.read_csv(tmp_path / "sprint" / "sprint_items.csv", dtype=str).item_id.tolist()
    half = _export(tmp_path / "e1", [(i, f"approved {i}") for i in ids[:10]])
    with pytest.raises(LS.SprintError, match="10/25"):
        LS.merge_steward([half], tmp_path / "sprint", tmp_path / "m0")
    clash = _export(tmp_path / "e2", [(ids[0], "different text")])
    with pytest.raises(LS.SprintError, match="different text"):
        LS.merge_steward([half, clash], tmp_path / "sprint", tmp_path / "m1")
    rest = _export(tmp_path / "e3", [(i, f"approved {i}") for i in ids[10:]] + [("MYG2-9999", "not in sprint")])
    res = LS.merge_steward([half, rest], tmp_path / "sprint", tmp_path / "m2")
    merged = pd.read_csv(res["out"], dtype=str)
    assert res["items"] == 25 and set(merged.item_id) == set(ids) and list(merged.columns) == ["item_id", "redacted_text"]


def _materialised_pair(setup, tmp_path, monkeypatch, n=25):
    _, items_csv, root, _ = setup
    LS.prepare(tmp_path / "sprint", items_csv, root, n=n)
    ids = pd.read_csv(tmp_path / "sprint" / "sprint_items.csv", dtype=str).item_id.tolist()
    exp = _export(tmp_path / "e", [(i, f"steward approved comment about the licence {i}") for i in ids])
    merged = LS.merge_steward([exp], tmp_path / "sprint", tmp_path / "merged")["out"]
    monkeypatch.setattr(materialize_text, "is_gitignored", lambda p: True)  # tmp_path stands in for a gitignored folder
    out = {}
    for side in ("A", "B"):
        materialize_text.materialize(tmp_path / "sprint" / f"mygov_sprint_250_annotator_{side}.csv",
                                     tmp_path / f"with_text_{side}", root, merged)
        out[side] = next((tmp_path / f"with_text_{side}").glob("*_with_text.csv"))
    return out


def test_sprint_sheets_work_with_materialize_text(setup, tmp_path, monkeypatch):
    sheets = _materialised_pair(setup, tmp_path, monkeypatch)
    a = pd.read_csv(sheets["A"], dtype=str, keep_default_na=False)
    assert len(a) == 25 and a.display_text.str.startswith("steward approved").all()


# ---- agreement -----------------------------------------------------------------------------

def _fill(path, annotator, decide, defer=()):
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for i, r in df.iterrows():
        if r.item_id in defer:
            df.loc[i, ["needs_review", "needs_review_reason", "rationale", "annotator_id"]] = \
                ["yes", "LANGUAGE", "cannot read this script", annotator]
            continue
        d = decide(i)
        excl = d.startswith("EXCLUDE:")
        df.loc[i, ["stance", "exclusion_code", "unclear_reason", "confidence", "needs_review", "rationale", "annotator_id"]] = [
            "" if excl else d, d.split(":")[1] if excl else "", "MIXED" if d == "Unclear" else "", "2", "no",
            "synthetic rationale for test", annotator]
    out = path.with_name(f"filled_{annotator}.csv")
    df.to_csv(out, index=False)
    return out


CYCLE = ["Support", "Support", "Oppose", "Neutral", "Unclear", "Support", "Neutral", "Oppose"]


def test_agree_reports_kappa_and_lists_disagreements(setup, tmp_path, monkeypatch):
    sheets = _materialised_pair(setup, tmp_path, monkeypatch)
    a = _fill(sheets["A"], "ann_A", lambda i: CYCLE[i % 8])
    b = _fill(sheets["B"], "ann_B", lambda i: "Neutral" if i in (0, 5) else ("EXCLUDE:OFF_TOPIC" if i == 9 else CYCLE[i % 8]))
    res = LS.agree([a], [b], tmp_path / "agr")
    ids = pd.read_csv(a, dtype=str).item_id.tolist()
    assert {r["item_id"] for r in res["adjudicate"]} == {ids[0], ids[5], ids[9]}
    assert 0 < res["agreement"]["cohen_kappa_decisions"] < 1 and res["coverage"]["items_both"] == 25
    assert (tmp_path / "agr" / "adjudication_sheet.csv").is_file()


def test_agree_refuses_unfinished_sheets_and_lists_language_deferrals(setup, tmp_path, monkeypatch):
    sheets = _materialised_pair(setup, tmp_path, monkeypatch)
    ids = pd.read_csv(sheets["A"], dtype=str).item_id.tolist()
    a = _fill(sheets["A"], "ann_A", lambda i: CYCLE[i % 8], defer={ids[3]})
    with pytest.raises(LS.SprintError, match="not finished"):
        LS.agree([a], [sheets["B"]], tmp_path / "agr0")
    b = _fill(sheets["B"], "ann_B", lambda i: CYCLE[i % 8])
    res = LS.agree([a], [b], tmp_path / "agr1")
    assert res["deferred_need_language_reader"] == [ids[3]] and res["coverage"]["items_both"] == 24


# ---- evaluation and fine-tuning -----------------------------------------------------------------

def test_folds_are_grouped_and_cover_every_item():
    labels = (["Support"] * 12 + ["Oppose"] * 6 + ["Neutral"] * 9 + ["Unclear"] * 3)
    groups = [f"g{i // 2}" for i in range(len(labels))]          # pairs of duplicate texts
    folds = LS.folds_for(labels, groups, k=3)
    assert sorted(np.concatenate(folds).tolist()) == list(range(len(labels)))
    for f in folds:
        others = set(np.concatenate([g for g in folds if g is not f]).tolist())
        assert not ({groups[i] for i in f} & {groups[i] for i in others})


def test_paired_bootstrap_sign_and_interval():
    y = ["Support", "Oppose", "Neutral", "Unclear"] * 10
    r = LS.paired_bootstrap(y, y, ["Support"] * 40, n=200)
    assert r["difference"] > 0.5 and r["ci95"][0] > 0 and r["share_positive"] == 1.0
    assert LS.paired_bootstrap(y, y, y, n=50)["difference"] == 0.0


class StubTuner:
    model_name, revision, params = "stub-muril", "rev", {"epochs": 1}

    def fit(self, texts, labels):
        self.default = pd.Series(labels).mode().iloc[0]
        return self

    def predict(self, texts):
        return [("Oppose" if "Oppose" in t else self.default) for t in texts]


def test_finetune_builds_labels_and_compares_with_zero_shot(setup, tmp_path, monkeypatch):
    sheets = _materialised_pair(setup, tmp_path, monkeypatch, n=40)
    a = _fill(sheets["A"], "ann_A", lambda i: CYCLE[i % 8])
    b = _fill(sheets["B"], "ann_B", lambda i: "Neutral" if i == 0 else CYCLE[i % 8])
    agreed = LS.agree([a], [b], tmp_path / "agr")
    adj_path = tmp_path / "agr" / "adjudication_sheet.csv"
    adj = pd.read_csv(adj_path, dtype=str, keep_default_na=False)
    adj["adjudicated_stance"], adj["adjudicator_id"] = "Support", "adj_C"
    adj.to_csv(adj_path, index=False)
    assert len(agreed["adjudicate"]) == 1
    res = LS.finetune([a], [b], adj_path, tmp_path / "results", k=3, make_finetuner=StubTuner,
                      zero_shot=lambda texts: ["Support"] * len(texts), sprint_dir=tmp_path / "sprint")
    out = tmp_path / "results"
    assert res["n_labels"] == 40 and set(res["models"]) == {"muril", "zero_shot", "tfidf_lr", "majority"}
    assert res["models"]["zero_shot"]["per_class_f1"]["Oppose"] == 0.0
    assert len(res["models"]["muril"]["fold_macro_f1"]) == 3 and "ci95" in res["muril_minus_zero_shot"]
    assert res["by_script"]["devanagari"]["n"] == 4
    oof = pd.read_csv(out / "oof_predictions.csv", dtype=str)
    assert "text" not in oof.columns and set(oof.gold) <= set(STANCE_LABELS) and (oof.fold.astype(int) >= 0).all()
    md = (out / "report.md").read_text(encoding="utf-8")
    assert "MuRIL" in md and "steward approved" not in md
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["labels"]["rows"] == 40


def test_muril_fine_tuner_trains_and_predicts_with_a_tiny_local_bert(tmp_path):
    from transformers import BertConfig, BertModel, BertTokenizer

    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"] + WORDS + ["good", "bad", "withdraw", "welcome"]
    (tmp_path / "vocab.txt").write_text("\n".join(vocab), encoding="utf-8")
    BertTokenizer(str(tmp_path / "vocab.txt")).save_pretrained(tmp_path / "tiny")
    BertModel(BertConfig(vocab_size=len(vocab), hidden_size=16, num_hidden_layers=1, num_attention_heads=2,
                         intermediate_size=32, max_position_embeddings=64)).save_pretrained(tmp_path / "tiny")
    texts = ["welcome good licence", "withdraw bad licence", "open data portal", "clause terms"] * 4
    labels = ["Support", "Oppose", "Neutral", "Unclear"] * 4
    m = LS.MurilFineTuner(model_name=str(tmp_path / "tiny"), revision=None, epochs=2, batch_size=4, max_length=16)
    preds = m.fit(texts, labels).predict(texts)
    assert len(preds) == 16 and set(preds) <= set(STANCE_LABELS)
    assert not m.model.get_input_embeddings().weight.requires_grad      # word embeddings frozen by default
    m.save(tmp_path / "saved")
    assert (tmp_path / "saved" / "config.json").is_file()


def test_private_dir_rules(tmp_path):
    from backend.app.config import REPO_ROOT

    LS._private_dir(tmp_path / "anything")                           # outside the repo, not OneDrive: allowed
    with pytest.raises(LS.SprintError, match="not gitignored"):
        LS._private_dir(REPO_ROOT / "docs" / "sprint_out")
    LS._private_dir(REPO_ROOT / "data" / "annotations" / "indian" / "some_new_dir")


def test_guide_examples_are_the_synthetic_codebook_examples():
    from pathlib import Path
    import re

    root = Path(LS.__file__).resolve().parents[2]
    guide = (root / "docs" / "annotation" / "LABELLING_SPRINT_GUIDE.md").read_text(encoding="utf-8")
    ex = pd.read_csv(root / "docs" / "annotation" / "STANCE_CODEBOOK_v2_EXAMPLES.csv", dtype=str).set_index("example_id")
    quoted = re.findall(r'"([^"]+)" \((EX-[A-Z]\d+)', guide)
    assert len(quoted) >= 7
    for text, eid in quoted:
        assert ex.text[eid] == text                                   # quoted verbatim from the synthetic file
    for lab in ("Support", "Oppose", "Neutral", "Unclear", "OFF_TOPIC"):
        assert lab in guide
