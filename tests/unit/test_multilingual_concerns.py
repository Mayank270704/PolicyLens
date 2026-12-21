"""Offline, synthetic regressions for keyword counts and cross-language browsing."""
from __future__ import annotations

import csv
from io import StringIO
from unicodedata import normalize

import pytest

from backend.app.models.comment import Comment
from backend.app.models.concern import ConcernGroup, GroupMembership
from backend.app.models.enums import ModelComponent
from backend.app.models.policy import PolicyDocument
from backend.app.models.versioning import ModelVersion
from backend.app.services import reporting, review
from backend.app.services.validation import hash_normalized_text, normalize_text


def _seed(db, texts):
    p = PolicyDocument(title="Public building")
    db.add(p)
    db.flush()
    comments = []
    for text, lang in texts:
        c = Comment(policy_document_id=p.id, original_text=text, language=lang,
                    normalized_text=normalize_text(text), normalized_text_hash=hash_normalized_text(text))
        comments.append(c)
        db.add(c)
    db.commit()
    return p, comments


@pytest.fixture
def example(db_session):
    return _seed(db_session, [
        ("रैंप रैंप। खर्च कितना है?", "Hindi"),
        ("Ramp ka kharcha kya hai?", "Hinglish"),
        ("RAMP and wheelchair access", "English"),
        ("खर्च के लिए खर्च।", "Hindi"),
        ("Main bhi hoon", "Hinglish"),
        ("For details email ramp@example.org", "English"),
    ])


def _get(client, pid, path, **filters):
    response = client.get(f"/policies/{pid}/review/{path}", params=filters)
    assert response.status_code == 200
    return response.json()


def test_hindi_marks_boundaries_and_negation():
    terms = review.tokenize("बस। ख़र्च ख़र्च। नहीं nahi not no बजट/parking", review._stopwords())
    assert terms == ["बस", normalize("NFC", "ख़र्च"), normalize("NFC", "ख़र्च"),
                     "नहीं", "nahi", "not", "no", "बजट", "parking"]


def test_hinglish_fillers_and_redaction_markers():
    assert review.tokenize("main bhi hoon mein hai [redacted-email] [redacted-id-number] रोज़",
                           review._stopwords()) == [normalize("NFC", "रोज़")]


def test_keyword_frequency_counts_comments(client, example):
    p, _ = example
    result = _get(client, p.id, "terms")
    terms = {row["term"]: row["count"] for row in result["terms"]}
    assert terms["रैंप"] == 1 and terms["खर्च"] == terms["ramp"] == 2
    assert result["comments_without_terms"] == 1 and result["comment_count"] == 6
    assert "example" not in terms and "email]" not in str(terms)
    assert _get(client, p.id, "terms") == result


def test_topic_counts_cross_scripts_and_deduplicate_within_topic(client, example):
    p, comments = example
    result = _get(client, p.id, "terms", top_n=1)
    counts = {row["name"]: row["count"] for row in result["topics"]}
    assert len(result["terms"]) == 1
    assert counts == {"Accessibility": 3, "Budget and funding": 3}
    assert result["comments_with_topics"] == 4
    for name, indexes in [("Accessibility", (0, 1, 2)), ("Budget and funding", (0, 1, 3)),
                          ("unmatched", (4, 5))]:
        page = _get(client, p.id, "comments", topic=name)
        assert [r["id"] for r in page["items"]] == [comments[i].id for i in indexes]


def test_topic_filter_intersects_other_filters_and_paginates(client, example):
    p, comments = example
    match = _get(client, p.id, "comments", language="Hindi", topic="Budget and funding",
                 stance="pending", page=2, page_size=1)
    assert match["total"] == 2 and match["items"][0]["id"] == comments[3].id
    assert _get(client, p.id, "terms", language="Hindi", topic="Accessibility")["comment_count"] == 1
    assert _get(client, p.id, "comments", topic="unknown")["total"] == 0


def test_no_keyword_or_empty_consultation(client, db_session):
    p, _ = _seed(db_session, [("है के लिए", "Hindi")])
    data = _get(client, p.id, "terms")
    assert data["comments_without_terms"] == 1 and data["terms"] == [] and data["topics"] == []
    empty = _get(client, p.id, "terms", language="English")
    assert empty["comment_count"] == empty["comments_with_topics"] == 0


def test_cluster_terms_count_each_comment_once():
    data = {1: ["ramp " * 100, "budget", "budget funds"]}
    assert review.cluster_keywords(data, review._stopwords())[1][0] == "budget"


def test_cluster_csv_carries_unicode_and_respects_restriction(client, db_session, example):
    p, cs = example
    mv = ModelVersion(component=ModelComponent.CLUSTERING, name="stub", version_string="v1", config={})
    db_session.add(mv)
    db_session.flush()
    g = ConcernGroup(policy_document_id=p.id, model_version_id=mv.id, size=len(cs), method="kmeans")
    db_session.add(g)
    db_session.flush()
    db_session.add_all(GroupMembership(group_id=g.id, model_version_id=mv.id, comment_id=c.id) for c in cs)
    db_session.commit()
    group, = _get(client, p.id, "clusters")["clusters"]
    assert "खर्च" in group["keywords"]
    assert "Accessibility (3)" in group["label"] and "Budget and funding (3)" in group["label"]
    row, = csv.DictReader(StringIO(reporting.concerns_csv(db_session, p.id)))
    assert "खर्च" in row["keywords"] and "example.org" not in str(row)
    p.text_export_restricted = True
    db_session.commit()
    restricted, = csv.DictReader(StringIO(reporting.concerns_csv(db_session, p.id)))
    assert not restricted["keywords"] and "खर्च" not in str(restricted)
