"""Reviewer dashboard: review service/API, analysis pipeline (with stub
models -- no download, no real weights), and the dashboard's pure helpers.
Synthetic fixtures and the isolated in-memory database only."""
from __future__ import annotations

import numpy as np
import pytest

from backend.app.ml_interfaces.stance_classifier import StanceClassifier, StancePredictionResult
from backend.app.models.comment import Comment, CommentSourceMetadata
from backend.app.models.concern import ConcernGroup, GroupMembership
from backend.app.models.enums import ModelComponent, PredictionSource, SentimentLabel, StanceLabel
from backend.app.models.policy import PolicyDocument
from backend.app.models.sentiment import SentimentPrediction
from backend.app.models.stance import StancePrediction
from backend.app.models.summary import Summary
from backend.app.models.versioning import ModelVersion
from backend.app.services import review as svc
from backend.app.services.validation import hash_normalized_text, normalize_text
from ml.pipeline import analyze_policy as ap
from ml.pipeline.grouping import AdaptiveConcernGrouper
from ml.pipeline.sentiment import (
    DEFAULT_SENTIMENT_MODEL,
    SentimentModelUnavailable,
    SentimentResult,
    normalize_label,
    preprocess,
)

TEXTS = [
    "Protected bike lanes would make cycling to school safe.",
    "Removing parking will hurt local shops on the high street.",
    "Parking loss would be devastating for my café business.",
    "Bike lanes are great and safe for children cycling.",
    "Contact me at someone@example.com about parking.",
    "What is the timeline for the works?",
]


# ---- fixtures -------------------------------------------------------------------

def _policy(db, title="P") -> PolicyDocument:
    p = PolicyDocument(title=title)
    db.add(p)
    db.commit()
    return p


def _comments(db, policy_id, texts=TEXTS) -> list[Comment]:
    out = []
    for i, t in enumerate(texts):
        c = Comment(policy_document_id=policy_id, original_text=t, normalized_text=normalize_text(t),
                    normalized_text_hash=hash_normalized_text(t), language="en")
        db.add(c)
        db.flush()
        db.add(CommentSourceMetadata(comment_id=c.id, source_dataset="synthetic", source_record_id=f"r{i}"))
        out.append(c)
    db.commit()
    return out


def _mv(db, component, name="m", version="v1") -> ModelVersion:
    mv = ModelVersion(component=component, name=name, version_string=version, config={})
    db.add(mv)
    db.flush()
    return mv


class StubSentiment:
    """Three classes like the default Cardiff model: questions are Neutral."""
    model_name = "stub-sentiment"
    revision = "rev1"
    config = {"labels": {0: "Negative", 1: "Neutral", 2: "Positive"}}

    def __init__(self):
        self.calls = 0

    def predict(self, texts):
        self.calls += 1
        return [SentimentResult("Neutral" if t.endswith("?") else "Negative" if "parking" in t.lower() else "Positive", 0.9)
                for t in texts]


class StubStance(StanceClassifier):
    def predict(self, comment_text, policy_context="", policy_section=""):
        return self.predict_batch([(comment_text, "", "")])[0]

    def predict_batch(self, items):
        return [StancePredictionResult("Oppose" if "parking" in t.lower() else "Support", None, 0.0, "stub")
                for t, _, _ in items]


class StubEmbedder:
    """Two well-separated directions: parking comments vs everything else."""
    model_name = "stub-embedder"
    dimension = 3

    def embed(self, texts):
        rng = np.random.default_rng(0)
        out = []
        for t in texts:
            base = np.array([1.0, 0, 0]) if "parking" in t.lower() else np.array([0, 1.0, 0])
            v = base + rng.normal(0, 0.01, 3)
            out.append((v / np.linalg.norm(v)).tolist())
        return out


@pytest.fixture
def analysed(db_session):
    """A policy run through the pipeline with stub models."""
    db = db_session
    p = _policy(db)
    cs = _comments(db, p.id)
    report = ap.StepReport(p.id)
    ap.run_validate(db, p.id, report)
    ap.run_sentiment(db, p.id, StubSentiment(), report)
    ap.run_stance(db, p.id, StubStance(), report, model_name="stub-stance", version_string="v1", config={},
                  source_data_hash=None, note="PROVISIONAL test")
    ap.run_clusters(db, p.id, StubEmbedder(), AdaptiveConcernGrouper(k=2), report)
    return db, p, cs


