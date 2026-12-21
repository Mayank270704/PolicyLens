"""Audit, review queue and follow-up sampling of the MyGov stance labels. Every text, id and label is invented."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from ml.indian_stance import annotation_review as R
from ml.indian_stance import annotation_schema as S
from ml.indian_stance import labelling_sprint as LS
from ml.indian_stance import stance_audit as A
from ml.indian_stance import stance_sampling as P
from ml.indian_stance.common import norm_text, sha256_file, sha256_text, write_csv

NOUNS = "kite lamp boat tram bell roof sand moss fern gate coal silk drum flute".split()


def _text(i: int) -> str:
    return " ".join(NOUNS[(i * k + k) % len(NOUNS)] + str(i) for k in range(1, 8))


def _row(i: int, decision="Neutral", **kw) -> dict:
    stance = decision if decision in S.STANCE_LABELS else ""
    return {f: "" for f in S.MYGOV_BATCH_FIELDS} | {
        "item_id": f"SYN-{i:04d}", "source": "mygov", "batch_version": "synthetic", "annotation_order": str(i),
        "legacy_annotation_batch": "main", "representative_comment_id": str(1000 + i), "member_comment_ids": str(1000 + i),
        "group_size": "1", "possible_truncation": "False", "has_attachment": "False", "script_detected": "Latin",
        "pii_handling": "NONE", "normalised_text_sha256": sha256_text(norm_text(_text(i))), "text_status": "MATERIALISED",
        "display_text": _text(i), "stance_target": S.MYGOV_STANCE_TARGET, "stance": stance,
        "exclusion_code": "" if stance or not decision else decision, "unclear_reason": "MIXED" if stance == "Unclear" else "",
        "confidence": "3" if decision else "", "needs_review": "no" if decision else "",
        "rationale": f"invented rationale number {i} only" if decision else "", "annotator_id": "ann_one" if decision else "",
        "concern_type": "none" if decision else "", "clause_referenced": "none" if decision else ""} | kw


SHEET_FIELDS = [*S.MYGOV_BATCH_FIELDS, "display_text"]
MIX = ["Support"] * 9 + ["Oppose"] + ["Neutral"] * 8 + ["Unclear"] * 2 + ["OFF_TOPIC"] * 5


def _write(path, rows, fields=SHEET_FIELDS):
    path.parent.mkdir(parents=True, exist_ok=True)
    write_csv(path, rows, fields)
    return path


@pytest.fixture
def world(tmp_path):
    rows = [_row(i, d) for i, d in enumerate(MIX)]
    rows[0] |= {"needs_review": "yes", "needs_review_reason": "PRIVACY"}
    rows[1] |= {"needs_review": "yes", "needs_review_reason": "BORDERLINE", "confidence": "2"}
    sheet = _write(tmp_path / "A_v1" / "labelled.csv", rows)
    blank = _write(tmp_path / "blank.csv", [_row(i, "") | {"text_status": "PENDING"} for i in range(len(MIX))], S.MYGOV_BATCH_FIELDS)
    (tmp_path / "src" / "processed").mkdir(parents=True)
    write_csv(tmp_path / "src" / "processed" / "mygov_comments_clean.csv",
              [{"comment_id": str(1000 + i), "comment_text": _text(i)} for i in range(60)], ["comment_id", "comment_text"])
    return tmp_path, rows, sheet, blank


def _audit_rows(tmp_path, rows, name="s.csv", **kw):
    return A.audit(_write(tmp_path / "x" / name, rows), **kw)


# --- distributions -----------------------------------------------------------------------------------------------

def test_distributions_and_cross_tables(world):
    tmp, _, sheet, blank = world
    r = A.audit(sheet, blank, source_root=tmp / "src")
    assert r["records"] == {"total": 25, "unique_item_ids": 25, "with_a_decision": 25, "unannotated": 0, "valid_rows": 25,
                            "invalid_rows": 0, "label_problems": 0, "invalid_stance_values": 0, "structure_problems": 0}
    assert r["stance"]["counts"] == {"Support": 9, "Oppose": 1, "Neutral": 8, "Unclear": 2}
    assert r["stance"]["percent_of_stance_labels"]["Support"] == 45.0 and r["stance"]["percent_of_all_items"]["Support"] == 36.0
    assert r["exclusions"]["counts"]["OFF_TOPIC"] == 5 == r["exclusions"]["total"]
    assert r["confidence"] == {"1": 0, "2": 1, "3": 24}
    assert r["decision_by_confidence"]["Support"] == {"2": 1, "3": 8}
    assert r["decision_by_review_reason"]["Support"] == {"BORDERLINE": 1, "PRIVACY": 1, "none": 7}
    assert r["consistency_with_blank_sheet"]["ok"] and r["source_check"]["items_not_matching_source_text"] == 0
    im = r["imbalance"]
    assert im["majority_class"] == "Support" and im["majority_to_smallest_present_class"] == 9.0 and im["missing_classes"] == []
    assert im["majority_baseline"] == {"accuracy": 0.45, "macro_f1_all_classes": round(2 * .45 / 1.45 / 4, 4)}


def test_majority_baseline_matches_sklearn():
    from sklearn.metrics import f1_score
    y = ["Support"] * 7 + ["Neutral"] * 4 + ["Unclear"]
    want = f1_score(y, ["Support"] * 12, labels=list(S.STANCE_LABELS), average="macro", zero_division=0)
    got = A.imbalance({k: y.count(k) for k in S.STANCE_LABELS})
    assert got["majority_baseline"]["macro_f1_all_classes"] == round(want, 4) and got["missing_classes"] == ["Oppose"]


def test_invalid_and_missing_labels_are_counted_not_hidden(tmp_path):
    rows = [_row(0, "Support"), _row(1, "") | {}, _row(2, "Support") | {"stance": "positive"}, _row(3, "Support") | {"stance": "Mixed"},
            _row(4, "Neutral") | {"rationale": ""}, _row(5, "Neutral") | {"exclusion_code": "OFF_TOPIC"}]
    r = _audit_rows(tmp_path, rows)
    assert r["records"]["unannotated"] == 1 and r["records"]["invalid_stance_values"] == 2 and r["records"]["invalid_rows"] == 4
    assert r["stance"]["counts"] == {"Support": 1, "Oppose": 0, "Neutral": 2, "Unclear": 0}
    assert r["eligibility"]["valid_stance_labels"] == 1


def test_empty_sheet_and_unannotated_sheet(tmp_path):
    r = _audit_rows(tmp_path, [])
    assert r["records"]["total"] == 0 and r["imbalance"] == {"labelled": 0, "missing_classes": list(S.STANCE_LABELS), "majority_class": None}
    assert not any(d["possible"] for d in r["feasibility_four_classes"]["designs"].values())
    r = _audit_rows(tmp_path, [_row(i, "") for i in range(3)], "blank.csv")
    assert r["records"]["unannotated"] == 3 and r["eligibility"]["valid_stance_labels"] == 0


def test_missing_column_is_refused(tmp_path):
    with pytest.raises(A.UnsupportedDesign, match="confidence"):
        A.audit(_write(tmp_path / "y.csv", [], [c for c in SHEET_FIELDS if c != "confidence"]))


def test_script_is_never_reported_as_language(world):
    r = A.audit(world[2])
    assert r["script"]["counts"] == {"Latin": 25} and "English" not in json.dumps(r["script"]["counts"])
    assert r["script"]["language"].startswith("not recorded")


# --- duplicates and consistency ----------------------------------------------------------------------------------

def test_duplicates_and_conflicts(tmp_path):
    h = sha256_text("same")
    rows = [_row(0, "Support", normalised_text_sha256=h), _row(1, "Oppose", normalised_text_sha256=h),
            _row(2, "Neutral", normalised_text_sha256="q"), _row(3, "Neutral", normalised_text_sha256="q"), _row(4, "Neutral", group_size="3")]
    assert _audit_rows(tmp_path, rows)["duplicates"] == {"groups": 2, "items": 4, "groups_with_conflicting_labels": 1,
                                                        "items_standing_for_several_submissions": 1}


def test_near_duplicate_pairs():
    t = {"a": "one two three four five six seven eight nine ten", "b": "One two three four five six seven eight nine TEN eleven",
         "c": "entirely different words here", "d": ""}
    assert A.near_duplicate_pairs(t) == [("a", "b")] and A.near_duplicate_pairs(t, 0.95) == []


def test_metadata_drift_is_detected(world):
    tmp, rows, _, blank = world
    changed = [dict(r) for r in rows[1:]]
    changed[0]["normalised_text_sha256"] = "0" * 64
    r = A.audit(_write(tmp / "B" / "l.csv", changed), blank, source_root=tmp / "src")
    c = r["consistency_with_blank_sheet"]
    assert not c["ok"] and c["items_missing"] == 1 and c["metadata_values_changed"] == {"normalised_text_sha256": 1}
    assert r["source_check"]["items_not_matching_source_text"] == 1


def test_changed_handed_out_sheet_is_reported(world):
    tmp, rows, sheet, _ = world
    given = _write(sheet.parent / "with_text.csv", [r if i < 4 else r | dict.fromkeys(S.label_fields("mygov"), "") for i, r in enumerate(rows)])
    (sheet.parent / "manifest.json").write_text(json.dumps({"outputs": {given.name: {"sha256": "other"}}}), encoding="utf-8")
    f = A.audit(sheet)["annotation_folder"]
    assert f["listed_files"] == {given.name: "changed"} and not f["labelled_file_listed_in_manifest"]
    assert f["labels_in_handed_out_sheet"] == {"items": 4, "same_in_labelled_file": 4}


def test_earlier_labels_comparison():
    now = pd.DataFrame([_row(0, "Support"), _row(1, "OFF_TOPIC"), _row(2, "Neutral"), _row(3, "Support")])
    old = pd.DataFrame([_row(0, "Support"), _row(1, "Oppose"), _row(2, ""), _row(9, "Neutral")])
    e = A.earlier_labels(now, old)
    assert (e["shared_items"], e["same_decision"], e["both_gave_a_stance"]) == (2, 1, 1)
    assert e["earlier_to_current"]["Oppose"] == {"EXCLUDE:OFF_TOPIC": 1}


# --- feasibility -------------------------------------------------------------------------------------------------

def test_single_example_class_supports_no_four_class_design(world):
    f = A.audit(world[2])["feasibility_four_classes"]
    assert f["largest_possible_k"] == 0 and f["per_class"]["Oppose"]["status"] == "not measurable"
    assert all(not d["possible"] and "Oppose" in d["classes_below_need"] for d in f["designs"].values())


def test_missing_class_is_absent_not_ignored():
    f = A.feasibility(["Support"] * 300 + ["Neutral"] * 300, range(600))
    assert f["per_class"]["Oppose"]["status"] == "absent" and not f["designs"]["stratified_grouped_5_fold"]["possible"]
    two = A.feasibility(["Support"] * 300 + ["Neutral"] * 300, range(600), ("Support", "Neutral"))
    assert all(d["enough_items"] for d in two["designs"].values())


def test_extreme_imbalance_runs_but_lacks_items():
    labels = ["Support"] * 5000 + ["Neutral"] * 40 + ["Oppose"] * 5 + ["Unclear"] * 31
    d = A.feasibility(labels, range(len(labels)))["designs"]
    assert d["stratified_grouped_5_fold"]["possible"] and not d["stratified_grouped_5_fold"]["enough_items"]
    assert d["stratified_grouped_5_fold"]["classes_below_need"] == ["Oppose"] and not d["stratified_grouped_10_fold"]["possible"]


def test_groups_not_rows_count():
    labels = ["Support", "Oppose"] * 10
    with pytest.raises(A.UnsupportedDesign, match="Oppose 1"):
        A.check_cv(labels, [f"g{i}" if i % 2 == 0 else "same" for i in range(20)], 5, ("Support", "Oppose"))


@pytest.mark.parametrize("k, message", [(0, "at least 2"), (1, "at least 2"), (99, "independent group"), (5, "too few")])
def test_invalid_cross_validation_is_refused(k, message):
    labels = ["Support"] * 6 + ["Oppose"] * 6 + ["Neutral"] * 6 + ["Unclear"] * 4
    with pytest.raises(A.UnsupportedDesign, match=message):
        A.check_cv(labels, range(22), k)
    A.check_cv(labels, range(22), 4)
    with pytest.raises(A.UnsupportedDesign, match="length"):
        A.check_cv(labels, range(3), 2)


def test_finetune_report_names_classes_that_are_too_small():
    w = LS.class_warnings(["Support"] * 6 + ["Oppose"], [str(i) for i in range(7)], 5)
    assert [x.split(":")[0] for x in w] == ["Oppose", "Neutral", "Unclear"] and "1 independent" in w[0]
    df = pd.DataFrame({"item_id": [str(i) for i in range(12)], "text": [_text(i) for i in range(12)],
                       "stance": ["Support"] * 6 + ["Neutral"] * 5 + ["Oppose"], "text_group_id": [str(i) for i in range(12)]})

    class Fake:
        def fit(self, x, y):
            return self

        def predict(self, x):
            return ["Support"] * len(x)
    log: list[str] = []
    rep, _ = LS.evaluate(df, Fake, lambda t: ["Neutral"] * len(t), k=2, log=log.append)
    assert len(rep["class_warnings"]) == 2 and sum("[WARNING]" in x for x in log) == 2
    md = LS.render_report(rep, {"muril_model": "m", "muril_revision": "r", "muril_params": {}})
    assert md.count("Too few examples") == 2


# --- eligibility, provenance, steward ----------------------------------------------------------------------------

def test_one_annotator_gives_no_verified_labels(world):
    e = A.audit(world[2])["eligibility"]
    assert e["valid_stance_labels"] == 20 == e["needs_second_annotator"] and e["provisional_single_annotator"]["items"] == 18
    assert e["training_eligible"] == e["evaluation_eligible"] == e["independently_verified_labels"] == 0
    assert e["annotation_method"] == {"HUMAN_INDEPENDENT": 0, "AI_ASSISTED": 0, "UNKNOWN": 25}


def test_verified_needs_a_different_annotator_agreement_and_human_provenance(world):
    tmp, rows, sheet, _ = world
    b = [r | {"annotator_id": "ann_two", "needs_review": "no", "needs_review_reason": ""} for r in rows]
    b[2] |= {"stance": "Neutral"}                                       # disagreement
    b[3] |= {"needs_review": "yes", "needs_review_reason": "OTHER"}     # B asked for review
    b[4] |= {"annotator_id": "ann_one"}                                 # same person twice
    bs = _write(tmp / "b.csv", b)
    prov = tmp / "prov.csv"
    write_csv(prov, [{"item_id": r["item_id"], "annotation_method": A.AI if i % 2 else A.HUMAN} for i, r in enumerate(rows[:-1])],
              ["item_id", "annotation_method"])
    e = A.audit(sheet, b=bs, provenance=prov)["eligibility"]
    assert e["second_annotator_present"] == 19 and e["training_eligible"] == 20 - 5   # 0, 1 flagged; 2, 3, 4 above
    assert e["evaluation_eligible"] == len([i for i in range(5, 20) if i % 2 == 0])
    assert e["annotation_method"]["UNKNOWN"] == 1
    write_csv(tmp / "bad.csv", [{"item_id": "SYN-0001", "annotation_method": "expert"}], ["item_id", "annotation_method"])
    with pytest.raises(A.UnsupportedDesign):
        A.audit(sheet, provenance=tmp / "bad.csv")


def test_steward_evidence_reads_pace_only(tmp_path):
    wb = tmp_path / "wb1"
    wb.mkdir()
    write_csv(wb / "review_workbench.csv", [
        {"item_id": str(i), "status": "APPROVED", "reviewed_by": "ann_one", "reviewed_utc": f"2026-01-01T10:00:{s:02d}+00:00",
         "original_text": "secret"} for i, s in enumerate([0, 0, 1, 40])] + [{"item_id": "9", "status": "PENDING"}],
        ["item_id", "status", "reviewed_by", "reviewed_utc", "original_text"])
    e = A.steward_evidence([wb], {"ann_one"})["wb1"]
    assert e == {"items": 5, "approved": 4, "reviewers": 1, "reviewer_id_equals_annotator_id": True,
                 "approved_within_2_seconds_of_the_previous": 2, "minutes_first_to_last": 0.7}


# --- privacy and unchanged sources -------------------------------------------------------------------------------

def test_report_contains_no_text_ids_or_annotators(world, capsys):
    tmp, rows, sheet, blank = world
    before = sha256_file(sheet)
    out = tmp / "audit.json"
    args = ["--sheet", str(sheet), "--original", str(blank), "--items", str(_write(tmp / "i.csv", [
        {"item_id": r["item_id"], "stratum": "s"} for r in rows], ["item_id", "stratum"])), "--source-root", str(tmp / "src"), "--out", str(out)]
    assert A.main(args) == 0
    seen = out.read_text(encoding="utf-8") + capsys.readouterr().out
    assert not any(x in seen for r in rows for x in (r["item_id"], r["display_text"], r["rationale"], "ann_one"))
    assert sha256_file(sheet) == before
    assert A.main(args) == 2 and "already exists" not in seen   # never overwritten
    for bad in ({"a": rows[3]["display_text"]}, {"x": [f"see {rows[3]['item_id']}"]}, {"ann_one": 1}, {"r": rows[5]["rationale"]}):
        with pytest.raises(A.PrivacyError):
            A.assert_aggregate_only(bad, pd.DataFrame(rows))


def test_unexpected_errors_do_not_quote_the_data(world, capsys, monkeypatch):
    def boom(*a, **k):
        raise ValueError("a private sentence from a comment")
    monkeypatch.setattr(A, "audit", boom)
    assert A.main(["--sheet", str(world[2]), "--no-source-check"]) == 2
    err = capsys.readouterr().err
    assert "ValueError" in err and "private sentence" not in err


# --- review queue and corrections --------------------------------------------------------------------------------

def test_queue_holds_ids_rows_and_reasons_only(world):
    tmp, rows, sheet, _ = world
    old = _write(tmp / "old.csv", [_row(9, "Support"), _row(10, "Support"), _row(11, "Neutral")])
    before = sha256_file(sheet)
    res = R.queue(sheet, tmp / "q", old)
    q = pd.read_csv(tmp / "q" / "review_queue.csv", dtype=str)
    assert list(q.columns) == ["row_number", "item_id", "reasons"] and sha256_file(sheet) == before
    by = q.set_index("item_id").reasons
    assert by["SYN-0000"].startswith("PRIVACY") and "DIFFERS_FROM_EARLIER_LABEL" in by["SYN-0009"] and "RARE_CLASS" in by["SYN-0009"]
    assert q.set_index("item_id").row_number["SYN-0000"] == "2" and res["privacy"] == 1
    for f in (tmp / "q").iterdir():
        t = f.read_text(encoding="utf-8")
        assert not any(r["display_text"] in t or r["rationale"] in t for r in rows)
    re_sheet = pd.read_csv(tmp / "q" / "privacy_recheck_sheet.csv", dtype=str, keep_default_na=False)
    assert re_sheet.item_id.tolist() == ["SYN-0000"] and not any(S.is_annotated(r, "mygov") for r in re_sheet.to_dict("records"))
    prov = pd.read_csv(tmp / "q" / "annotation_provenance.csv", dtype=str, keep_default_na=False)
    assert len(prov) == 25 and set(prov.annotation_method) == {""}   # for the annotator to fill in, never guessed
    with pytest.raises(FileExistsError):
        R.queue(sheet, tmp / "q")


def test_recheck_sheet_goes_through_the_steward_tool_and_back(world, monkeypatch):
    from ml.indian_stance import steward_review as SR
    tmp, rows, sheet, _ = world
    monkeypatch.setattr(SR, "check_storage", lambda *a, **k: None)
    R.queue(sheet, tmp / "q")
    SR.prepare(tmp / "q" / "privacy_recheck_sheet.csv", tmp / "wb", tmp / "src", subset="all")
    assert SR.status(tmp / "wb")["status"] == {"PENDING": 1}      # nothing is approved by the tooling
    with pytest.raises(SR.ReviewError):
        SR.export(tmp / "wb")
    SR.approve(tmp / "wb", "SYN-0000", "[NAME] corrected synthetic text", "synthetic steward")
    before = sha256_file(sheet)
    res = R.apply_corrections(sheet, SR.export(tmp / "wb"), tmp / "A_v2")
    new = pd.read_csv(tmp / "A_v2" / "labelled.csv", dtype=str, keep_default_na=False)
    old = pd.read_csv(sheet, dtype=str, keep_default_na=False)
    assert res["texts_changed"] == 1 and res["privacy_flags_still_without_correction"] == 0 and sha256_file(sheet) == before
    assert new.display_text[0] == "[NAME] corrected synthetic text" and new.drop(columns="display_text").equals(old.drop(columns="display_text"))


def test_merge_steward_corrections_replace_earlier_approval(tmp_path, monkeypatch):
    from ml.indian_stance import steward_review as SR
    monkeypatch.setattr(SR, "check_storage", lambda *a, **k: None)

    def export(d, rows):
        d.mkdir()
        write_csv(d / "steward_redactions.csv", [{"item_id": i, "redacted_text": t} for i, t in rows], ["item_id", "redacted_text"])
        (d / "export_manifest.json").write_text(json.dumps({"sha256": sha256_file(d / "steward_redactions.csv")}), encoding="utf-8")
        return d / "steward_redactions.csv"
    (tmp_path / "sp").mkdir()
    write_csv(tmp_path / "sp" / "sprint_items.csv", [{"item_id": "a"}, {"item_id": "b"}], ["item_id"])
    first, later = export(tmp_path / "e1", [("a", "first text"), ("b", "other text")]), export(tmp_path / "e2", [("a", "fixed text")])
    with pytest.raises(LS.SprintError, match="different text"):
        LS.merge_steward([first, later], tmp_path / "sp", tmp_path / "m0")
    res = LS.merge_steward([first], tmp_path / "sp", tmp_path / "m1", corrections=[later])
    got = pd.read_csv(res["out"], dtype=str).set_index("item_id").redacted_text.to_dict()
    assert got == {"a": "fixed text", "b": "other text"} and list(res["corrections_by_export"].values()) == [1]


def test_private_outputs_are_refused_inside_tracked_folders(world):
    with pytest.raises(LS.SprintError, match="not gitignored"):
        R.queue(world[2], LS.REPO_ROOT / "reports" / "queue_should_not_exist")


# --- follow-up sampling ------------------------------------------------------------------------------------------

@pytest.fixture
def pool():
    rows = [_row(i, "", legacy_annotation_batch="pilot_50" if i < 10 else "main", possible_truncation=str(i % 9 == 0),
                 script_detected="Devanagari" if i == 11 else "Latin") for i in range(130)]
    items = pd.DataFrame(rows)
    main = items.legacy_annotation_batch == "main"
    words = {r: 5 + int(r) % 40 for r in items.representative_comment_id}
    items = pd.concat([P.add_strata(items[main], words), items[~main].assign(stratum="pilot", length_band="")]).sort_index()
    return items, {f"SYN-{i:04d}" for i in range(10, 40)}


def test_inventory_counts(pool):
    items, used = pool
    r = P.inventory(items, used, {"SYN-0050", "SYN-0001"})
    assert (r["annotation_pool"], r["pilot_items_excluded"], r["main_items"], r["already_selected"], r["remaining"]) == (130, 10, 120, 30, 90)
    assert r["remaining_with_steward_approved_text"] == 1 and sum(r["remaining_by_stratum"].values()) == 90


def test_selection_is_reproducible_disjoint_and_excludes_used_and_pilot(pool):
    items, used = pool
    one, two = (P.select(items, used, n_eval=30, n_enrich=20) for _ in range(2))
    assert one[0].item_id.tolist() == two[0].item_id.tolist() and one[1].item_id.tolist() == two[1].item_id.tolist() and one[2] == two[2]
    assert P.select(items, used, n_eval=30, n_enrich=20, seed=1)[0].item_id.tolist() != one[0].item_id.tolist()
    ev, en = set(one[0].item_id), set(one[1].item_id)
    pilot = set(items.item_id[items.legacy_annotation_batch == "pilot_50"])
    assert len(ev) == 30 and len(en) == 20 and not ev & en and not (ev | en) & (used | pilot)
    assert one[2]["seed"] == P.SEED and one[2]["left_after_selection"] == 40


def test_evaluation_set_does_not_depend_on_hints(pool):
    items, used = pool
    hints = {f"SYN-{i:04d}": "Oppose" for i in range(40, 60)}
    plain, hinted = P.select(items, used, n_eval=30, n_enrich=20), P.select(items, used, n_eval=30, n_enrich=20, hints=hints)
    assert plain[0].item_id.tolist() == hinted[0].item_id.tolist()
    free = set(hints) - set(plain[0].item_id)
    assert free <= set(hinted[1].item_id) or len(free) > 20
    assert hinted[2]["enrichment"]["by_reason"]["earlier_label_oppose_or_unclear"] == min(20, len(free))


def test_near_duplicates_never_cross_sets_or_reuse_seen_texts(pool):
    items, used = pool
    pairs = [("SYN-0012", "SYN-0050"), ("SYN-0050", "SYN-0051"), ("SYN-0060", "SYN-0061"), ("SYN-0002", "SYN-0070")]
    pilot = set(items.item_id[items.legacy_annotation_batch == "pilot_50"])
    ev, en, rep = P.select(items, used | pilot, pairs, n_eval=50, n_enrich=36)
    got = set(ev.item_id) | set(en.item_id)
    assert not got & {"SYN-0050", "SYN-0051", "SYN-0070"} and len(got & {"SYN-0060", "SYN-0061"}) == 1
    assert (rep["left_out_near_duplicate_of_used_item"], rep["left_out_repeat_within_remaining"], rep["available"]) == (3, 1, 86)
    with pytest.raises(LS.SprintError, match="cannot draw"):
        P.select(items, used | pilot, pairs, n_eval=50, n_enrich=37)


def test_overlap_check_catches_leakage(pool):
    items, used = pool
    ev, en, _ = P.select(items, used, n_eval=10, n_enrich=10)
    for a, b, u, pairs in ((ev, pd.concat([en, ev.head(1)]), set(), ()), (ev, en, {ev.item_id[0]}, ()), (ev, en, set(), [(ev.item_id[0], en.item_id[0])])):
        with pytest.raises(LS.SprintError, match="overlap"):
            P.check_disjoint(a, b, u, pairs)


def test_select_command_writes_blank_metadata_only_sheets(world, capsys, monkeypatch):
    tmp, _, sheet, _ = world
    items = _write(tmp / "items.csv", [_row(i, "", legacy_annotation_batch="pilot_50" if i >= 55 else "main") for i in range(60)], S.MYGOV_ITEM_FIELDS)
    args = ["select", "--items", str(items), "--selected", str(sheet), "--source-root", str(tmp / "src"), "--out-dir", str(tmp / "next"),
            "--n-evaluation", "12", "--n-enrichment", "8", "--report", str(tmp / "rep.json")]
    assert P.main(args) == 0
    out = tmp / "next"
    a, b = (pd.read_csv(out / f"mygov_evaluation_annotator_{s}.csv", dtype=str, keep_default_na=False) for s in "AB")
    assert a.equals(b) and len(a) == 12 and list(a.columns) == S.MYGOV_BATCH_FIELDS
    assert not any(S.is_annotated(r, "mygov") for r in a.to_dict("records")) and set(a.legacy_annotation_batch) == {"evaluation"}
    everything = "".join(f.read_text(encoding="utf-8") for f in out.iterdir())
    assert not any(_text(i) in everything for i in range(60))
    assert "SYN-" not in (tmp / "rep.json").read_text(encoding="utf-8") + capsys.readouterr().out
    assert json.loads((tmp / "rep.json").read_text(encoding="utf-8"))["selection"]["evaluation"]["items"] == 12
    assert P.main(args) == 2   # write-once


# --- timing ------------------------------------------------------------------------------------------------------

def test_timing_measures_without_scoring():
    from ml.indian_stance import model_timing as T
    calls: list[int] = []

    def load():
        return lambda texts: calls.append(len(texts)) or ["Neutral"] * len(texts)
    r = T.measure(load, ["invented one", "invented two"], singles=3)
    assert calls == [1, 1, 1, 1, 2] and r["batch_items"] == 2 and r["peak_memory_gb"] > 0
    assert not any(k in json.dumps(r) for k in ("accuracy", "f1"))
    with pytest.raises(ValueError):
        T.measure(load, [])


# --- AI-assisted labels never become human labels ----------------------------------------------------------------

def test_build_labels_leaves_out_items_not_recorded_as_independent(tmp_path, monkeypatch):
    from ml.indian_stance import agreement as G
    monkeypatch.setattr(G, "_private", lambda p: None)
    rows = [_row(i, "Support" if i % 2 else "Neutral") for i in range(6)]
    a = _write(tmp_path / "a.csv", rows)
    b = _write(tmp_path / "b.csv", [r | {"annotator_id": "ann_two"} for r in rows])
    prov = tmp_path / "prov.csv"
    write_csv(prov, [{"item_id": f"SYN-{i:04d}", "annotation_method": m} for i, m in enumerate([A.HUMAN, A.AI, "", A.HUMAN, A.UNKNOWN])],
              ["item_id", "annotation_method"])          # item 5 is not listed at all
    s = G.build_labels([a], [b], None, tmp_path / "labels.csv", provenance=[prov])
    assert pd.read_csv(tmp_path / "labels.csv").item_id.tolist() == ["SYN-0000", "SYN-0003"]
    assert s["dropped"]["not_recorded_as_independent"] == 4 and len(s["inputs"]["provenance"]) == 1
    plain = G.build_labels([a], [b], None, tmp_path / "all.csv")
    assert plain["rows"] == 6 and "not_recorded_as_independent" not in plain["dropped"]
