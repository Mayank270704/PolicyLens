"""Deferred predictions in read-side aggregates. Synthetic data, isolated SQLite."""
import csv
import io
import json
from datetime import datetime, timezone

import pytest

from backend.app.models.comment import Comment
from backend.app.models.concern import ConcernGroup, GroupMembership
from backend.app.models.enums import (
    DocumentProcessingStatus, ExclusionCode, ModelComponent, PredictionSource, StanceLabel,
)
from backend.app.models.policy import PolicyDocument, PolicyDocumentVersion, PolicySection
from backend.app.models.stance import StancePrediction
from backend.app.models.versioning import ModelVersion
from backend.app.services import reporting, section_analysis
from backend.app.services.validation import hash_normalized_text, normalize_text


@pytest.fixture
def mixed_group(db_session):
    db = db_session
    policy = PolicyDocument(title="Garden plan")
    run = ModelVersion(component=ModelComponent.CLUSTERING, name="groups", version_string="v1", config={})
    model = ModelVersion(component=ModelComponent.STANCE_CLASSIFIER, name="stub", version_string="v1", config={})
    db.add_all([policy, run, model])
    db.flush()
    version = PolicyDocumentVersion(
        policy_document_id=policy.id, version_number=1, file_format="txt", original_filename="garden.txt",
        raw_text="Garden opening hours", status=DocumentProcessingStatus.PROCESSED,
        ingested_at=datetime.now(timezone.utc),
    )
    group = ConcernGroup(policy_document_id=policy.id, model_version_id=run.id, size=6, method="kmeans")
    db.add_all([version, group])
    db.flush()
    section = PolicySection(policy_document_id=policy.id, policy_document_version_id=version.id,
                            section_label="Hours", section_text=version.raw_text)
    db.add(section)
    db.flush()
    for i in range(group.size):
        text = f"Garden opening hours example {i}"
        comment = Comment(policy_document_id=policy.id, original_text=text, normalized_text=normalize_text(text),
                          normalized_text_hash=hash_normalized_text(text), language="en",
                          policy_section_id=None if i == 1 else section.id)
        db.add(comment)
        db.flush()
        db.add(GroupMembership(group_id=group.id, comment_id=comment.id, model_version_id=run.id))
        if i in (0, 1, 2, 3):
            db.add(StancePrediction(
                comment_id=comment.id, source=PredictionSource.MODEL, model_version_id=model.id,
                annotator_or_model_ref="model:stub", label=[None, StanceLabel.SUPPORT, None, StanceLabel.UNCLEAR][i],
                review_reason=["AMBIGUOUS", "POSSIBLY_OFF_TOPIC", "AMBIGUOUS", None][i],
            ))
        if i in (2, 4):
            db.add(StancePrediction(
                comment_id=comment.id, source=PredictionSource.HUMAN, annotator_or_model_ref="annotator:A",
                label=StanceLabel.NEUTRAL if i == 2 else None, exclusion_code=ExclusionCode.SPAM if i == 4 else None,
            ))
    db.commit()
    return policy.id


# Cluster mixes retain raw exclusion codes and only include resolved records.
MIX = {"Needs review": 2, "Neutral": 1, "Unclear": 1, "SPAM": 1}


def test_cluster_endpoint_with_deferred_members(client, mixed_group):
    response = client.get(f"/policies/{mixed_group}/review/clusters")
    assert response.status_code == 200
    assert response.json()["clusters"][0]["stance_mix"] == MIX


def test_section_mix_respects_review_before_candidate_label(db_session, mixed_group):
    row, = section_analysis.section_breakdown(db_session, mixed_group)["sections"]
    assert row["explicit"]["stance"] == {
        "Needs review": 1, "Neutral": 1, "Unclear": 1, "Excluded: SPAM": 1, "Pending": 1,
    }
    assert row["inferred"]["stance"] == {"Needs review": 1}


def test_concern_csv_handles_mixed_review_and_label_keys(db_session, mixed_group):
    data = reporting.concerns_csv(db_session, mixed_group)
    row, = csv.DictReader(io.StringIO(data))
    assert json.loads(row["stance_mix"]) == MIX