# ---- pipeline ---------------------------------------------------------------------

def test_pipeline_stores_provisional_model_stance(analysed):
    db, p, cs = analysed
    preds = db.query(StancePrediction).all()
    assert len(preds) == len(cs)
    assert all(pr.source == PredictionSource.MODEL and pr.model_version_id and pr.notes == "PROVISIONAL test" for pr in preds)
    assert all(pr.confidence is None for pr in preds)  # uncalibrated: no confidence stored


def test_pipeline_steps_are_idempotent(analysed):
    db, p, cs = analysed
    stub = StubSentiment()
    ap.run_sentiment(db, p.id, stub, ap.StepReport(p.id))
    ap.run_stance(db, p.id, StubStance(), ap.StepReport(p.id), model_name="stub-stance", version_string="v1",
                  config={}, source_data_hash=None, note="x")
    ap.run_clusters(db, p.id, StubEmbedder(), AdaptiveConcernGrouper(k=2), ap.StepReport(p.id))
    assert stub.calls == 0
    assert db.query(SentimentPrediction).count() == len(cs)
    assert db.query(StancePrediction).count() == len(cs)
    assert db.query(ModelVersion).filter_by(component=ModelComponent.CLUSTERING).count() == 1


def test_pipeline_flags_pii_and_redacts(analysed):
    db, p, cs = analysed
    pii = db.get(Comment, cs[4].id)
    assert pii.pii_flagged and "[redacted-email]" in pii.redacted_text_for_display
    assert pii.original_text == TEXTS[4]  # original never modified


def test_clusters_have_extractive_summaries_with_evidence(analysed):
    db, p, cs = analysed
    groups = db.query(ConcernGroup).filter_by(is_noise=False).all()
    assert len(groups) == 2
    by_size = sorted(g.size for g in groups)
    assert by_size == [3, 3]  # the three parking comments vs the rest
    for g in groups:
        s = db.query(Summary).filter_by(group_id=g.id).one()
        assert s.evidence_references, "every summary must cite its comments"
        member_ids = {m.comment_id for m in g.memberships}
        assert {e.comment_id for e in s.evidence_references} <= member_ids
    # the PII comment is quoted redacted, never raw
    assert all("someone@example.com" not in s.text for s in db.query(Summary).all())


def test_recluster_adds_a_new_run_and_review_shows_only_latest(analysed):
    db, p, cs = analysed
    ap.run_clusters(db, p.id, StubEmbedder(), AdaptiveConcernGrouper(k=3), ap.StepReport(p.id), recluster=True)
    assert db.query(ModelVersion).filter_by(component=ModelComponent.CLUSTERING).count() == 2
    body = svc.compute_clusters(db, p.id)
    assert sum(c["size"] for c in body["clusters"]) == len(cs)
    assert len(svc.group_memberships(db, p.id)) == len(cs)


def test_grouper_rejects_too_few_comments_and_uses_sqrt_rule(monkeypatch):
    g = AdaptiveConcernGrouper()
    with pytest.raises(ValueError):
        g.fit_predict([1, 2], [[1.0, 0.0], [0.0, 1.0]])
    rng = np.random.default_rng(1)
    X = rng.normal(size=(50, 8))
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    monkeypatch.setattr(g, "_hdbscan", lambda X: np.full(len(X), -1))  # HDBSCAN calls everything noise
    out = g.fit_predict(list(range(50)), X.tolist())
    assert g.method_name == "kmeans" and g.params["k"] == 5 and g.params["k_rule"] == "sqrt(n/2)"
    assert len({a.group_label for a in out}) == 5


def test_grouper_keeps_hdbscan_on_clear_structure():
    rng = np.random.default_rng(2)
    centers = np.eye(3) * 5
    X = np.vstack([c + rng.normal(0, 0.05, 3) for c in centers for _ in range(10)])
    out = AdaptiveConcernGrouper().fit_predict(list(range(30)), X.tolist())
    assert len({a.group_label for a in out} - {-1}) == 3


