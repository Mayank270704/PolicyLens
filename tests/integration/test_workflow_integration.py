import json

import pytest

from scripts.annotation import finalize, progress, schema, setup, state, validate
from tests.unit.test_validate import make_row


def _write(path, rows):
    schema.write_rows_atomic(path, rows, schema.REQUIRED_COLUMNS)


# ---- historical-file immutability (runs against the real repository) ----

def test_historical_and_corpus_files_match_recorded_baseline():
    """This is the project-wide guarantee the whole annotation experiment
    depends on: nothing in this workflow may ever modify the canonical
    corpus or the pre-existing historical annotation files. If
    protected_baseline.json doesn't exist yet, this test creates it from
    the current (already-verified-untouched) file contents and passes;
    on every later run it must find zero drift."""
    setup.build_protected_baseline()
    problems = setup.check_protected_baseline()
    assert problems == [], f"Protected file(s) changed since baseline: {problems}"


# ---- export integrity (Task 5) -------------------------------------------

def _complete_fixture_batch(tmp_path):
    rows = [
        make_row(comment_id="PL-1", source_dataset="dsA", word_count="3",
                 annotator_label="Support", annotation_confidence="3"),
        make_row(comment_id="PL-2", source_dataset="dsA", word_count="15",
                 annotator_label="Unclear", annotation_confidence="1", annotation_notes="torn, D5"),
        make_row(comment_id="PL-3", source_dataset="dsB", word_count="30", exclusion_code="SPAM"),
    ]
    batch_path = tmp_path / "batch.csv"
    backup_path = tmp_path / "batch.original_backup.csv"
    # backup = same rows but blank labels (the pristine pre-annotation state)
    backup_rows = [
        {**r, "annotator_label": "", "exclusion_code": "", "annotation_confidence": "", "annotation_notes": ""}
        for r in rows
    ]
    _write(backup_path, backup_rows)
    _write(batch_path, rows)
    return batch_path, backup_path


