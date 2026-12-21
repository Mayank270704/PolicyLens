"""Dataset upload with column mapping, analysis jobs, and reports/exports -- with authentication enforced.

Analysis-job tests run the real orchestration (job runner + ml.pipeline.analyze_policy.analyze with its
progress callback) but with small stub models, so they are fast and deterministic. Real-model runs are
covered by scripts/verification/app_acceptance.py."""
from __future__ import annotations

import csv
import io
import json

import pytest

from backend.app.models.analysis_job import AnalysisJob
from backend.app.models.comment import Comment
from backend.app.models.concern import ConcernGroup
from backend.app.models.enums import ModelComponent, PredictionSource, StanceLabel
from backend.app.models.stance import StancePrediction
from backend.app.models.versioning import ModelVersion
from backend.app.services import analysis_jobs as jobs
from backend.app.services.reporting import csv_safe

PW = "Correct-Horse-42"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def admin(app_client):
    return app_client.post("/auth/setup", json={"username": "admin1", "password": PW,
                                                "setup_token": "test-setup-token-123"}).json()["token"]


@pytest.fixture(autouse=True)
def _stub_models_are_the_configured_ones(monkeypatch, tmp_path):
    """Freshness compares stored predictions with the configured model names; the stub models used by the
    job tests below stand in for the configured ones."""
    monkeypatch.setenv("POLICYLENS_SENTIMENT_MODEL", "stub-sentiment")
    monkeypatch.setenv("POLICYLENS_STANCE_MODEL", "tfidf")
    monkeypatch.setenv("POLICYLENS_STANCE_MODEL_DIR", str(tmp_path / "stub-stance"))


@pytest.fixture
def pid(app_client, admin):
    return app_client.post("/policies", headers=_h(admin), json={"title": "Synthetic Import Rules"}).json()["id"]


def _csv(rows: list[list[str]], delimiter=",", encoding="utf-8") -> bytes:
    buf = io.StringIO()
    csv.writer(buf, delimiter=delimiter).writerows(rows)
    return buf.getvalue().encode(encoding)


DATA = [["Response ID", "Feedback", "Lang", "Date"],
        ["r1", "The registration fee is too high for small makers.", "en", "2026-01-02"],
        ["r2", "Support the new safety inspection rule.", "en", "2026-01-03"],
        ["r3", "", "en", "2026-01-04"],
        ["r4", "Support the new safety inspection rule.", "en", "2026-01-05"],
        ["r2", "A repeated id with different text.", "en", "2026-01-06"]]


# ---- dataset import ------------------------------------------------------------------------

def test_mapping_suggestions_for_unusual_headers():
    from backend.app.services.dataset_import import suggest_mapping

    s = suggest_mapping(["Ref No", "Feedback Text", "Lang", "Received On", "Clause"])
    assert s == {"text_column": "Feedback Text", "record_id_column": "Ref No", "language_column": "Lang",
                 "date_column": "Received On", "section_column": "Clause"}
    s = suggest_mapping(["Respondent ID", "Your views on the draft (comment)", "Date of receipt"])
    assert s["text_column"] == "Your views on the draft (comment)" and s["record_id_column"] == "Respondent ID"
    assert s["date_column"] == "Date of receipt" and s["language_column"] is None
    # exact names win over partial ones, and a column is never suggested twice
    s = suggest_mapping(["comment", "comment date", "comment id"])
    assert s["text_column"] == "comment" and s["date_column"] == "comment date" and s["record_id_column"] == "comment id"
    assert suggest_mapping(["a", "b"]) == dict.fromkeys(s, None)