def test_sentiment_label_normalization():
    # cardiffnlp/twitter-roberta-base-sentiment-latest config.id2label: negative / neutral / positive
    assert [normalize_label(x) for x in ("negative", "neutral", "positive")] == ["Negative", "Neutral", "Positive"]
    assert normalize_label("POSITIVE") == "Positive"  # SST-2 style
    with pytest.raises(SentimentModelUnavailable):
        normalize_label("LABEL_0")


def test_default_sentiment_model_is_three_class_cardiff():
    assert DEFAULT_SENTIMENT_MODEL == "cardiffnlp/twitter-roberta-base-sentiment-latest"


def test_sentiment_preprocessing_follows_model_card():
    assert preprocess("@mygov see https://x.in/a and www.y.org") == "@user see http and http"
    assert preprocess("mail a@b.org") == "mail a@b.org"  # an email address is not a mention
    assert preprocess("   ") == "."


def test_zero_count_sentiment_classes_are_reported(client, db_session):
    class AllPositive(StubSentiment):
        def predict(self, texts):
            return [SentimentResult("Positive", 0.8) for _ in texts]

    p = _policy(db_session)
    _comments(db_session, p.id, TEXTS[:3])
    ap.run_sentiment(db_session, p.id, AllPositive(), ap.StepReport(p.id))
    sent = client.get(f"/policies/{p.id}/review/overview").json()["sentiment"]
    assert sent["labels"] == ["Positive", "Neutral", "Negative"]
    assert sent["distribution"] == {"Positive": 3, "Neutral": 0, "Negative": 0}


def test_newer_sentiment_model_supersedes_older(client, db_session):
    class Binary(StubSentiment):
        model_name, config = "old-binary", {"labels": {0: "Negative", 1: "Positive"}}

        def predict(self, texts):
            return [SentimentResult("Negative", 0.7) for _ in texts]

    p = _policy(db_session)
    cs = _comments(db_session, p.id, TEXTS[5:6])
    ap.run_sentiment(db_session, p.id, Binary(), ap.StepReport(p.id))
    ap.run_sentiment(db_session, p.id, StubSentiment(), ap.StepReport(p.id))
    sent = client.get(f"/policies/{p.id}/review/overview").json()["sentiment"]
    assert sent["model_names"] == ["stub-sentiment"] and sent["distribution"]["Neutral"] == 1
    assert len(client.get(f"/review/comments/{cs[0].id}").json()["sentiment_history"]) == 2


# ---- review service / API ---------------------------------------------------------

def test_overview_marks_model_stance_provisional(client, analysed):
    db, p, cs = analysed
    body = client.get(f"/policies/{p.id}/review/overview").json()
    st = body["stance"]
    assert st["provisional"] is True and st["human_labels_ready"] is False
    assert st["provisional_count"] == len(cs) and st["human_labelled_count"] == 0
    assert st["distribution"] == {"Oppose": 3, "Support": 3}
    assert "PROVISIONAL" in st["note"]
    assert body["sentiment"]["labels"] == ["Positive", "Neutral", "Negative"]
    assert body["sentiment"]["distribution"] == {"Positive": 2, "Neutral": 1, "Negative": 3}
    assert body["clusters"] == {"available": True, "count": 2, "noise_comment_count": 0, "off_topic_comment_count": 0,
                                "clustering_model_version_id": body["clusters"]["clustering_model_version_id"]}


def test_human_label_overrides_model_and_is_not_provisional(client, analysed):
    db, p, cs = analysed
    db.add(StancePrediction(comment_id=cs[1].id, label=StanceLabel.NEUTRAL, source=PredictionSource.HUMAN,
                            annotator_or_model_ref="annotator_1"))
    db.commit()
    st = client.get(f"/policies/{p.id}/review/overview").json()["stance"]
    assert st["human_labelled_count"] == 1 and st["provisional_count"] == len(cs) - 1
    assert st["human_distribution"] == {"Neutral": 1}
    detail = client.get(f"/review/comments/{cs[1].id}").json()
    assert detail["resolved_stance"]["label"] == "Neutral" and detail["resolved_stance"]["provisional"] is False
    assert detail["provisional_stance_note"] is None
    assert [h["provisional"] for h in detail["stance_history"]] == [True, False]