def test_finalize_succeeds_on_a_fully_annotated_batch(tmp_path):
    batch_path, backup_path = _complete_fixture_batch(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")
    repeat_batch_path = tmp_path / "repeat_pass_batch.csv"  # does not exist -- fine, no repeat ids
    output_csv = tmp_path / "finalized" / "final.csv"
    report_path = tmp_path / "finalized" / "report.json"

    report = finalize.run_finalize(
        batch_path=batch_path, backup_path=backup_path, plan_path=plan_path,
        repeat_batch_path=repeat_batch_path, output_csv_path=output_csv, report_path=report_path,
    )

    assert report["row_count"] == 3
    assert report["labeled_count"] == 2
    assert report["excluded_count"] == 1
    assert report["stance_distribution"] == {"Support": 1, "Unclear": 1}
    assert report["exclusion_distribution"] == {"SPAM": 1}
    assert report["validation"]["errors"] == 0
    assert output_csv.exists()
    assert report_path.exists()
    assert report["gold_standard_claim"].startswith("NOT MADE")


def test_finalize_does_not_modify_the_source_batch(tmp_path):
    batch_path, backup_path = _complete_fixture_batch(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")
    repeat_batch_path = tmp_path / "repeat_pass_batch.csv"
    output_csv = tmp_path / "finalized" / "final.csv"
    report_path = tmp_path / "finalized" / "report.json"

    before_hash = schema.sha256_file(batch_path)
    finalize.run_finalize(
        batch_path=batch_path, backup_path=backup_path, plan_path=plan_path,
        repeat_batch_path=repeat_batch_path, output_csv_path=output_csv, report_path=report_path,
    )
    after_hash = schema.sha256_file(batch_path)
    assert before_hash == after_hash


def test_finalize_refuses_when_batch_incomplete(tmp_path):
    rows = [
        make_row(comment_id="PL-1", annotator_label="Support", annotation_confidence="3"),
        make_row(comment_id="PL-2"),  # pending
    ]
    backup_rows = [{**r, "annotator_label": "", "exclusion_code": ""} for r in rows]
    batch_path = tmp_path / "batch.csv"
    backup_path = tmp_path / "batch.original_backup.csv"
    _write(batch_path, rows)
    _write(backup_path, backup_rows)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")

    with pytest.raises(finalize.FinalizationError, match="incomplete"):
        finalize.run_finalize(
            batch_path=batch_path, backup_path=backup_path, plan_path=plan_path,
            repeat_batch_path=tmp_path / "no_such_file.csv",
            output_csv_path=tmp_path / "out.csv", report_path=tmp_path / "report.json",
        )
    assert not (tmp_path / "out.csv").exists()


def test_finalize_refuses_when_text_was_edited_after_generation(tmp_path):
    batch_path, backup_path = _complete_fixture_batch(tmp_path)
    rows = schema.read_rows(batch_path)
    rows[0]["comment_text"] = "This was edited by hand after the batch was generated."
    schema.write_rows_atomic(batch_path, rows, schema.REQUIRED_COLUMNS)

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")

    with pytest.raises(finalize.FinalizationError, match="Validation failed"):
        finalize.run_finalize(
            batch_path=batch_path, backup_path=backup_path, plan_path=plan_path,
            repeat_batch_path=tmp_path / "no_such_file.csv",
            output_csv_path=tmp_path / "out.csv", report_path=tmp_path / "report.json",
        )


def test_finalize_refuses_without_a_backup_file(tmp_path):
    rows = [make_row(comment_id="PL-1", annotator_label="Support", annotation_confidence="3")]
    batch_path = tmp_path / "batch.csv"
    _write(batch_path, rows)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")

    with pytest.raises(finalize.FinalizationError, match="No original backup"):
        finalize.run_finalize(
            batch_path=batch_path, backup_path=tmp_path / "missing_backup.csv", plan_path=plan_path,
            repeat_batch_path=tmp_path / "no_such_file.csv",
            output_csv_path=tmp_path / "out.csv", report_path=tmp_path / "report.json",
        )


def test_finalize_accounts_for_the_full_original_sample(tmp_path):
    """If a row was ever dropped between backup and working file, finalize
    must refuse rather than silently exporting a partial dataset."""
    rows = [
        make_row(comment_id="PL-1", annotator_label="Support", annotation_confidence="3"),
        make_row(comment_id="PL-2", annotator_label="Oppose", annotation_confidence="3"),
    ]
    backup_rows = [{**r, "annotator_label": "", "exclusion_code": ""} for r in rows]
    batch_path = tmp_path / "batch.csv"
    backup_path = tmp_path / "backup.csv"
    _write(backup_path, backup_rows)
    _write(batch_path, rows[:1])  # one row silently dropped

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")

    with pytest.raises(finalize.FinalizationError):
        finalize.run_finalize(
            batch_path=batch_path, backup_path=backup_path, plan_path=plan_path,
            repeat_batch_path=tmp_path / "no_such_file.csv",
            output_csv_path=tmp_path / "out.csv", report_path=tmp_path / "report.json",
        )


# ---- end-to-end wiring: validate -> progress -> finalize -----------------
#
# This section used to read data/annotations/new_experiment/annotation_batch_001.csv. That file is gitignored
# (it holds real comment text), so the test failed in every clean checkout. It now generates a SYNTHETIC batch
# of the protocol's size in tmp_path and runs the same checks through the same code. To check the real local
# batch, run:  python scripts/annotation/validate.py   (it reads that file and its backup by default).

BATCH_SIZE = 250  # the sample size fixed by the protocol; finalize must account for every item
SOURCE_DATASETS = ("consultation_compilation_2017_18", "get_involved_questionnaire_2017_18",
                   "individual_comments_2016_18")


def _generated_blank_batch(tmp_path, n=BATCH_SIZE):
    """Deterministic synthetic stand-in for a freshly generated batch: PL- ids, blank label columns, all three
    source datasets, every length tertile. The backup is made by the workflow's own state.ensure_backup."""
    rows = []
    for i in range(1, n + 1):
        words = (3, 15, 30)[i % 3]                                      # short / medium / long tertiles
        rows.append(make_row(comment_id=f"{schema.COMMENT_ID_PREFIX}{i:06d}",
                             comment_text=f"Synthetic comment {i:03d} " + "word " * (words - 3),
                             source_unique_id=str(1000 + i), source_dataset=SOURCE_DATASETS[(i // 3) % 3],
                             language="French" if i % 5 == 0 else "English", word_count=str(words)))
    batch_path = tmp_path / "annotation_batch.csv"
    backup_path = tmp_path / "annotation_batch.original_backup.csv"
    _write(batch_path, rows)
    assert state.ensure_backup(batch_path, backup_path) is True
    return batch_path, backup_path


def _annotate_every_row(rows):
    """Synthetic labels for synthetic rows: all four stances plus an exclusion, with the notes the validator
    requires (Unclear) and recommends (Oppose). Only label columns change."""
    cycle = [("Support", "", "3", ""), ("Oppose", "", "2", "synthetic note"), ("Neutral", "", "3", ""),
             ("Unclear", "", "1", "synthetic note"), ("", "OFF_TOPIC", "", "")]
    return [{**r, "annotator_label": lab, "exclusion_code": exc, "annotation_confidence": conf,
             "annotation_notes": notes}
            for r, (lab, exc, conf, notes) in zip(rows, cycle * (len(rows) // len(cycle) + 1))]


def test_full_pipeline_on_a_generated_250_item_batch_is_internally_consistent(tmp_path):
    """The checks this test always made, now on a generated batch rather than a local-only file: schema valid,
    a row count of 250, and the immutability check passing against the batch's own backup. Then the rest of the
    wiring on the completed batch: progress reports it complete and finalize accounts for every item."""
    batch_path, backup_path = _generated_blank_batch(tmp_path)

    # freshly generated (blank) batch
    fieldnames, rows = schema.read_rows_with_fieldnames(batch_path)
    assert fieldnames == schema.REQUIRED_COLUMNS
    assert len(rows) == BATCH_SIZE
    backup_rows = schema.read_rows(backup_path)
    errors = [i for i in validate.validate_batch(rows, fieldnames=fieldnames, backup_rows=backup_rows)
              if i.severity == "ERROR"]
    assert errors == []
    blank = progress.build_report(rows)
    assert (blank["total_comments"], blank["pending_comments"], blank["completion_percentage"]) == (BATCH_SIZE, BATCH_SIZE, 0.0)
    assert blank["n_strata"] == 9                                        # 3 source datasets x 3 length tertiles

    # annotation changes only label columns: still valid against the backup, and now complete
    schema.write_rows_atomic(batch_path, _annotate_every_row(rows), fieldnames)
    fieldnames, done = schema.read_rows_with_fieldnames(batch_path)
    errors = [i for i in validate.validate_batch(done, fieldnames=fieldnames, backup_rows=backup_rows,
                                                 require_complete=True) if i.severity == "ERROR"]
    assert errors == []
    full = progress.build_report(done)
    assert (full["pending_comments"], full["completion_percentage"]) == (0, 100.0)

    # finalize accounts for the whole sample
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"repeat_subset_comment_ids": []}), encoding="utf-8")
    report = finalize.run_finalize(
        batch_path=batch_path, backup_path=backup_path, plan_path=plan_path,
        repeat_batch_path=tmp_path / "no_repeat_pass.csv",
        output_csv_path=tmp_path / "finalized" / "final.csv", report_path=tmp_path / "finalized" / "report.json",
    )
    assert report["row_count"] == BATCH_SIZE == report["labeled_count"] + report["excluded_count"]
    assert report["stance_distribution"] == {"Neutral": 50, "Oppose": 50, "Support": 50, "Unclear": 50}
    assert report["exclusion_distribution"] == {"OFF_TOPIC": 50}
    assert report["validation"]["errors"] == 0


def test_immutability_check_catches_one_edited_comment_in_a_generated_batch(tmp_path):
    """Negative control for the test above: at full batch size, the backup comparison flags exactly the one
    comment whose text was edited, so a clean result there is not vacuous."""
    batch_path, backup_path = _generated_blank_batch(tmp_path)
    fieldnames, rows = schema.read_rows_with_fieldnames(batch_path)
    rows[-1]["comment_text"] += " (edited)"
    errors = [(i.code, i.comment_id) for i in validate.validate_batch(
        rows, fieldnames=fieldnames, backup_rows=schema.read_rows(backup_path)) if i.severity == "ERROR"]
    assert errors == [("IMMUTABLE_FIELD_CHANGED", rows[-1]["comment_id"])]
