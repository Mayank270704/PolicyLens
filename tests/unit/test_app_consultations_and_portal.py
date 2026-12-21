"""Consultation lifecycle, documents and the citizen portal, with authentication enforced."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.models.comment import Comment, CommentSourceAlias
from backend.app.models.contact import SubmitterContact

PW = "Correct-Horse-42"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def admin(app_client):
    r = app_client.post("/auth/setup", json={"username": "admin1", "password": PW, "setup_token": "test-setup-token-123"})
    return r.json()["token"]


def _text_pdf(lines: list[str]) -> bytes:
    """A real text-based PDF made with matplotlib (already a dependency)."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig = plt.figure(figsize=(8.27, 11.69))
    for i, line in enumerate(lines):
        fig.text(0.08, 0.92 - i * 0.04, line, fontsize=11)
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf")
    plt.close(fig)
    return buf.getvalue()


def _create(c, admin, **kw) -> dict:
    r = c.post("/policies", headers=_h(admin), json={"title": "Draft Rules on Synthetic Things", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _token() -> str:
    return uuid.uuid4().hex


def test_new_consultation_is_a_draft_and_invisible_to_the_public(app_client, admin):
    p = _create(app_client, admin, description="d", jurisdiction="Synthetic Union", source_url="https://example.org")
    assert p["status"] == "draft"
    assert app_client.get("/public/consultations").json() == []
    assert app_client.get(f"/public/consultations/{p['id']}").status_code == 404
    r = app_client.post(f"/public/consultations/{p['id']}/feedback", json={"text": "A considered view here.", "submission_token": _token()})
    assert r.status_code == 404


def test_lifecycle_draft_published_closed_and_no_reopen(app_client, admin):
    p = _create(app_client, admin)
    pub = app_client.post(f"/policies/{p['id']}/publish", headers=_h(admin))
    assert pub.status_code == 200 and pub.json()["consultation"]["status"] == "published"
    assert pub.json()["warnings"]  # no document uploaded yet
    assert app_client.post(f"/policies/{p['id']}/publish", headers=_h(admin)).status_code == 409
    assert app_client.post(f"/policies/{p['id']}/close", headers=_h(admin)).json()["consultation"]["status"] == "closed"
    assert app_client.post(f"/policies/{p['id']}/publish", headers=_h(admin)).status_code == 409
    assert app_client.patch(f"/policies/{p['id']}", headers=_h(admin),
                            json={"closes_at": "2030-01-01T00:00:00Z"}).status_code == 409


def test_dates_are_validated(app_client, admin):
    r = app_client.post("/policies", headers=_h(admin), json={"title": "T", "opens_at": "2030-02-01T00:00:00Z",
                                                              "closes_at": "2030-01-01T00:00:00Z"})
    assert r.status_code == 422
    p = _create(app_client, admin, closes_at="2020-01-01T00:00:00Z")
    assert app_client.post(f"/policies/{p['id']}/publish", headers=_h(admin)).status_code == 409


def test_edit_metadata_and_search(app_client, admin):
    p = _create(app_client, admin)
    _create(app_client, admin)
    r = app_client.patch(f"/policies/{p['id']}", headers=_h(admin), json={"title": "Renamed water code", "jurisdiction": "Delta"})
    assert r.status_code == 200 and r.json()["title"] == "Renamed water code"
    found = app_client.get("/policies?q=water", headers=_h(admin)).json()
    assert [x["id"] for x in found["items"]] == [p["id"]]
    assert app_client.get("/policies?status=published", headers=_h(admin)).json()["items"] == []


def test_text_pdf_upload_extracts_text_and_sections(app_client, admin):
    p = _create(app_client, admin)
    pdf = _text_pdf(["Section 1 Purpose", "These rules govern synthetic widgets.",
                     "Section 2 Registration", "Every widget maker must register annually."])
    r = app_client.post(f"/policies/{p['id']}/documents", headers=_h(admin), files={"file": ("rules.pdf", pdf, "application/pdf")})
    assert r.status_code == 201 and r.json()["status"] == "processed", r.text
    assert r.json()["sections_created"] == 2
    versions = app_client.get(f"/policies/{p['id']}/documents", headers=_h(admin)).json()
    detail = app_client.get(f"/policies/{p['id']}/documents/{versions[0]['id']}", headers=_h(admin)).json()
    assert "register annually" in detail["text"]
    assert [s["section_label"] for s in detail["sections"]] == ["Section 1 Purpose", "Section 2 Registration"]


@pytest.mark.parametrize("name,data,expect", [
    ("scan.pdf", None, "scanned/image-only"),
    ("broken.pdf", b"%PDF-1.4 garbage that is not a pdf", "could not be read"),
    ("fake.pdf", b"hello, not a pdf at all", "not a PDF"),
    ("binary.txt", b"\x00\x01\x02\x03binary", "binary data"),
    ("blank.txt", b"   \n\n  ", "no readable text"),
])
def test_unreadable_documents_fail_with_a_reason(app_client, admin, name, data, expect):
    if data is None:
        from pypdf import PdfWriter
        w = PdfWriter()
        w.add_blank_page(width=200, height=200)
        b = io.BytesIO()
        w.write(b)
        data = b.getvalue()
    p = _create(app_client, admin)
    r = app_client.post(f"/policies/{p['id']}/documents", headers=_h(admin), files={"file": (name, data, "application/octet-stream")})
    assert r.status_code == 201
    assert r.json()["status"] == "failed" and expect in r.json()["error"]


def test_unsupported_and_empty_documents_are_rejected(app_client, admin):
    p = _create(app_client, admin)
    assert app_client.post(f"/policies/{p['id']}/documents", headers=_h(admin),
                           files={"file": ("x.docx", b"abc", "application/octet-stream")}).status_code == 422
    assert app_client.post(f"/policies/{p['id']}/documents", headers=_h(admin),
                           files={"file": ("x.txt", b"", "text/plain")}).status_code == 422


def _published(c, admin, **kw) -> dict:
    p = _create(c, admin, **kw)
    c.post(f"/policies/{p['id']}/documents", headers=_h(admin),
           files={"file": ("p.txt", b"Section 1 Scope\nApplies to synthetic widgets.\nSection 2 Fees\nA fee applies.", "text/plain")})
    assert c.post(f"/policies/{p['id']}/publish", headers=_h(admin)).status_code == 200
    return p


def test_citizen_reads_document_and_submits_with_section(app_client, admin, db_session):
    p = _published(app_client, admin)
    lst = app_client.get("/public/consultations").json()
    assert [x["id"] for x in lst] == [p["id"]] and lst[0]["accepting_feedback"] is True
    detail = app_client.get(f"/public/consultations/{p['id']}").json()
    assert "privacy" in detail["privacy_notice"].lower() or "personal" in detail["privacy_notice"].lower()
    section = detail["document"]["sections"][1]
    r = app_client.post(f"/public/consultations/{p['id']}/feedback",
                        json={"text": "The fee should be lower for small makers.", "section_id": section["id"],
                              "submission_token": _token()})
    assert r.status_code == 201, r.text
    assert r.json()["reference"].startswith("PL-") and r.json()["duplicate_request"] is False
    c = db_session.query(Comment).one()
    assert c.policy_section_id == section["id"] and c.validation_status == "validated"
    assert c.source_metadata.source_dataset == "citizen_portal"


def test_public_endpoints_never_return_comments(app_client, admin):
    p = _published(app_client, admin)
    app_client.post(f"/public/consultations/{p['id']}/feedback", json={"text": "Secret thought of citizen one.", "submission_token": _token()})
    for path in ("/public/consultations", f"/public/consultations/{p['id']}"):
        assert "Secret thought" not in app_client.get(path).text


def test_blank_short_and_symbol_only_feedback_is_rejected(app_client, admin):
    p = _published(app_client, admin)
    for text in ("   ", "too short", "123 456 789 000 !!!"):
        r = app_client.post(f"/public/consultations/{p['id']}/feedback", json={"text": text, "submission_token": _token()})
        assert r.status_code == 422, text


def test_resubmitting_the_same_form_is_not_counted_twice(app_client, admin, db_session):
    p = _published(app_client, admin)
    tok = _token()
    body = {"text": "Please add an exemption for repair shops.", "submission_token": tok}
    first = app_client.post(f"/public/consultations/{p['id']}/feedback", json=body)
    again = app_client.post(f"/public/consultations/{p['id']}/feedback", json=body)
    assert first.status_code == again.status_code == 201
    assert again.json()["duplicate_request"] is True and again.json()["reference"] == first.json()["reference"]
    assert db_session.query(Comment).one().multiplicity == 1


def test_identical_text_from_another_citizen_counts_as_a_second_submission(app_client, admin, db_session):
    p = _published(app_client, admin)
    for _ in range(2):
        app_client.post(f"/public/consultations/{p['id']}/feedback",
                        json={"text": "Please add an exemption for repair shops.", "submission_token": _token()})
    c = db_session.query(Comment).one()
    assert c.multiplicity == 2
    assert db_session.query(CommentSourceAlias).filter_by(comment_id=c.id).count() == 1


def test_contact_details_need_consent_and_are_stored_separately(app_client, admin, db_session):
    p = _published(app_client, admin)
    no_consent = app_client.post(f"/public/consultations/{p['id']}/feedback",
                                 json={"text": "I run a small workshop.", "submission_token": _token(),
                                       "contact_email": "a@example.org"})
    assert no_consent.status_code == 422
    bad_email = app_client.post(f"/public/consultations/{p['id']}/feedback",
                                json={"text": "I run a small workshop.", "submission_token": _token(),
                                      "contact_email": "not-an-email", "consent_to_contact": True})
    assert bad_email.status_code == 422
    ok = app_client.post(f"/public/consultations/{p['id']}/feedback",
                         json={"text": "I run a small workshop.", "submission_token": _token(),
                               "contact_email": "a@example.org", "contact_name": "A. Person", "consent_to_contact": True})
    assert ok.status_code == 201
    contact = db_session.query(SubmitterContact).one()
    assert contact.email == "a@example.org" and contact.consent_to_contact is True
    assert "a@example.org" not in db_session.query(Comment).one().original_text
    review = app_client.get(f"/policies/{p['id']}/reports/comments.csv", headers=_h(admin)).text
    assert "a@example.org" not in review and "A. Person" not in review


def test_pii_in_text_is_redacted_for_reviewers_at_submission(app_client, admin):
    p = _published(app_client, admin)
    app_client.post(f"/public/consultations/{p['id']}/feedback",
                    json={"text": "Call me on +91 98765 43210 about the fee rule.", "submission_token": _token()})
    rows = app_client.get(f"/policies/{p['id']}/review/comments", headers=_h(admin)).json()["items"]
    assert rows[0]["pii_flagged"] is True and "98765" not in rows[0]["snippet"]


def test_closed_and_out_of_window_consultations_reject_feedback(app_client, admin):
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    later = _published(app_client, admin, opens_at=future)
    r = app_client.post(f"/public/consultations/{later['id']}/feedback", json={"text": "An early opinion here.", "submission_token": _token()})
    assert r.status_code == 409 and "opens" in r.json()["error"]["message"]
    p = _published(app_client, admin)
    app_client.post(f"/policies/{p['id']}/close", headers=_h(admin))
    detail = app_client.get(f"/public/consultations/{p['id']}").json()
    assert detail["status"] == "closed" and detail["accepting_feedback"] is False
    r = app_client.post(f"/public/consultations/{p['id']}/feedback", json={"text": "A late opinion here.", "submission_token": _token()})
    assert r.status_code == 409 and "closed" in r.json()["error"]["message"]


def test_section_from_another_consultation_is_rejected(app_client, admin):
    a, b = _published(app_client, admin), _published(app_client, admin)
    sec_b = app_client.get(f"/public/consultations/{b['id']}").json()["document"]["sections"][0]["id"]
    r = app_client.post(f"/public/consultations/{a['id']}/feedback",
                        json={"text": "Feedback pointing elsewhere.", "section_id": sec_b, "submission_token": _token()})
    assert r.status_code == 422


def test_submission_rate_limit(app_client, admin, monkeypatch):
    from backend.app.services import feedback

    monkeypatch.setattr(feedback, "RATE_LIMIT", 3)
    p = _published(app_client, admin)
    codes = [app_client.post(f"/public/consultations/{p['id']}/feedback",
                             json={"text": f"Distinct feedback number {i}.", "submission_token": _token()}).status_code
             for i in range(4)]
    assert codes == [201, 201, 201, 429]