def test_human_labels_ready_when_no_model_predictions(client, db_session):
    p = _policy(db_session)
    cs = _comments(db_session, p.id, TEXTS[:2])
    for c in cs:
        db_session.add(StancePrediction(comment_id=c.id, label=StanceLabel.SUPPORT, source=PredictionSource.HUMAN,
                                        annotator_or_model_ref="a1"))
    db_session.commit()
    st = client.get(f"/policies/{p.id}/review/overview").json()["stance"]
    assert st["human_labels_ready"] is True and st["provisional"] is False and st["note"] is None


def test_overview_before_any_analysis(client, db_session):
    p = _policy(db_session)
    _comments(db_session, p.id)
    body = client.get(f"/policies/{p.id}/review/overview").json()
    assert body["stance"]["available"] is False and body["stance"]["pending_count"] == len(TEXTS)
    assert body["sentiment"]["available"] is False
    assert client.get(f"/policies/{p.id}/review/clusters").json() == {
        "available": False, "clustering_model": None, "clusters": []}


def test_search_filters(client, analysed):
    db, p, cs = analysed
    url = f"/policies/{p.id}/review/comments"
    assert client.get(url, params={"q": "PARKING"}).json()["total"] == 3
    assert client.get(url, params={"q": "parking shops"}).json()["total"] == 1  # every word must match
    assert client.get(url, params={"stance": "Oppose"}).json()["total"] == 3
    assert client.get(url, params={"stance": "pending"}).json()["total"] == 0
    assert client.get(url, params={"sentiment": "Positive"}).json()["total"] == 2
    neutral = client.get(url, params={"sentiment": "Neutral"}).json()
    assert neutral["total"] == 1 and neutral["items"][0]["id"] == cs[5].id
    assert client.get(url, params={"provisional": "false"}).json()["total"] == 0
    gid = svc.group_memberships(db, p.id)[cs[1].id]
    rows = client.get(url, params={"group_id": gid}).json()["items"]
    assert {r["id"] for r in rows} == {cs[1].id, cs[2].id, cs[4].id}
    assert client.get(url, params={"stance": "Bogus"}).status_code == 422


def test_search_pagination_and_row_shape(client, analysed):
    db, p, cs = analysed
    body = client.get(f"/policies/{p.id}/review/comments", params={"page": 2, "page_size": 4}).json()
    assert body["total"] == 6 and body["total_pages"] == 2 and len(body["items"]) == 2
    row = body["items"][0]
    assert row["stance_provisional"] is True and row["stance_source"] == "model"
    assert row["source_dataset"] == "synthetic"


def test_search_shows_redacted_text(client, analysed):
    db, p, cs = analysed
    row = client.get(f"/policies/{p.id}/review/comments", params={"q": "contact"}).json()["items"][0]
    assert "[redacted-email]" in row["snippet"] and "someone@example.com" not in row["snippet"]
    detail = client.get(f"/review/comments/{row['id']}").json()
    assert detail["text_is_redacted"] is True and "someone@example.com" not in detail["text"]


def test_terms_count_each_comment_once_and_drop_stopwords(client, db_session):
    p = _policy(db_session)
    _comments(db_session, p.id, ["parking parking parking is the policy issue", "Parking again", "unrelated words"])
    terms = {t["term"]: t["count"] for t in client.get(f"/policies/{p.id}/review/terms").json()["terms"]}
    assert terms["parking"] == 2
    assert "the" not in terms and "policy" not in terms and "is" not in terms


def test_terms_respect_filters(client, analysed):
    db, p, cs = analysed
    body = client.get(f"/policies/{p.id}/review/terms", params={"stance": "Support"}).json()
    assert body["comment_count"] == 3
    assert "parking" not in {t["term"] for t in body["terms"]}


def test_clusters_endpoint(client, analysed):
    db, p, cs = analysed
    body = client.get(f"/policies/{p.id}/review/clusters").json()
    assert body["available"] and body["clustering_model"]["config"]["embedding_model"] == "stub-embedder"
    parking = next(c for c in body["clusters"] if "parking" in c["keywords"])
    assert parking["stance_mix"] == {"Oppose": 3} and parking["stance_mix_provisional"] is True
    assert parking["summary"]["method"] == "extractive"
    assert parking["representative_comments"][0]["rank"] == 1


def test_detail_includes_sentiment_and_group(client, analysed):
    db, p, cs = analysed
    d = client.get(f"/review/comments/{cs[0].id}").json()
    assert d["sentiment_history"][0]["model_name"] == "stub-sentiment"
    assert d["group"]["summary_text"]
    assert "PROVISIONAL" in d["provisional_stance_note"]