# ---- list, filter and detail agree on one display per comment -----------------------------------

# Fixture comments by creation order: 0 review without a label, 1 review keeping a tentative Support,
# 2 model review superseded by a human Neutral, 3 legacy Unclear (model), 4 human SPAM exclusion, 5 pending.
LIST_STANCE = ["Needs review", "Needs review", "Neutral", "Unclear", "Excluded: SPAM", None]
BADGE = ["Needs review", "Needs review", "Neutral", "Unclear (provisional)", "SPAM", "Pending (not analysed)"]
FILTERS = {"needs_review": {0, 1}, "Support": set(), "Neutral": {2}, "Unclear": {3}, "excluded": {4}, "pending": {5}}


def _ids(db, policy_id):
    from sqlalchemy import select
    return list(db.execute(select(Comment.id).where(Comment.policy_document_id == policy_id)
                           .order_by(Comment.id)).scalars())


def _listed(client, policy_id, **params):
    response = client.get(f"/policies/{policy_id}/review/comments", params={"page_size": 200, **params})
    assert response.status_code == 200
    return {item["id"]: item for item in response.json()["items"]}


def test_comment_list_uses_resolved_bucket(client, db_session, mixed_group):
    ids = _ids(db_session, mixed_group)
    rows = _listed(client, mixed_group)
    assert [rows[i]["stance"] for i in ids] == LIST_STANCE
    assert rows[ids[2]]["stance_source"] == "human" and rows[ids[2]]["stance_provisional"] is False
    assert rows[ids[1]]["stance_provisional"] is True  # the tentative label is not shown, the flag is


@pytest.mark.parametrize("stance, expected", sorted(FILTERS.items()))
def test_filter_matches_list_display(client, db_session, mixed_group, stance, expected):
    ids = _ids(db_session, mixed_group)
    assert set(_listed(client, mixed_group, stance=stance)) == {ids[i] for i in expected}


def test_detail_badge_matches_list_and_filter(client, db_session, mixed_group):
    from frontend.dashboard.charts import resolved_stance_badge, stance_badge
    ids = _ids(db_session, mixed_group)
    listed = _listed(client, mixed_group)
    for i, cid in enumerate(ids):
        response = client.get(f"/review/comments/{cid}")
        assert response.status_code == 200
        rs = response.json()["resolved_stance"]
        assert resolved_stance_badge(rs, pending="Pending (not analysed)") == BADGE[i]
        row = listed[cid]
        if rs and rs["needs_review"]:  # list and detail both say Needs review, never the candidate label
            assert stance_badge(row["stance"], row["stance_provisional"]) == "Needs review"
            assert cid in _listed(client, mixed_group, stance="needs_review")
    unlabelled = client.get(f"/review/comments/{ids[0]}").json()["resolved_stance"]
    assert unlabelled["label"] is None and unlabelled["review_reason"] == "AMBIGUOUS"
    tentative = client.get(f"/review/comments/{ids[1]}").json()["resolved_stance"]
    assert tentative["label"] == "Support" and tentative["needs_review"] is True  # kept, but not displayed as Support
    human = client.get(f"/review/comments/{ids[2]}").json()["resolved_stance"]
    assert human["source"] == "human" and human["needs_review"] is False and human["review_reason"] is None


def test_badge_helpers_preserve_existing_display():
    from frontend.dashboard.charts import resolved_stance_badge, stance_badge
    assert stance_badge("Needs review", True) == "Needs review"
    assert stance_badge("Support", True) == "Support (provisional)"
    assert stance_badge("Unclear", False) == "Unclear"
    assert stance_badge(None, None) == "—"
    assert resolved_stance_badge(None) == "Pending"
    assert resolved_stance_badge({"needs_review": True, "label": "Support", "provisional": True}) == "Needs review"
    assert resolved_stance_badge({"needs_review": False, "label": None, "exclusion_code": "SPAM",
                                  "provisional": False}) == "SPAM"
    assert resolved_stance_badge({"needs_review": False, "label": "Oppose", "provisional": True}) == "Oppose (provisional)"