def test_preview_suggests_mapping_and_writes_nothing(app_client, admin, pid, db_session):
    r = app_client.post(f"/policies/{pid}/imports/preview", headers=_h(admin),
                        files={"file": ("survey.csv", _csv(DATA), "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["columns"] == DATA[0] and body["row_count"] == 5 and body["encoding"] == "utf-8"
    bom = app_client.post(f"/policies/{pid}/imports/preview", headers=_h(admin),
                          files={"file": ("excel.csv", _csv(DATA, encoding="utf-8-sig"), "text/csv")}).json()
    assert bom["encoding"] == "utf-8 (with BOM)" and bom["columns"] == DATA[0]  # BOM never leaks into a column name
    assert body["suggested_mapping"]["text_column"] == "Feedback"
    assert body["suggested_mapping"]["record_id_column"] == "Response ID"
    assert body["blank_counts"]["Feedback"] == 1
    assert db_session.query(Comment).count() == 0


def test_mapped_import_counts_created_merged_and_rejected_rows(app_client, admin, pid, db_session):
    r = app_client.post(f"/policies/{pid}/imports", headers=_h(admin),
                        files={"file": ("survey.csv", _csv(DATA), "text/csv")},
                        data={"text_column": "Feedback", "record_id_column": "Response ID", "language_column": "Lang",
                              "date_column": "Date", "dataset_label": "synthetic_survey"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["total_rows"], b["created_count"], b["incremented_count"], b["error_count"]) == (5, 2, 1, 2)
    msgs = {e["row_number"]: e["message"] for e in b["errors"]}
    assert "blank" in msgs[4] and "already appears on line 3" in msgs[6]  # file line numbers, header = 1
    c = db_session.query(Comment).filter(Comment.multiplicity == 2).one()
    assert c.source_metadata.source_dataset == "synthetic_survey" and c.source_metadata.submitted_at == "2026-01-03"
    runs = app_client.get(f"/policies/{pid}/import-runs", headers=_h(admin)).json()["items"]
    assert runs[0]["options"]["mapping"]["text_column"] == "Feedback" and runs[0]["requested_by"] == "admin1"


def test_reimporting_the_same_file_creates_nothing(app_client, admin, pid, db_session):
    files = lambda: {"file": ("survey.csv", _csv(DATA), "text/csv")}  # noqa: E731
    data = {"text_column": "Feedback", "record_id_column": "Response ID"}
    app_client.post(f"/policies/{pid}/imports", headers=_h(admin), files=files(), data=data)
    before = db_session.query(Comment).count()
    again = app_client.post(f"/policies/{pid}/imports", headers=_h(admin), files=files(), data=data).json()
    assert again["created_count"] == 0 and again["incremented_count"] == 0
    assert again["skipped_already_imported_count"] == 3
    assert db_session.query(Comment).count() == before


def test_without_an_id_column_stable_ids_make_reimport_idempotent_even_reordered(app_client, admin, pid, db_session):
    rows = [["text"], ["Alpha comment about fees."], ["Beta comment about safety."], ["Alpha comment about fees."]]
    data = {"text_column": "text"}
    first = app_client.post(f"/policies/{pid}/imports", headers=_h(admin),
                            files={"file": ("a.csv", _csv(rows), "text/csv")}, data=data).json()
    assert (first["created_count"], first["incremented_count"]) == (2, 1)
    reordered = [rows[0], rows[3], rows[2], rows[1]]
    again = app_client.post(f"/policies/{pid}/imports", headers=_h(admin),
                            files={"file": ("a.csv", _csv(reordered), "text/csv")}, data=data).json()
    assert again["created_count"] == 0 and again["skipped_already_imported_count"] == 3
    assert sum(c.multiplicity for c in db_session.query(Comment).all()) == 3


def test_semicolon_cp1252_file_is_read(app_client, admin, pid):
    raw = _csv([["Kommentar", "ID"], ["Café fees are too high – reduce them.", "1"]], delimiter=";", encoding="cp1252")
    prev = app_client.post(f"/policies/{pid}/imports/preview", headers=_h(admin),
                           files={"file": ("de.csv", raw, "text/csv")}).json()
    assert prev["delimiter"] == ";" and prev["encoding"] == "cp1252"
    assert prev["sample_rows"][0]["Kommentar"].startswith("Café")


@pytest.mark.parametrize("raw,needle", [
    (b"", "empty"),
    (b"\x00\x01PK\x03\x04", "binary"),
    (b"a,a\n1,2\n", "repeats"),
    (b",b\n1,2\n", "no name"),
])
def test_bad_files_are_refused_with_actionable_messages(app_client, admin, pid, raw, needle):
    r = app_client.post(f"/policies/{pid}/imports/preview", headers=_h(admin), files={"file": ("x.csv", raw, "text/csv")})
    assert r.status_code == 422 and needle in r.json()["error"]["message"]


def test_unknown_mapped_column_and_non_csv_extension(app_client, admin, pid):
    r = app_client.post(f"/policies/{pid}/imports", headers=_h(admin),
                        files={"file": ("x.csv", _csv(DATA), "text/csv")}, data={"text_column": "Nope"})
    assert r.status_code == 422 and "not in the file" in r.json()["error"]["message"]
    r = app_client.post(f"/policies/{pid}/imports/preview", headers=_h(admin),
                        files={"file": ("x.xlsx", b"PK", "application/octet-stream")})
    assert r.status_code == 422


def test_section_mapping_by_number_or_heading(app_client, admin, pid, db_session):
    app_client.post(f"/policies/{pid}/documents", headers=_h(admin),
                    files={"file": ("p.txt", b"Section 1 Scope\nWidgets.\nSection 2 Fees\nFees apply.", "text/plain")})
    rows = [["text", "clause"], ["Fees are fine as they are.", "2"], ["Scope is too wide for us.", "Section 1 Scope"],
            ["Mystery clause opinion here.", "Section 9"]]
    b = app_client.post(f"/policies/{pid}/imports", headers=_h(admin), files={"file": ("s.csv", _csv(rows), "text/csv")},
                        data={"text_column": "text", "section_column": "clause"}).json()
    assert b["created_count"] == 2 and b["error_count"] == 1 and "Section 9" in b["errors"][0]["message"]
    labels = {c.original_text[:4]: c.policy_section_id for c in db_session.query(Comment).all()}
    assert labels["Fees"] != labels["Scop"] and None not in labels.values()


# ---- analysis jobs ---------------------------------------------------------------------------

def _import(c, admin, pid, texts):
    rows = [["text"]] + [[t] for t in texts]
    return c.post(f"/policies/{pid}/imports", headers=_h(admin), files={"file": ("d.csv", _csv(rows), "text/csv")},
                  data={"text_column": "text"}).json()


TEXTS = [f"Comment {i} about {'fees and costs' if i % 2 else 'safety inspections'} for widget makers."
         for i in range(12)]


class _Sentiment:
    model_name, revision = "stub-sentiment", "s1"
    config = {"labels": {0: "Negative", 1: "Neutral", 2: "Positive"}}

    def predict(self, texts):
        from ml.pipeline.sentiment import SentimentResult
        return [SentimentResult("Negative" if "fees" in t else "Positive", 0.9) for t in texts]


def _stub_analyze(fail_stance=False, skip_sentiment=False):
    """The real analyze() orchestration with stub models patched in."""
    def run(db, policy_id, *, recluster, progress):
        import ml.pipeline.analyze_policy as ap

        orig = (ap._sentiment_step, ap._stance_step, ap._clusters_step)

        def sentiment_step(db, pid, report, allow_download, progress):
            if skip_sentiment:
                return "skipped", "model unavailable: stub says not cached"
            new, old = ap.run_sentiment(db, pid, _Sentiment(), report, progress)
            return "completed", f"scored {new}"

        def stance_step(db, pid, report, *a):
            if fail_stance:
                raise RuntimeError("stance exploded")
            from ml.pipeline.stance import StancePredictionResult

            class S:
                def predict_batch(self, items):
                    return [StancePredictionResult("Oppose" if "fees" in t else "Support", None, 0.0, "v1") for t, *_ in items]
            new, old = ap.run_stance(db, pid, S(), report, model_name="stub-stance", version_string="v1", config={},
                                     source_data_hash=None, note="stub", progress=progress)
            return "completed", f"{new} predictions"

        def clusters_step(db, pid, report, allow_download, recluster, offtopic_threshold):
            from ml.pipeline.grouping import AdaptiveConcernGrouper

            class E:
                model_name, dimension = "stub-embed", 2

                def embed(self, texts):
                    return [[1.0, 0.0] if "fees" in t else [0.0, 1.0] for t in texts]
            return ap.run_clusters(db, pid, E(), AdaptiveConcernGrouper(k=2), report, recluster, policy_text=[])
        ap._sentiment_step, ap._stance_step, ap._clusters_step = sentiment_step, stance_step, clusters_step
        try:
            ap.analyze(db, policy_id, recluster=recluster, progress=progress)
        finally:
            ap._sentiment_step, ap._stance_step, ap._clusters_step = orig
    return run


def _run(app_client, admin, pid, analyze_fn, monkeypatch, **body):
    runner = app_client.app.state.job_runner
    runner._analyze = analyze_fn
    monkeypatch.setattr(runner, "start", lambda: None)  # run synchronously below instead of on the thread
    r = app_client.post(f"/policies/{pid}/analysis-jobs", headers=_h(admin), json=body)
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert r.json()["status"] == "queued"
    runner._queue.get_nowait()
    runner.run_job(job_id)
    return app_client.get(f"/analysis-jobs/{job_id}", headers=_h(admin)).json()


def test_job_runs_the_pipeline_and_records_every_stage(app_client, admin, pid, monkeypatch):
    _import(app_client, admin, pid, TEXTS)
    job = _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    assert job["status"] == "completed", job
    assert [(s["name"], s["status"]) for s in job["stages"]] == [
        ("validate", "completed"), ("sentiment", "completed"), ("stance", "completed"), ("clusters", "completed")]
    sentiment = next(s for s in job["stages"] if s["name"] == "sentiment")
    assert (sentiment["done"], sentiment["total"]) == (12, 12)
    assert job["result"]["sentiment_scored"] == 12 and job["result"]["clustered"] == 12 and not job["result"]["stale"]
    ov = app_client.get(f"/policies/{pid}/review/overview", headers=_h(admin)).json()
    assert ov["sentiment"]["scored_count"] == 12 and ov["clusters"]["count"] == 2


def test_partial_when_a_model_is_unavailable_or_a_step_fails(app_client, admin, pid, monkeypatch):
    _import(app_client, admin, pid, TEXTS)
    job = _run(app_client, admin, pid, _stub_analyze(fail_stance=True, skip_sentiment=True), monkeypatch)
    assert job["status"] == "partial"
    st = {s["name"]: s for s in job["stages"]}
    assert st["sentiment"]["status"] == "skipped" and "not cached" in st["sentiment"]["message"]
    assert st["stance"]["status"] == "failed" and "stance exploded" in st["stance"]["message"]
    assert st["clusters"]["status"] == "completed"


def test_crash_outside_steps_is_failed_with_safe_error(app_client, admin, pid, monkeypatch):
    def boom(db, policy_id, *, recluster, progress):
        raise MemoryError("out of memory")
    job = _run(app_client, admin, pid, boom, monkeypatch)
    assert job["status"] == "failed" and "MemoryError" in job["error"]
    assert all(s["status"] == "failed" for s in job["stages"])


def test_second_concurrent_job_for_same_consultation_is_refused(app_client, admin, pid, monkeypatch):
    runner = app_client.app.state.job_runner
    monkeypatch.setattr(runner, "start", lambda: None)
    assert app_client.post(f"/policies/{pid}/analysis-jobs", headers=_h(admin), json={}).status_code == 202
    assert app_client.post(f"/policies/{pid}/analysis-jobs", headers=_h(admin), json={}).status_code == 409
    other = app_client.post("/policies", headers=_h(admin), json={"title": "Other"}).json()["id"]
    assert app_client.post(f"/policies/{other}/analysis-jobs", headers=_h(admin), json={}).status_code == 202


def test_restart_marks_unfinished_jobs_interrupted(app_client, admin, pid, monkeypatch, db_session):
    runner = app_client.app.state.job_runner
    monkeypatch.setattr(runner, "start", lambda: None)
    job_id = app_client.post(f"/policies/{pid}/analysis-jobs", headers=_h(admin), json={}).json()["id"]
    db_session.get(AnalysisJob, job_id).status = "running"
    db_session.commit()
    assert runner.recover_interrupted() == 1
    db_session.expire_all()
    job = db_session.get(AnalysisJob, job_id)
    assert job.status == "interrupted" and "stopped" in job.error and job.finished_at is not None


def test_rerun_is_incremental_and_staleness_is_reported(app_client, admin, pid, monkeypatch, db_session):
    _import(app_client, admin, pid, TEXTS)
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    runs_before = db_session.query(ModelVersion).filter(ModelVersion.component == ModelComponent.CLUSTERING).count()
    _import(app_client, admin, pid, ["A brand new comment about fees for widget makers."])
    status = app_client.get(f"/policies/{pid}/analysis/status", headers=_h(admin)).json()
    assert status["freshness"]["stale"] is True and status["freshness"]["unclustered_comments"] == 1
    job = _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    sentiment = next(s for s in job["stages"] if s["name"] == "sentiment")
    assert "scored 1" in sentiment["message"]  # only the new comment
    assert job["result"]["stale"] is False and job["result"]["clustered"] == 13
    assert db_session.query(ModelVersion).filter(ModelVersion.component == ModelComponent.CLUSTERING).count() == runs_before + 1


def test_document_change_after_clustering_triggers_recluster(app_client, admin, pid, monkeypatch):
    _import(app_client, admin, pid, TEXTS)
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    app_client.post(f"/policies/{pid}/documents", headers=_h(admin),
                    files={"file": ("p.txt", b"Section 1 Fees\nA fee applies to widget makers.", "text/plain")})
    assert app_client.get(f"/policies/{pid}/analysis/status", headers=_h(admin)).json()["freshness"]["document_changed_since_clustering"]
    job = _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    assert job["options"]["recluster"] is True and job["result"]["document_changed_since_clustering"] is False


# ---- reports ----------------------------------------------------------------------------------

def test_report_matches_dashboard_with_human_precedence_and_latest_run(app_client, admin, pid, monkeypatch, db_session):
    _import(app_client, admin, pid, TEXTS)
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch, force_recluster=True)  # two clustering runs exist
    first = db_session.query(Comment).order_by(Comment.id).first()  # model said Support or Oppose
    human = StanceLabel.NEUTRAL
    db_session.add(StancePrediction(comment_id=first.id, label=human, source=PredictionSource.HUMAN,
                                    annotator_or_model_ref="annotator:A", pass_number=1))
    db_session.commit()
    # a newer MODEL prediction must not override the human label
    mv = db_session.query(ModelVersion).filter(ModelVersion.component == ModelComponent.STANCE_CLASSIFIER).first()
    db_session.add(StancePrediction(comment_id=first.id, label=StanceLabel.OPPOSE, source=PredictionSource.MODEL,
                                    annotator_or_model_ref="model:later", model_version_id=mv.id, pass_number=1))
    db_session.commit()

    ov = app_client.get(f"/policies/{pid}/review/overview", headers=_h(admin)).json()
    rep = app_client.get(f"/policies/{pid}/report", headers=_h(admin)).json()
    full = app_client.get(f"/policies/{pid}/reports/summary.json", headers=_h(admin)).json()
    analytics = app_client.get(f"/policies/{pid}/analytics", headers=_h(admin)).json()
    assert db_session.query(ConcernGroup).filter(ConcernGroup.policy_document_id == pid).count() == 4  # 2 runs x 2
    assert rep["stance_distribution"] == ov["stance"]["distribution"] == analytics["stance_distribution"]
    assert rep["stance_distribution"].get("Neutral") == 1
    assert rep["concern_group_count"] == ov["clusters"]["count"] == analytics["concern_group_count"] == 2
    assert {d["label"]: d["count"] for d in full["stance"]["distribution"] if d["count"]} == ov["stance"]["distribution"]
    assert full["coverage"]["stance_human_labelled"] == ov["stance"]["human_labelled_count"] == 1
    assert full["concern_groups"]["cluster_count"] == 2


def test_downloads_have_formats_and_text_rules(app_client, admin, pid, monkeypatch):
    _import(app_client, admin, pid, ["=HYPERLINK(\"http://evil\") fees are high for widget makers."] + TEXTS[:7])
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    for kind, fmt, ctype in [("summary", "json", "application/json"), ("summary", "html", "text/html"),
                             ("summary", "pdf", "application/pdf"), ("sentiment-stance", "csv", "text/csv"),
                             ("concerns", "csv", "text/csv"), ("concerns", "json", "application/json"),
                             ("comments", "csv", "text/csv")]:
        r = app_client.get(f"/policies/{pid}/reports/{kind}.{fmt}", headers=_h(admin))
        assert r.status_code == 200 and r.headers["content-type"].startswith(ctype), (kind, fmt)
        assert "attachment" in r.headers["content-disposition"]
    pdf = app_client.get(f"/policies/{pid}/reports/summary.pdf", headers=_h(admin)).content
    assert pdf.startswith(b"%PDF")
    rows = list(csv.DictReader(io.StringIO(app_client.get(f"/policies/{pid}/reports/comments.csv", headers=_h(admin)).text)))
    assert rows[0]["text_redacted"].startswith("'=HYPERLINK")  # formula neutralised
    assert app_client.get(f"/policies/{pid}/reports/comments.pdf", headers=_h(admin)).status_code == 404


def test_restricted_consultation_exports_no_text(app_client, admin, pid, monkeypatch):
    app_client.patch(f"/policies/{pid}", headers=_h(admin), json={"text_export_restricted": True})
    _import(app_client, admin, pid, TEXTS)
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    csv_text = app_client.get(f"/policies/{pid}/reports/comments.csv", headers=_h(admin)).text
    assert "text_redacted" not in csv_text and "widget makers" not in csv_text
    summary = app_client.get(f"/policies/{pid}/reports/summary.json", headers=_h(admin)).json()
    assert summary["comment_text_included"] is False and "widget makers" not in json.dumps(summary)
    html = app_client.get(f"/policies/{pid}/reports/summary.html", headers=_h(admin)).text
    assert "widget makers" not in html
    assert app_client.get(f"/policies/{pid}/comments/export", headers=_h(admin)).status_code == 403


@pytest.mark.parametrize("value,expected", [("=1+2", "'=1+2"), ("+x", "'+x"), ("-x", "'-x"), ("@x", "'@x"),
                                            ("\tx", "'\tx"), ("plain", "plain"), (None, ""), (3, "3")])
def test_csv_safe(value, expected):
    assert csv_safe(value) == expected


def test_section_breakdown_separates_explicit_and_inferred(app_client, admin, pid):
    app_client.post(f"/policies/{pid}/documents", headers=_h(admin),
                    files={"file": ("p.txt", b"Section 1 Fees\nThe annual registration fee.\n"
                                             b"Section 2 Safety\nSafety inspections of workshops.", "text/plain")})
    app_client.post(f"/policies/{pid}/publish", headers=_h(admin))
    sec = app_client.get(f"/public/consultations/{pid}").json()["document"]["sections"][0]["id"]
    app_client.post(f"/public/consultations/{pid}/feedback",
                    json={"text": "I disagree with this part entirely.", "section_id": sec, "submission_token": "t" * 20})
    _import(app_client, admin, pid, ["Safety inspections are too frequent.", "Completely unrelated musings xyz."])
    b = app_client.get(f"/policies/{pid}/review/sections", headers=_h(admin)).json()
    assert (b["explicitly_linked"], b["inferred_linked"], b["not_linked"]) == (1, 1, 1)
    rows = {r["label"]: r for r in b["sections"]}
    assert rows["Section 1 Fees"]["explicit"]["comments"] == 1 and rows["Section 1 Fees"]["inferred"]["comments"] == 0
    assert rows["Section 2 Safety"]["inferred"]["comments"] == 1