def test_review_404s(client):
    assert client.get("/policies/999/review/overview").status_code == 404
    assert client.get("/policies/999/review/comments").status_code == 404
    assert client.get("/review/comments/999").status_code == 404


def test_sentiment_requires_model_version(db_session):
    from sqlalchemy.exc import IntegrityError

    p = _policy(db_session)
    c = _comments(db_session, p.id, ["x y z"])[0]
    db_session.add(SentimentPrediction(comment_id=c.id, label=SentimentLabel.POSITIVE, score=0.5, model_version_id=None))
    with pytest.raises(IntegrityError):
        db_session.commit()


# ---- dashboard helpers ------------------------------------------------------------

def test_term_cloud_escapes_and_scales():
    from frontend.dashboard.term_cloud import term_cloud_html

    html = term_cloud_html([{"term": "<b>x</b>", "count": 1}, {"term": "parking", "count": 9}])
    assert "<b>x</b>" not in html and "&lt;b&gt;" in html
    assert "parking: 9 comments" in html and "1 comment\"" in html
    assert "No terms" in term_cloud_html([])


def test_api_client_drops_empty_filters_and_raises_on_error():
    from frontend.dashboard.api_client import ApiError, PolicyLensClient

    class Resp:
        def __init__(self, code, body):
            self.status_code, self._body, self.text = code, body, str(body)

        def json(self):
            return self._body

    class Session:
        def __init__(self, resp):
            self.resp, self.calls = resp, []

        def get(self, url, params=None, timeout=None):
            self.calls.append((url, params))
            return self.resp

    s = Session(Resp(200, {"items": [], "total": 0}))
    PolicyLensClient("http://api/", session=s).comments(3, q="", stance=None, sentiment="Positive")
    assert s.calls == [("http://api/policies/3/review/comments", {"page": 1, "page_size": 25, "sentiment": "Positive"})]
    with pytest.raises(ApiError, match="Policy 3 not found"):
        PolicyLensClient("http://api", session=Session(Resp(404, {"error": {"message": "Policy 3 not found"}}))).overview(3)


# ---- MyGov source loader (synthetic fixture files only) ---------------------------

def _mygov_fixture(root):
    import csv as _csv

    proc = root / "processed"
    proc.mkdir(parents=True)
    rows = [
        ("1001", "I support the open licence for all datasets.", "Latin"),
        ("1002", "Write to me at someone@example.com or call 9876543210.", "Latin"),
        ("1003", "Clause 4 needs clarity. Regards, Synthetic Person", "Latin"),
        ("1004", "मुझे यह लाइसेंस पसंद है", "Devanagari"),
        ("1005", "   ", "Latin"),
    ]
    with (proc / "mygov_comments_clean.csv").open("w", newline="", encoding="utf-8") as f:
        w = _csv.writer(f)
        w.writerow(["comment_id", "comment_text", "script_detected", "consultation_archive_url", "username"])
        for cid, text, script in rows:
            w.writerow([cid, text, script, "https://archive.example/godl", "should_never_be_read"])
    with (proc / "mygov_pii_review_flags.csv").open("w", newline="", encoding="utf-8") as f:
        w = _csv.writer(f)
        w.writerow(["comment_id", "email", "signoff_or_on_behalf_of", "at_mention", "any_flag"])
        w.writerows([["1001", "False", "False", "False", "False"], ["1002", "True", "False", "False", "True"],
                     ["1003", "False", "True", "False", "True"], ["1004", "False", "False", "False", "False"],
                     ["1005", "False", "False", "False", "False"]])


