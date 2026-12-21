"""Regression tests for the defects confirmed in the functional-hardening pass
(reports/FINAL_FUNCTIONAL_HARDENING_REPORT.md). All data is synthetic."""
from __future__ import annotations

import csv
import io
import threading
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.models.comment import Comment, CommentSourceAlias
from backend.app.services import bulk_import, feedback

PW = "Correct-Horse-42"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def admin(app_client):
    r = app_client.post("/auth/setup", json={"username": "admin1", "password": PW, "setup_token": "test-setup-token-123"})
    return r.json()["token"]


def _token() -> str:
    return uuid.uuid4().hex


def _published(c, admin, title="Draft Rules on Synthetic Things") -> tuple[dict, list[dict]]:
    p = c.post("/policies", headers=_h(admin), json={"title": title}).json()
    c.post(f"/policies/{p['id']}/documents", headers=_h(admin),
           files={"file": ("p.txt", b"Section 1 Scope\nApplies to synthetic widgets.\nSection 2 Fees\nA fee applies.\n"
                                     b"Section 3 Appeals\nAppeals go to the board.", "text/plain")})
    assert c.post(f"/policies/{p['id']}/publish", headers=_h(admin)).status_code == 200
    sections = c.get(f"/public/consultations/{p['id']}").json()["document"]["sections"]
    return p, sections


def _submit(c, pid, text, section_id=None, token=None):
    body = {"text": text, "submission_token": token or _token()}
    if section_id is not None:
        body["section_id"] = section_id
    return c.post(f"/public/consultations/{pid}/feedback", json=body)


# ---- 1. identical feedback against different sections ------------------------------------------

def test_identical_text_against_two_sections_keeps_both_sections(app_client, admin, db_session):
    p, secs = _published(app_client, admin)
    text = "The fee is too high for small community makers."
    assert _submit(app_client, p["id"], text, secs[1]["id"]).status_code == 201
    r = _submit(app_client, p["id"], text, secs[2]["id"])
    # the public receipt does not reveal that someone else sent the same text
    assert r.status_code == 201 and r.json()["duplicate_request"] is False and "merged" not in r.text
    assert _submit(app_client, p["id"], text).status_code == 201  # a third, without a section

    c = db_session.query(Comment).one()
    assert c.multiplicity == 3 and c.policy_section_id == secs[1]["id"]
    aliases = db_session.query(CommentSourceAlias).filter_by(comment_id=c.id).order_by(CommentSourceAlias.id).all()
    assert [a.policy_section_id for a in aliases] == [secs[2]["id"], None]
    assert all(a.collection_channel == "web_portal" and a.submitted_at for a in aliases)

    b = app_client.get(f"/policies/{p['id']}/review/sections", headers=_h(admin)).json()
    by_id = {r["section_id"]: r for r in b["sections"]}
    assert by_id[secs[1]["id"]]["explicit"]["comments"] == 1 and by_id[secs[1]["id"]]["explicit"]["submissions"] == 1
    assert by_id[secs[2]["id"]]["explicit"]["comments"] == 1 and by_id[secs[2]["id"]]["explicit"]["submissions"] == 1
    assert by_id[secs[0]["id"]]["explicit"]["comments"] == 0
    # the comment is counted once in the totals, and is never also "inferred"
    assert b["explicitly_linked"] == 1 and b["inferred_linked"] == 0 and b["not_linked"] == 0
    assert b["multi_section_comments"] == 1
    assert all(r["inferred"]["comments"] == 0 for r in b["sections"])
    detail = app_client.get(f"/review/comments/{c.id}", headers=_h(admin)).json()
    assert [(x["section_id"], x["submissions"]) for x in detail["sections"]] == [(secs[1]["id"], 1), (secs[2]["id"], 1)]


def test_section_given_only_on_a_later_identical_submission_is_kept(app_client, admin, db_session):
    p, secs = _published(app_client, admin)
    text = "Appeals should be heard within thirty days."
    _submit(app_client, p["id"], text)
    _submit(app_client, p["id"], text, secs[2]["id"])
    b = app_client.get(f"/policies/{p['id']}/review/sections", headers=_h(admin)).json()
    row = next(r for r in b["sections"] if r["section_id"] == secs[2]["id"])
    assert row["explicit"]["comments"] == 1 and b["explicitly_linked"] == 1 and b["inferred_linked"] == 0


