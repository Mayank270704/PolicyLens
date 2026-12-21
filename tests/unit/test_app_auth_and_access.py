"""Accounts, sessions and server-side access control, with authentication enforced (the application
default). Every protected endpoint must refuse an anonymous request with 401 and a reviewer with 403
where it needs an administrator -- checked on the server, not by hiding buttons."""
from __future__ import annotations

import pytest

from backend.app.models.audit import AuditEvent
from backend.app.models.user import AuthSession, User
from backend.app.services import auth as auth_svc

ADMIN_PW = "Correct-Horse-42"
REVIEWER_PW = "Reviewer-Pass-77"


def _setup_admin(c) -> str:
    r = c.post("/auth/setup", json={"username": "admin1", "password": ADMIN_PW, "setup_token": "test-setup-token-123"})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def tokens(app_client):
    admin = _setup_admin(app_client)
    r = app_client.post("/users", headers=_h(admin),
                        json={"username": "rev1", "password": REVIEWER_PW, "role": "reviewer"})
    assert r.status_code == 201, r.text
    rev = app_client.post("/auth/login", json={"username": "rev1", "password": REVIEWER_PW}).json()["token"]
    return {"admin": admin, "reviewer": rev}


def test_status_reports_setup_needed_then_done(app_client):
    s = app_client.get("/auth/status").json()
    assert s == {"auth_mode": "enforced", "setup_required": True, "setup_via_web": True}
    _setup_admin(app_client)
    assert app_client.get("/auth/status").json()["setup_required"] is False


def test_setup_needs_the_token_and_works_only_once(app_client):
    bad = app_client.post("/auth/setup", json={"username": "x-admin", "password": ADMIN_PW, "setup_token": "wrong"})
    assert bad.status_code == 403
    _setup_admin(app_client)
    again = app_client.post("/auth/setup", json={"username": "admin2", "password": ADMIN_PW,
                                                 "setup_token": "test-setup-token-123"})
    assert again.status_code == 409


def test_setup_refused_without_configured_token(app_client, monkeypatch):
    monkeypatch.delenv("POLICYLENS_SETUP_TOKEN")
    r = app_client.post("/auth/setup", json={"username": "admin1", "password": ADMIN_PW, "setup_token": "anything"})
    assert r.status_code == 403


def test_password_is_hashed_and_policy_enforced(app_client, db_session):
    _setup_admin(app_client)
    user = db_session.query(User).one()
    assert ADMIN_PW not in user.password_hash and user.password_hash.startswith("scrypt$")
    assert auth_svc.verify_password(ADMIN_PW, user.password_hash)
    assert not auth_svc.verify_password("wrong-password", user.password_hash)
    weak = app_client.post("/users", headers=_h(app_client.post("/auth/login", json={"username": "admin1", "password": ADMIN_PW}).json()["token"]),
                           json={"username": "short", "password": "abc", "role": "reviewer"})
    assert weak.status_code == 422


def test_session_token_is_stored_hashed(app_client, db_session):
    token = _setup_admin(app_client)
    stored = [s.token_hash for s in db_session.query(AuthSession).all()]
    assert token not in stored and auth_svc.token_hash(token) in stored