def test_mygov_loader_redacts_excludes_and_attributes(tmp_path):
    from ml.pipeline.sources import MYGOV_SOURCE_DATASET, load_mygov_source

    _mygov_fixture(tmp_path)
    src = load_mygov_source(tmp_path)
    ids = [r["source_record_id"] for r in src.rows]
    assert ids == ["1001", "1002", "1004"]  # sign-off item and blank text left out
    assert src.stats["excluded_signoff_or_mention"] == 1 and src.stats["skipped_blank"] == 1
    contact = next(r for r in src.rows if r["source_record_id"] == "1002")["original_text"]
    assert "someone@example.com" not in contact and "9876543210" not in contact and "[EMAIL]" in contact
    assert src.stats["redacted"] == 1
    assert all(set(r) == {"original_text", "source_dataset", "source_record_id", "language"} for r in src.rows)
    assert not any("should_never_be_read" in v for r in src.rows for v in r.values())  # usernames never loaded
    assert {r["source_dataset"] for r in src.rows} == {MYGOV_SOURCE_DATASET}
    assert src.rows[2]["language"] == "script:devanagari"
    assert "MyGov" in src.description and "do not endorse" in src.description and "LOCAL USE ONLY" in src.description
    assert src.source_url == "https://archive.example/godl"


def test_mygov_loader_missing_root_is_explicit(tmp_path):
    from ml.pipeline.sources import SourceNotFound, load_mygov_source

    with pytest.raises(SourceNotFound, match="--mygov-root"):
        load_mygov_source(tmp_path / "nowhere")


def test_mygov_rows_import_through_bulk_importer(db_session, tmp_path):
    from backend.app.services.bulk_import import import_comments_csv
    from ml.pipeline.sources import load_mygov_source

    _mygov_fixture(tmp_path)
    src = load_mygov_source(tmp_path)
    p = _policy(db_session, src.title)
    report = import_comments_csv(db_session, p.id, src.rows, src.source_label)
    assert report.created_count == 3 and report.error_count == 0


# ---- off-topic group --------------------------------------------------------------

POLICY_TEXT = [
    "Parking on the high street will be removed to make room for the scheme.\n"
    "Protected bike lanes will be built so that children can cycle to school."
]
OFFTOPIC_TEXTS = [
    "Removing parking will hurt local shops on the high street.",
    "Parking loss would be devastating for my café business.",
    "Where will delivery vans parking go during the day?",
    "Protected bike lanes would make cycling to school safe.",
    "Bike lanes are great and safe for children cycling.",
    "Please paint the bike lanes green so drivers see them.",
    "The cricket team should get a new stadium.",
    "Cricket tickets are far too expensive this season.",
    "क्रिकेट का नया स्टेडियम बनना चाहिए",  # Devanagari: exempt, policy text is Latin script
]


class TopicEmbedder:
    """One axis per topic: parking, bike/cycle, cricket, anything else."""
    model_name = "topic-embedder"
    dimension = 4

    def embed(self, texts):
        out = []
        for t in texts:
            low = t.lower()
            v = np.array([("parking" in low) * 1.0, ("bike" in low or "cycl" in low) * 1.0,
                          ("cricket" in low or "क्रिकेट" in t) * 1.0, 0.0])
            if not v.any():
                v[3] = 1.0
            out.append((v / np.linalg.norm(v)).tolist())
        return out


def _offtopic_run(db, threshold=0.5):
    p = _policy(db, "Offtopic policy")
    cs = _comments(db, p.id, OFFTOPIC_TEXTS)
    report = ap.StepReport(p.id)
    ap.run_clusters(db, p.id, TopicEmbedder(), AdaptiveConcernGrouper(k=2), report,
                    policy_text=POLICY_TEXT, offtopic_threshold=threshold)
    return p, cs, report


def test_offtopic_comments_are_grouped_separately(db_session):
    db = db_session
    p, cs, report = _offtopic_run(db)
    groups = db.query(ConcernGroup).filter_by(policy_document_id=p.id).all()
    off = [g for g in groups if g.is_off_topic]
    assert len(off) == 1 and off[0].size == 2 and off[0].method == "policy_relevance" and not off[0].is_noise
    members = {m.comment_id for m in db.query(GroupMembership).filter_by(group_id=off[0].id)}
    assert members == {cs[6].id, cs[7].id}
    # the Devanagari comment is never flagged on similarity: it is clustered with the rest
    clustered = {m.comment_id for g in groups if not g.is_off_topic for m in db.query(GroupMembership).filter_by(group_id=g.id)}
    assert cs[8].id in clustered and not (members & clustered)
    assert not db.query(Summary).filter_by(group_id=off[0].id).count()
    cfg = db.get(ModelVersion, off[0].model_version_id).config["offtopic"]
    assert cfg["threshold"] == 0.5 and cfg["n_offtopic"] == 2 and cfg["n_exempt_other_script"] == 1
    assert cfg["policy_chunks"] == 2 and cfg["calibrated"] is False
    assert any("2 off-topic" in line for line in report.messages)