def test_csv_import_keeps_the_section_of_merged_rows_and_reimport_is_idempotent(app_client, admin, db_session):
    p, secs = _published(app_client, admin)
    text = "Widgets made at home should be exempt."
    rows = [
        {"original_text": text, "source_dataset": "synthetic_csv", "source_record_id": "r1",
         "policy_section_id": str(secs[0]["id"]), "collection_channel": "email", "submitted_at": "2026-01-02"},
        {"original_text": text, "source_dataset": "synthetic_csv", "source_record_id": "r2",
         "policy_section_id": str(secs[1]["id"]), "collection_channel": "letter", "submitted_at": "2026-01-03"},
    ]
    rep = bulk_import.import_comments_csv(db_session, p["id"], rows, "synthetic.csv")
    assert (rep.created_count, rep.incremented_count, rep.error_count) == (1, 1, 0)
    again = bulk_import.import_comments_csv(db_session, p["id"], rows, "synthetic.csv")
    assert (again.created_count, again.incremented_count, again.skipped_already_imported_count) == (0, 0, 2)

    c = db_session.query(Comment).one()
    assert c.multiplicity == 2 and c.policy_section_id == secs[0]["id"]
    alias = db_session.query(CommentSourceAlias).filter_by(comment_id=c.id).one()
    assert (alias.policy_section_id, alias.collection_channel, alias.submitted_at) == (secs[1]["id"], "letter", "2026-01-03")

    export = app_client.get(f"/policies/{p['id']}/reports/comments.csv", headers=_h(admin))
    assert export.status_code == 200, export.text
    row = next(csv.DictReader(io.StringIO(export.text)))
    assert row["submissions"] == "2"
    assert row["explicit_section_ids"] == ";".join(str(s) for s in sorted([secs[0]["id"], secs[1]["id"]]))


def test_admin_comment_endpoint_is_idempotent_and_keeps_sections(client, db_session):
    p = client.post("/policies", json={"title": "Admin entry"}).json()
    body = {"original_text": "A repeated synthetic remark.", "source_dataset": "manual", "source_record_id": "1"}
    first = client.post(f"/policies/{p['id']}/comments", json=body).json()
    retry = client.post(f"/policies/{p['id']}/comments", json=body).json()  # the same record sent again
    assert retry["id"] == first["id"] and retry["multiplicity"] == 1
    second = client.post(f"/policies/{p['id']}/comments", json={**body, "source_record_id": "2"}).json()
    assert second["id"] == first["id"] and second["multiplicity"] == 2
    assert db_session.query(CommentSourceAlias).filter_by(comment_id=first["id"]).count() == 1


# ---- 6. concurrent submissions ----------------------------------------------------------------