def test_login_failure_is_generic_and_throttled(app_client):
    _setup_admin(app_client)
    r1 = app_client.post("/auth/login", json={"username": "admin1", "password": "nope-nope-nope"})
    r2 = app_client.post("/auth/login", json={"username": "ghost", "password": "nope-nope-nope"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["error"]["message"] == r2.json()["error"]["message"]
    for _ in range(4):
        app_client.post("/auth/login", json={"username": "admin1", "password": "nope-nope-nope"})
    locked = app_client.post("/auth/login", json={"username": "admin1", "password": ADMIN_PW})
    assert locked.status_code == 401 and "Too many" in locked.json()["error"]["message"]


def test_logout_revokes_the_session(app_client):
    token = _setup_admin(app_client)
    assert app_client.get("/auth/me", headers=_h(token)).json()["authenticated"] is True
    assert app_client.post("/auth/logout", headers=_h(token)).status_code == 204
    assert app_client.get("/auth/me", headers=_h(token)).status_code == 401


def test_invalid_token_is_401_not_silently_public(app_client):
    """A stale or forged token is refused (so the UI can ask to sign in again); public endpoints take no
    credentials at all and are unaffected."""
    assert app_client.get("/policies", headers=_h("not-a-real-token")).status_code == 401
    assert app_client.get("/auth/me", headers=_h("not-a-real-token")).status_code == 401
    assert app_client.get("/public/consultations", headers=_h("not-a-real-token")).status_code == 200


def test_deactivated_user_loses_access_and_last_admin_is_protected(app_client, tokens):
    users = app_client.get("/users", headers=_h(tokens["admin"])).json()
    rev = next(u for u in users if u["username"] == "rev1")
    admin = next(u for u in users if u["username"] == "admin1")
    assert app_client.patch(f"/users/{rev['id']}", headers=_h(tokens["admin"]), json={"is_active": False}).status_code == 200
    assert app_client.get("/policies", headers=_h(tokens["reviewer"])).status_code == 401
    r = app_client.patch(f"/users/{admin['id']}", headers=_h(tokens["admin"]), json={"role": "reviewer"})
    assert r.status_code == 409


def test_change_password_signs_out_other_sessions(app_client, tokens):
    r = app_client.post("/auth/change-password", headers=_h(tokens["reviewer"]),
                        json={"current_password": REVIEWER_PW, "new_password": "A-new-password-9"})
    assert r.status_code == 204
    assert app_client.get("/auth/me", headers=_h(tokens["reviewer"])).status_code == 401
    assert app_client.post("/auth/login", json={"username": "rev1", "password": "A-new-password-9"}).status_code == 200


# ---- the permission matrix ---------------------------------------------------------------

ADMIN_ONLY = [
    ("post", "/policies", {"json": {"title": "T"}}),
    ("patch", "/policies/{pid}", {"json": {"title": "T2"}}),
    ("post", "/policies/{pid}/publish", {}),
    ("post", "/policies/{pid}/close", {}),
    ("post", "/policies/{pid}/documents", {"files": {"file": ("p.txt", b"Section 1 Scope\nText here.", "text/plain")}}),
    ("post", "/policies/{pid}/imports/preview", {"files": {"file": ("d.csv", b"text\nhello world", "text/csv")}}),
    ("post", "/policies/{pid}/imports", {"files": {"file": ("d.csv", b"text\nhello world", "text/csv")},
                                         "data": {"text_column": "text"}}),
    ("post", "/policies/{pid}/comments/bulk-import", {"files": {"file": ("d.csv", b"original_text,source_dataset,source_record_id\n", "text/csv")}}),
    ("get", "/policies/{pid}/comments/export", {}),
    ("post", "/policies/{pid}/comments", {"json": {"original_text": "x y z w", "source_dataset": "a", "source_record_id": "1"}}),
    ("get", "/policies/{pid}/comments", {}),
    ("post", "/policies/{pid}/analysis-jobs", {"json": {}}),
    ("get", "/users", {}),
    ("post", "/users", {"json": {"username": "zz-user", "password": "Another-pass-1", "role": "reviewer"}}),
]
REVIEWER = [
    ("get", "/policies", {}),
    ("get", "/policies/{pid}", {}),
    ("get", "/consultations/{pid}", {}),
    ("get", "/policies/{pid}/documents", {}),
    ("get", "/policies/{pid}/sections", {}),
    ("get", "/policies/{pid}/review/overview", {}),
    ("get", "/policies/{pid}/review/clusters", {}),
    ("get", "/policies/{pid}/review/comments", {}),
    ("get", "/policies/{pid}/review/terms", {}),
    ("get", "/policies/{pid}/review/sections", {}),
    ("get", "/policies/{pid}/report", {}),
    ("get", "/policies/{pid}/reports/summary.json", {}),
    ("get", "/policies/{pid}/reports/comments.csv", {}),
    ("get", "/policies/{pid}/analytics", {}),
    ("get", "/analytics/summary", {}),
    ("get", "/policies/{pid}/import-runs", {}),
    ("get", "/policies/{pid}/analysis-jobs", {}),
    ("get", "/policies/{pid}/analysis/status", {}),
    ("get", "/policies/{pid}/concern-groups", {}),
    ("get", "/policies/{pid}/retrieve?query=scope", {}),
    ("get", "/system/info", {}),
]


def _call(c, method, path, pid, kwargs, token=None):
    headers = _h(token) if token else {}
    return getattr(c, method)(path.format(pid=pid), headers=headers, **kwargs)


def _policy(c, admin_token) -> int:
    return c.post("/policies", headers=_h(admin_token), json={"title": "Access test"}).json()["id"]


@pytest.mark.parametrize("method,path,kwargs", ADMIN_ONLY + REVIEWER)
def test_anonymous_is_refused_everywhere_protected(app_client, tokens, method, path, kwargs):
    pid = _policy(app_client, tokens["admin"])
    assert _call(app_client, method, path, pid, kwargs).status_code == 401


@pytest.mark.parametrize("method,path,kwargs", ADMIN_ONLY)
def test_reviewer_is_refused_admin_operations(app_client, tokens, method, path, kwargs):
    pid = _policy(app_client, tokens["admin"])
    assert _call(app_client, method, path, pid, kwargs, tokens["reviewer"]).status_code == 403


@pytest.mark.parametrize("method,path,kwargs", REVIEWER)
def test_reviewer_can_read_analytics(app_client, tokens, method, path, kwargs):
    pid = _policy(app_client, tokens["admin"])
    r = _call(app_client, method, path, pid, kwargs, tokens["reviewer"])
    assert r.status_code == 200, (path, r.text)


def test_failed_login_and_admin_actions_are_audited_without_secrets(app_client, tokens, db_session):
    app_client.post("/auth/login", json={"username": "rev1", "password": "Wrong-password-1"})
    _policy(app_client, tokens["admin"])
    events = db_session.query(AuditEvent).all()
    actions = {e.action for e in events}
    assert {"auth.first_admin_created", "user.created", "auth.login_failed", "consultation.created"} <= actions
    blob = repr([(e.actor, e.details) for e in events])
    assert "Wrong-password-1" not in blob and ADMIN_PW not in blob and REVIEWER_PW not in blob