def test_offtopic_disabled_without_policy_text_or_threshold(db_session):
    db = db_session
    p, _, _ = _offtopic_run(db, threshold=0)
    assert not db.query(ConcernGroup).filter_by(policy_document_id=p.id, is_off_topic=True).count()
    p2 = _policy(db, "No text")
    _comments(db, p2.id, OFFTOPIC_TEXTS)
    report = ap.StepReport(p2.id)
    ap.run_clusters(db, p2.id, TopicEmbedder(), AdaptiveConcernGrouper(k=2), report, policy_text=[], offtopic_threshold=0.5)
    assert not db.query(ConcernGroup).filter_by(policy_document_id=p2.id, is_off_topic=True).count()
    assert any("no policy text" in line for line in report.messages)


def test_review_api_reports_offtopic_separately(client, db_session):
    p, cs, _ = _offtopic_run(db_session)
    ov = client.get(f"/policies/{p.id}/review/overview").json()["clusters"]
    assert ov["off_topic_comment_count"] == 2 and ov["count"] == 2
    clusters = client.get(f"/policies/{p.id}/review/clusters").json()["clusters"]
    i = next(i for i, c in enumerate(clusters) if c["is_off_topic"])
    off = clusters[i]
    assert off["label"].startswith("Off-topic") and "cricket" in off["keywords"]
    # order: topical clusters, then off-topic, then noise
    assert all(not c["is_off_topic"] and not c["is_noise"] for c in clusters[:i])
    assert all(c["is_noise"] for c in clusters[i + 1:])
    d = client.get(f"/review/comments/{cs[6].id}").json()
    assert d["group"]["is_off_topic"] is True
    rows = client.get(f"/policies/{p.id}/review/comments", params={"group_id": off["id"]}).json()
    assert rows["total"] == 2


def test_offtopic_threshold_resolution(monkeypatch):
    monkeypatch.delenv("POLICYLENS_OFFTOPIC_THRESHOLD", raising=False)
    multi = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    assert ap.offtopic_threshold_for(multi) == 0.20
    assert ap.offtopic_threshold_for("sentence-transformers/all-MiniLM-L6-v2") is None
    assert ap.offtopic_threshold_for(multi, 0.3) == 0.3 and ap.offtopic_threshold_for(multi, 0) is None
    monkeypatch.setenv("POLICYLENS_OFFTOPIC_THRESHOLD", "0.4")
    assert ap.offtopic_threshold_for("anything") == 0.4
    monkeypatch.setenv("POLICYLENS_OFFTOPIC_THRESHOLD", "0")
    assert ap.offtopic_threshold_for(multi) is None


def test_dominant_script_and_policy_chunks():
    assert ap.dominant_script("Open data licence") == "latin"
    assert ap.dominant_script("खुला डेटा लाइसेंस") == "devanagari"
    assert ap.dominant_script("data डेटा") == "mixed"
    assert ap.dominant_script("123 !!") == "none"
    assert ap.policy_chunks(["short\n" + "x" * 50 + "\n   " + "y  y " * 12]) == ["x" * 50, " ".join(["y y"] * 12)]


def test_uploaded_policy_text_feeds_offtopic(db_session):
    from backend.app.documents.ingestion import ingest_policy_document

    db = db_session
    p = _policy(db, "With document")
    ingest_policy_document(db, p.id, "policy.txt", "\n".join(POLICY_TEXT).encode("utf-8"))
    texts = ap.policy_texts(db, p.id)
    assert texts and len(ap.policy_chunks(texts)) == 2
    assert ap.policy_texts(db, _policy(db, "None").id) == []


# ---- zero-shot stance (no model download: decision rule and target only) ----------

def test_zero_shot_decide_softmax_and_unclear():
    from ml.pipeline.stance import zero_shot_decide

    label, probs = zero_shot_decide([3.0, 0.0, 0.0], ["Support", "Oppose", "Neutral"])
    assert label == "Support" and abs(sum(probs.values()) - 1) < 1e-9 and probs["Support"] > 0.8
    label, probs = zero_shot_decide([1.0, 1.0, 0.9], ["Support", "Oppose", "Neutral"])
    assert label == "Unclear" and max(probs.values()) < 0.5
    assert zero_shot_decide([1.0, 1.0, 0.9], ["Support", "Oppose", "Neutral"], threshold=0.3)[0] in {"Support", "Oppose"}