def _race(tmp_path, n: int, same_token: bool):
    from backend.app.models.base import Base
    import backend.app.models  # noqa: F401
    from backend.app.models.policy import PolicyDocument

    engine = create_engine(f"sqlite:///{(tmp_path / 'race.db').as_posix()}",
                           connect_args={"check_same_thread": False, "timeout": 30})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        p = PolicyDocument(title="Race", status="published")
        s.add(p)
        s.commit()
        pid = p.id
    barrier, errors, receipts = threading.Barrier(n), [], []
    shared = _token()

    def work():
        with Session() as s:
            policy = s.get(PolicyDocument, pid)
            barrier.wait()
            try:
                receipts.append(feedback.submit(s, policy, text="Identical concurrent feedback about the fee rules.",
                                                token=shared if same_token else _token()))
            except Exception as e:  # noqa: BLE001 -- the test reports every failure
                errors.append(repr(e))

    threads = [threading.Thread(target=work) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    with Session() as s:
        comments = s.query(Comment).all()
        aliases = s.query(CommentSourceAlias).count()
    engine.dispose()
    return comments, aliases, receipts, errors


def test_concurrent_identical_submissions_are_all_counted(tmp_path):
    comments, aliases, receipts, errors = _race(tmp_path, 8, same_token=False)
    assert errors == []
    assert len(comments) == 1 and comments[0].multiplicity == 8 and aliases == 7
    assert len(receipts) == 8 and sum(r.merged_with_identical_text for r in receipts) == 7


def test_concurrent_retries_of_one_submission_count_once(tmp_path):
    comments, aliases, receipts, errors = _race(tmp_path, 8, same_token=True)
    assert errors == []
    assert len(comments) == 1 and comments[0].multiplicity == 1 and aliases == 0
    assert len(receipts) == 8 and sum(r.duplicate_request for r in receipts) == 7
    assert len({r.reference for r in receipts}) == 1


# ---- 2. privacy: keywords, summaries, representative comments, search, reports, exports -------

EMAIL, PHONE = "ravikumartest@mailbox.example", "+91 98765 43210"
LEAKS = ("ravikumartest", "mailbox", "98765", "43210")
PRIVATE_TEXTS = [
    f"Parking fees hurt small shops, write to {EMAIL} for details.",
    f"Parking charges will close my shop; reach me at {EMAIL} or {PHONE}.",
    f"The parking levy is unfair to traders, my number is {PHONE}.",
    f"Removing parking hurts local shops. Email {EMAIL} please.",
    "Bike lanes make cycling to school safer for children.",
    "Safe bike lanes would help children cycle to school.",
    "Protected bike lanes are good for school children.",
]


class _Embedder:
    model_name = "stub-embedder"
    dimension = 3

    def embed(self, texts):
        import numpy as np

        rng = np.random.default_rng(0)
        out = []
        for t in texts:
            v = (np.array([1.0, 0, 0]) if "parking" in t.lower() else np.array([0, 1.0, 0])) + rng.normal(0, 0.01, 3)
            out.append((v / np.linalg.norm(v)).tolist())
        return out


def _private_policy(db, restricted=False):
    from backend.app.models.policy import PolicyDocument
    from backend.app.services import comment_store

    p = PolicyDocument(title="Privacy probe", text_export_restricted=restricted)
    db.add(p)
    db.commit()
    for i, t in enumerate(PRIVATE_TEXTS):  # stored like a CSV import: not scanned until an analysis runs
        comment_store.store_submission(db, p.id, t, dataset="synthetic_csv", record_id=str(i))
    db.commit()
    return p


def _cluster(db, p, stale_summary=True):
    from ml.pipeline import analyze_policy as ap
    from ml.pipeline.grouping import AdaptiveConcernGrouper
    from backend.app.models.summary import Summary

    ap.run_clusters(db, p.id, _Embedder(), AdaptiveConcernGrouper(k=2), ap.StepReport(p.id))
    if stale_summary:  # a summary stored by an older version, quoting unmasked text
        s = db.query(Summary).first()
        s.text = f"- {PRIVATE_TEXTS[1]}"
        db.commit()


def _no_leak(body: str, where: str):
    found = [x for x in LEAKS if x in body]
    assert not found, f"{where} exposes {found}"


def test_unscanned_comments_are_masked_everywhere_a_reviewer_reads(client, db_session):
    p = _private_policy(db_session)
    from backend.app.models.comment import Comment as C
    assert all(c.validation_status != "flagged_for_review" and not c.pii_flagged for c in db_session.query(C))  # unscanned

    page = client.get(f"/policies/{p.id}/review/comments", params={"page_size": 50}).json()
    assert page["total"] == len(PRIVATE_TEXTS)
    _no_leak(str(page), "comment list")
    cid = page["items"][1]["id"]
    detail = client.get(f"/review/comments/{cid}").json()
    _no_leak(str(detail), "comment detail")
    assert "[redacted-email]" in detail["text"] and detail["text_is_redacted"] is True

    terms = client.get(f"/policies/{p.id}/review/terms").json()
    _no_leak(str(terms), "word counts")
    assert not any(t["term"].startswith("redacted") for t in terms["terms"])


def test_search_matches_only_text_the_reviewer_can_read(client, db_session):
    p = _private_policy(db_session)
    for q in ("ravikumartest", EMAIL, "98765", "mailbox.example"):
        r = client.get(f"/policies/{p.id}/review/comments", params={"q": q}).json()
        assert r["total"] == 0, f"search for a masked value ({q}) must not reveal which comments hold it"
    assert client.get(f"/policies/{p.id}/review/comments", params={"q": "parking"}).json()["total"] == 4
    assert client.get(f"/policies/{p.id}/review/terms", params={"q": "ravikumartest"}).json()["comment_count"] == 0


def test_keywords_summaries_and_representatives_are_masked(client, db_session):
    p = _private_policy(db_session)
    _cluster(db_session, p)
    clusters = client.get(f"/policies/{p.id}/review/clusters").json()
    assert clusters["available"] and any(c["summary"] for c in clusters["clusters"])
    _no_leak(str(clusters), "concern groups (keywords, labels, summaries, representative comments)")
    gid = next(c["id"] for c in clusters["clusters"] if c["summary"])
    summaries = client.get(f"/concern-groups/{gid}/summary").json()
    assert summaries and "[redacted-email]" in summaries[0]["text"]
    _no_leak(str(summaries), "group summary endpoint")
    member = client.get(f"/policies/{p.id}/review/comments", params={"group_id": gid}).json()["items"][0]["id"]
    _no_leak(str(client.get(f"/review/comments/{member}").json()), "comment detail summary")


def _pdf_text(body: bytes) -> str:
    from backend.app.documents.extraction import PdfExtractor

    return PdfExtractor().extract(body).text


@pytest.mark.parametrize("restricted", [False, True])
def test_reports_and_exports_never_contain_recognised_pii(client, db_session, restricted):
    p = _private_policy(db_session, restricted=restricted)
    _cluster(db_session, p)
    for kind, fmt in [("summary", "json"), ("summary", "html"), ("summary", "pdf"), ("concerns", "json"),
                      ("concerns", "csv"), ("sentiment-stance", "csv"), ("comments", "csv")]:
        r = client.get(f"/policies/{p.id}/reports/{kind}.{fmt}")
        assert r.status_code == 200, (kind, fmt, r.text[:200])
        body = _pdf_text(r.content) if fmt == "pdf" else r.text
        _no_leak(body, f"{kind}.{fmt}")
        if restricted:
            # no comment text at all, and no words taken from it (keywords, keyword labels)
            for word in ("parking", "shops", "bike", "lanes", "children", "redacted"):
                assert word not in body.lower(), f"{kind}.{fmt} of a restricted consultation contains '{word}'"


def test_restricted_report_names_groups_by_number(client, db_session):
    p = _private_policy(db_session, restricted=True)
    _cluster(db_session, p)
    groups = client.get(f"/policies/{p.id}/reports/concerns.json").json()["concern_groups"]["groups"]
    clusters = [g for g in groups if g["kind"] == "cluster"]
    assert clusters and all(g["keywords"] == [] and g["label"] == f"Group {g['group_id']}" for g in clusters)
    assert all("summary" not in g and "representative_excerpts" not in g for g in groups)


# ---- 3. invalid nulls and malformed updates answer 422, never 500 or a silent 200 --------------

@pytest.mark.parametrize("body", [
    {"text_export_restricted": None}, {"title": None}, {"status": "published"}, {"bogus": 1},
    {"title": "ok", "closed": True},
])
def test_malformed_consultation_updates_are_rejected(app_client, admin, body):
    p = app_client.post("/policies", headers=_h(admin), json={"title": "Validation probe"}).json()
    r = app_client.patch(f"/policies/{p['id']}", headers=_h(admin), json=body)
    assert r.status_code == 422, r.text
    after = app_client.get(f"/policies/{p['id']}", headers=_h(admin)).json()
    assert after["title"] == "Validation probe" and after["status"] == "draft" and after["text_export_restricted"] is False


def test_unknown_fields_on_create_are_rejected(app_client, admin):
    r = app_client.post("/policies", headers=_h(admin), json={"title": "x", "status": "published"})
    assert r.status_code == 422
    assert app_client.post("/policies", headers=_h(admin), json={"title": "x", "text_export_restricted": None}).status_code == 422


def test_optional_text_fields_and_dates_can_still_be_cleared(app_client, admin):
    p = app_client.post("/policies", headers=_h(admin), json={
        "title": "Clearable", "description": "d", "jurisdiction": "j", "source_url": "s",
        "opens_at": "2030-01-01T00:00:00Z", "closes_at": "2030-02-01T00:00:00Z"}).json()
    r = app_client.patch(f"/policies/{p['id']}", headers=_h(admin), json={
        "description": None, "jurisdiction": None, "source_url": None, "opens_at": None, "closes_at": None})
    assert r.status_code == 200, r.text
    assert all(r.json()[k] is None for k in ("description", "jurisdiction", "source_url", "opens_at", "closes_at"))


def test_published_closing_date_cannot_be_moved_into_the_past(app_client, admin, db_session):
    from backend.app.models.policy import PolicyDocument
    from datetime import datetime, timedelta, timezone

    p, _ = _published(app_client, admin)
    r = app_client.patch(f"/policies/{p['id']}", headers=_h(admin), json={"closes_at": "2020-01-01T00:00:00Z"})
    assert r.status_code == 422 and "use Close" in r.json()["error"]["message"]
    # a consultation whose window lapsed on its own can still be edited (the edit form re-sends the date)
    past = datetime.now(timezone.utc) - timedelta(days=1)
    pol = db_session.get(PolicyDocument, p["id"])
    pol.closes_at = past
    db_session.commit()
    r = app_client.patch(f"/policies/{p['id']}", headers=_h(admin), json={"title": "Renamed", "closes_at": past.isoformat()})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("body", [{"role": None}, {"is_active": None}, {"role": "superuser"}, {"username": "x"}])
def test_malformed_user_updates_are_rejected(app_client, admin, body):
    r = app_client.post("/users", headers=_h(admin), json={"username": "rev1", "password": "Reviewer-Pass-1", "role": "reviewer"})
    uid = r.json()["id"]
    assert app_client.patch(f"/users/{uid}", headers=_h(admin), json=body).status_code == 422
    user = next(u for u in app_client.get("/users", headers=_h(admin)).json() if u["id"] == uid)
    assert user["role"] == "reviewer" and user["is_active"] is True and user["username"] == "rev1"


def test_null_display_name_clears_it(app_client, admin):
    uid = app_client.post("/users", headers=_h(admin), json={"username": "rev2", "password": "Reviewer-Pass-1",
                                                             "role": "reviewer", "display_name": "Rev Two"}).json()["id"]
    r = app_client.patch(f"/users/{uid}", headers=_h(admin), json={"display_name": None})
    assert r.status_code == 200 and r.json()["display_name"] is None


@pytest.mark.parametrize("path", ["sections?page=-1", "sections?page_size=0", "import-runs?page=0",
                                  "import-runs?page_size=1000", "concern-groups?page_size=0", "concern-groups?page=0",
                                  "comments?page=0", "comments?page_size=201"])
def test_invalid_pagination_is_rejected(app_client, admin, path):
    p = app_client.post("/policies", headers=_h(admin), json={"title": "Paging"}).json()
    assert app_client.get(f"/policies/{p['id']}/{path}", headers=_h(admin)).status_code == 422


# ---- 4. analysis jobs never stay queued or running --------------------------------------------

from backend.app.models.analysis_job import AnalysisJob  # noqa: E402
from backend.app.services import analysis_jobs as jobs  # noqa: E402
from test_app_imports_jobs_reports import TEXTS, _import, _run, _stub_analyze  # noqa: E402  (same directory)


@pytest.fixture
def stub_models(monkeypatch, tmp_path):
    monkeypatch.setenv("POLICYLENS_SENTIMENT_MODEL", "stub-sentiment")
    monkeypatch.setenv("POLICYLENS_STANCE_MODEL", "tfidf")
    monkeypatch.setenv("POLICYLENS_STANCE_MODEL_DIR", str(tmp_path / "stub-stance"))


@pytest.fixture
def pid(app_client, admin):
    return app_client.post("/policies", headers=_h(admin), json={"title": "Synthetic Job Rules"}).json()["id"]


def _job(c, admin, job_id):
    return c.get(f"/analysis-jobs/{job_id}", headers=_h(admin)).json()


def _queue_one(c, admin, pid, monkeypatch):
    runner = c.app.state.job_runner
    monkeypatch.setattr(runner, "start", lambda: None)
    job_id = c.post(f"/policies/{pid}/analysis-jobs", headers=_h(admin), json={}).json()["id"]
    runner._queue.get_nowait()
    return runner, job_id


def test_error_before_the_job_starts_does_not_leave_it_queued(app_client, admin, pid, monkeypatch, stub_models):
    runner, job_id = _queue_one(app_client, admin, pid, monkeypatch)
    runner._analyze = _stub_analyze()
    real, calls = jobs.freshness, []

    def flaky(db, policy_id):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database file is unreadable")
        return real(db, policy_id)
    monkeypatch.setattr(jobs, "freshness", flaky)
    runner.run_job(job_id)
    job = _job(app_client, admin, job_id)
    assert job["status"] == "failed" and "unreadable" in job["error"] and job["finished_at"]
    assert all(s["status"] == "failed" for s in job["stages"])
    # the consultation is not blocked: a new run can be requested
    assert app_client.post(f"/policies/{pid}/analysis-jobs", headers=_h(admin), json={}).status_code == 202


def test_failure_while_saving_the_outcome_still_finishes_the_job(app_client, admin, pid, monkeypatch, stub_models):
    _import(app_client, admin, pid, TEXTS)
    runner, job_id = _queue_one(app_client, admin, pid, monkeypatch)
    runner._analyze = _stub_analyze()
    real_update = runner._update

    def update(jid, fn, attempts=4):
        if getattr(fn, "__name__", "") == "finish":
            raise RuntimeError("disk full while saving")
        return real_update(jid, fn, attempts)
    monkeypatch.setattr(runner, "_update", update)
    runner.run_job(job_id)
    job = _job(app_client, admin, job_id)
    assert job["status"] == "failed" and "disk full" in job["error"] and job["finished_at"]
    assert job["status"] not in jobs.ACTIVE


def test_measuring_the_result_failing_does_not_fail_a_good_run(app_client, admin, pid, monkeypatch, stub_models):
    _import(app_client, admin, pid, TEXTS)
    runner, job_id = _queue_one(app_client, admin, pid, monkeypatch)
    runner._analyze = _stub_analyze()
    real, calls = jobs.freshness, []

    def second_call_fails(db, policy_id):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("transient")
        return real(db, policy_id)
    monkeypatch.setattr(jobs, "freshness", second_call_fails)
    runner.run_job(job_id)
    job = _job(app_client, admin, job_id)
    assert job["status"] == "completed" and "could not measure" in job["result"]["error"]


def test_worker_thread_survives_a_job_that_dies_and_runs_the_next(tmp_path, monkeypatch):
    import time
    from backend.app.models.base import Base
    import backend.app.models  # noqa: F401
    from backend.app.models.policy import PolicyDocument

    engine = create_engine(f"sqlite:///{(tmp_path / 'jobs.db').as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        a, b = PolicyDocument(title="A"), PolicyDocument(title="B")
        s.add_all([a, b])
        s.commit()
        pa, pb = a.id, b.id
    real = jobs.freshness

    def dies_for_a(db, policy_id):
        if policy_id == pa:
            raise KeyboardInterrupt  # not an Exception: used to kill the worker thread
        return real(db, policy_id)
    monkeypatch.setattr(jobs, "freshness", dies_for_a)

    def analyze(db, policy_id, *, recluster, progress):
        for stage in jobs.STAGES:
            progress(stage, "running")
            progress(stage, "completed", "ok")
    runner = jobs.AnalysisJobRunner(Session, analyze)
    try:
        ja, jb = runner.submit(pa, "t"), runner.submit(pb, "t")
        deadline = time.time() + 30
        while time.time() < deadline:
            with Session() as s:
                states = [s.get(AnalysisJob, j).status for j in (ja, jb)]
            if all(x in jobs.FINISHED for x in states):
                break
            time.sleep(0.1)
        assert states == ["failed", "completed"]
        with Session() as s:
            assert "KeyboardInterrupt" in s.get(AnalysisJob, ja).error
    finally:
        runner.stop()
        engine.dispose()


# ---- 5. freshness: missing, partial, outdated, interrupted --------------------------------------

def _status(c, admin, pid):
    return c.get(f"/policies/{pid}/analysis/status", headers=_h(admin)).json()["freshness"]


def _without_clusters():
    base = _stub_analyze()

    def run(db, policy_id, *, recluster, progress):
        import ml.pipeline.analyze_policy as ap

        orig = ap.run_clusters
        ap.run_clusters = lambda *a, **k: ("skipped", "embedding model unavailable: stub")
        try:
            base(db, policy_id, recluster=recluster, progress=progress)
        finally:
            ap.run_clusters = orig
    return run


def test_missing_concern_groups_make_results_stale(app_client, admin, pid, monkeypatch, stub_models):
    _import(app_client, admin, pid, TEXTS)
    job = _run(app_client, admin, pid, _without_clusters(), monkeypatch)
    assert job["status"] == "partial"
    f = _status(app_client, admin, pid)
    assert f["sentiment_missing"] == 0 and f["stance_missing"] == 0
    assert f["clustering_applicable"] and f["clustering_missing"] and f["stale"] is True
    assert any("concern groups" in r for r in f["stale_reasons"])
    job = _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    assert job["status"] == "completed" and job["result"]["stale"] is False and job["result"]["stale_reasons"] == []


def test_too_few_comments_to_group_is_not_stale(app_client, admin, pid, monkeypatch, stub_models):
    _import(app_client, admin, pid, TEXTS[:4])
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    f = _status(app_client, admin, pid)
    assert f["clustering_applicable"] is False and f["clustering_missing"] is False and f["stale"] is False


def test_results_from_another_model_are_outdated(app_client, admin, pid, monkeypatch, stub_models, db_session):
    from backend.app.models.enums import PredictionSource, StanceLabel
    from backend.app.models.stance import StancePrediction

    _import(app_client, admin, pid, TEXTS)
    _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    assert _status(app_client, admin, pid)["stale"] is False
    monkeypatch.setenv("POLICYLENS_SENTIMENT_MODEL", "another-org/another-sentiment-model")
    f = _status(app_client, admin, pid)
    assert f["stale"] is True and f["sentiment_outdated"] == 12 and f["sentiment_missing"] == 0
    assert any("another-sentiment-model" in r for r in f["stale_reasons"])
    monkeypatch.setenv("POLICYLENS_SENTIMENT_MODEL", "stub-sentiment")
    monkeypatch.setenv("POLICYLENS_STANCE_MODEL", "zeroshot")
    cid = db_session.query(Comment).filter_by(policy_document_id=pid).first().id
    db_session.add(StancePrediction(comment_id=cid, label=StanceLabel.SUPPORT, source=PredictionSource.HUMAN,
                                    annotator_or_model_ref="annotator:A", pass_number=1))
    db_session.commit()
    f = _status(app_client, admin, pid)
    assert f["stance_outdated"] == 11 and f["stance_human_labelled"] == 1 and f["stale"] is True


def test_human_labels_alone_are_not_an_analysis(app_client, admin, pid, db_session, stub_models):
    from backend.app.models.enums import PredictionSource, StanceLabel
    from backend.app.models.stance import StancePrediction

    _import(app_client, admin, pid, TEXTS[:3])
    for c in db_session.query(Comment).filter_by(policy_document_id=pid):
        db_session.add(StancePrediction(comment_id=c.id, label=StanceLabel.OPPOSE, source=PredictionSource.HUMAN,
                                        annotator_or_model_ref="annotator:A", pass_number=1))
    db_session.commit()
    f = _status(app_client, admin, pid)
    assert f["never_analysed"] is True and f["stale"] is True and f["stance_missing"] == 0 and f["sentiment_missing"] == 3


def test_interrupted_run_is_reported_and_the_next_run_finishes_it(app_client, admin, pid, monkeypatch, stub_models):
    _import(app_client, admin, pid, TEXTS)
    base = _stub_analyze()

    def stops_after_sentiment(db, policy_id, *, recluster, progress):
        import ml.pipeline.analyze_policy as ap

        def halt(*a, **k):
            raise KeyboardInterrupt  # the process is being stopped
        orig = ap.run_stance
        ap.run_stance = halt
        try:
            base(db, policy_id, recluster=recluster, progress=progress)
        finally:
            ap.run_stance = orig
    runner, job_id = _queue_one(app_client, admin, pid, monkeypatch)
    runner._analyze = stops_after_sentiment
    runner.run_job(job_id)
    job = _job(app_client, admin, job_id)
    assert job["status"] == "failed" and "KeyboardInterrupt" in job["error"]
    f = _status(app_client, admin, pid)
    assert f["sentiment_missing"] == 0 and f["stance_missing"] == 12 and f["stale"] is True
    assert f["last_job_status"] == "failed"
    job = _run(app_client, admin, pid, _stub_analyze(), monkeypatch)
    assert job["status"] == "completed" and job["result"]["stale"] is False
    sentiment = next(s for s in job["stages"] if s["name"] == "sentiment")
    assert "scored 0" in sentiment["message"]  # completed work was not repeated