def test_stance_target_and_loader_choice(monkeypatch):
    from ml.pipeline import stance

    assert stance.stance_target_from_title("Northvale Draft Active Travel Plan (synthetic demo)") == \
        "the Northvale Draft Active Travel Plan"
    assert stance.stance_target_from_title("The Act") == "The Act"
    assert set(stance.ZEROSHOT_HYPOTHESES) == {"Support", "Oppose", "Neutral"}
    assert all("{target}" in h for h in stance.ZEROSHOT_HYPOTHESES.values())
    assert stance.DEFAULT_STANCE_MODEL == "tfidf"  # zero-shot is the default only for the MyGov demo
    with pytest.raises(ValueError):
        stance.load_stance_classifier("bert")
    monkeypatch.setenv("POLICYLENS_ZEROSHOT_MODEL", "no/such-model-in-cache")
    with pytest.raises(stance.StanceModelUnavailable):
        stance.load_stance_classifier("zeroshot", target="the plan")


def test_run_stance_passes_target_to_classifier(db_session):
    seen = []

    class Recording(StubStance):
        def predict_batch(self, items):
            seen.extend(ctx for _, ctx, _ in items)
            return super().predict_batch(items)

    db = db_session
    p = _policy(db)
    _comments(db, p.id)
    ap.run_stance(db, p.id, Recording(), ap.StepReport(p.id), model_name="rec", version_string="v1", config={},
                  source_data_hash=None, note="PROVISIONAL", target="the plan")
    assert seen and set(seen) == {"the plan"}


# ---- pilot evaluation table ---------------------------------------------------------

def test_pilot_table_and_majority_rule():
    from ml.pipeline.evaluate_stance_pilot import beats_majority, pilot_table

    a = ["Support", "Support", "Support", "Neutral", "Unclear", "Oppose"]
    b = ["Support", "Support", "Neutral", "Neutral", "Unclear", "Support"]
    always_support = ["Support"] * 6
    t = pilot_table(a, b, always_support)
    assert t["agreed"]["n"] == 4 and t["agreed"]["majority_label"] == "Support"
    assert t["agreed"]["model_acc"] == t["agreed"]["majority_acc"] == 0.5
    assert not beats_majority(t)  # a tie does not beat the baseline
    perfect = pilot_table(a, b, a)
    assert perfect["model_vs_A"]["acc"] == 1.0 and perfect["agreed"]["kappa"] == 1.0 and beats_majority(perfect)
    assert abs(t["A_vs_B"]["acc"] - 4 / 6) < 1e-9
    assert sum(map(sum, t["agreed"]["confusion"])) == 4


def test_mygov_consultation_text_extraction(tmp_path):
    from ml.pipeline.sources import extract_mygov_consultation_text, find_mygov_consultation_text

    html = ("<html><body><div class='node-details'><div class='field-name-body'>"
            "<p>The draft licence lets anyone use government data.</p><p>Comments are invited.</p></div></div>"
            "<div class='detail_comment'><div class='field-name-body'><p>a comment</p></div></div></body></html>")
    assert extract_mygov_consultation_text(html.encode("utf-8")) == \
        "The draft licence lets anyone use government data.\nComments are invited."
    assert extract_mygov_consultation_text(b"<html><div class='detail_comment'><p>x</p></div></html>") is None
    folder = tmp_path / "mygov_consultations"
    folder.mkdir()
    (folder / "Public consultation on Government Open Data Use License - India _ MyGov.in.html").write_bytes(html.encode())
    assert find_mygov_consultation_text(tmp_path).startswith("The draft licence")
    assert find_mygov_consultation_text(tmp_path / "missing") is None


def test_mygov_demo_defaults_to_zeroshot_and_multilingual():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("run_demo", Path(__file__).resolve().parents[2] / "scripts" / "run_demo.py")
    run_demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_demo)
    assert run_demo.MYGOV_STANCE_MODEL == "zeroshot"
    assert run_demo.MYGOV_EMBEDDING_MODEL == "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
