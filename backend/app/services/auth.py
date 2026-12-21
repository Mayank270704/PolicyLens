"""Staff accounts and sessions.

- Passwords: salted scrypt (hashlib, standard library; N=2**14, r=8, p=1), compared in constant time.
  The password is never stored, logged or returned.
- Sessions: a random 256-bit bearer token is returned once at sign-in; only its SHA-256 is stored
  (models/user.py AuthSession). Sessions expire SESSION_HOURS after sign-in and can be revoked (sign-out,
  password change, account deactivation).
- Sign-in throttling: after MAX_FAILURES failed attempts for one username within FAILURE_WINDOW, further
  attempts for that username are refused until the window passes. Kept in memory: it resets when the API
  restarts, which is acceptable for a localhost application and stated in the docs.
- First administrator: POST /auth/setup works only while there are no accounts at all, and only with the
  one-time setup token that scripts/run_app.py prints to its console (POLICYLENS_SETUP_TOKEN), so another
  local user who reaches the port first cannot claim the account. scripts/manage_users.py is the offline
  alternative.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.user import AuthSession, User

SESSION_HOURS = 12
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60
MIN_PASSWORD_LENGTH = 10
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
STAFF_ROLES = ("reviewer", "admin")
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


class AuthError(ValueError):
    """A sign-in or account operation that must be refused; the message is safe to show the user."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, maxmem=64 * 1024 * 1024, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt_b64), n=int(n), r=int(r),
                                p=int(p), dklen=len(expected), maxmem=64 * 1024 * 1024)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


# Hash of a random password, checked when the username does not exist so a wrong username takes as long
# as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def check_password_policy(password: str, username: str = "") -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > 256:
        raise AuthError("Password must be at most 256 characters long.")
    if len(set(password)) < 4:
        raise AuthError("Password is too repetitive.")
    if username and username.lower() in password.lower():
        raise AuthError("Password must not contain the username.")


def normalize_username(username: str) -> str:
    u = (username or "").strip().lower()
    if not USERNAME_RE.match(u):
        raise AuthError("Username must be 3-64 characters: lowercase letters, digits, '.', '_' or '-'.")
    return u


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


# ---- throttling ----------------------------------------------------------------

class _Throttle:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - FAILURE_WINDOW_SECONDS
        recent = [t for t in self._failures.get(key, []) if t > cutoff]
        self._failures[key] = recent
        return recent

    def locked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= MAX_FAILURES

    def fail(self, key: str) -> None:
        with self._lock:
            self._recent(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


throttle = _Throttle()


# ---- accounts ------------------------------------------------------------------

def user_count(db: Session) -> int:
    return db.execute(select(func.count(User.id))).scalar_one()


def active_admin_count(db: Session) -> int:
    return db.execute(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))).scalar_one()


def create_user(db: Session, username: str, password: str, role: str, display_name: str | None = None) -> User:
    username = normalize_username(username)
    if role not in STAFF_ROLES:
        raise AuthError(f"Role must be one of {', '.join(STAFF_ROLES)}.")
    check_password_policy(password, username)
    if db.execute(select(User.id).where(User.username == username)).first() is not None:
        raise AuthError(f"An account named '{username}' already exists.")
    user = User(username=username, display_name=(display_name or "").strip()[:200] or None, role=role,
                password_hash=hash_password(password), is_active=True, password_changed_at=_now())
    db.add(user)
    db.flush()
    return user


def set_password(db: Session, user: User, new_password: str) -> None:
    check_password_policy(new_password, user.username)
    user.password_hash = hash_password(new_password)
    user.password_changed_at = _now()
    revoke_user_sessions(db, user.id)


def revoke_user_sessions(db: Session, user_id: int) -> None:
    now = _now()
    for s in db.execute(select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))).scalars():
        s.revoked_at = now


# ---- sessions ------------------------------------------------------------------

@dataclass
class SignIn:
    token: str
    user: User
    expires_at: datetime


def authenticate(db: Session, username: str, password: str) -> SignIn:
    """Returns a new session, or raises AuthError with a message that does not reveal whether the
    username exists."""
    key = (username or "").strip().lower()[:64]
    if throttle.locked(key):
        raise AuthError("Too many failed sign-in attempts for this account. Wait 15 minutes and try again.")
    user = db.execute(select(User).where(User.username == key)).scalar_one_or_none()
    ok = verify_password(password or "", user.password_hash if user else _DUMMY_HASH)
    if not (ok and user is not None and user.is_active):
        throttle.fail(key)
        raise AuthError("Incorrect username or password, or the account is disabled.")
    throttle.reset(key)
    token = secrets.token_urlsafe(32)
    expires = _now() + timedelta(hours=SESSION_HOURS)
    db.add(AuthSession(user_id=user.id, token_hash=token_hash(token), expires_at=expires, last_seen_at=_now()))
    user.last_login_at = _now()
    db.flush()
    return SignIn(token=token, user=user, expires_at=expires)


def resolve_token(db: Session, token: str) -> tuple[User, AuthSession] | None:
    """The active user behind a bearer token, or None if the token is unknown, expired, revoked or its
    account is disabled."""
    if not token or len(token) > 200:
        return None
    s = db.execute(select(AuthSession).where(AuthSession.token_hash == token_hash(token))).scalar_one_or_none()
    if s is None or s.revoked_at is not None or _aware(s.expires_at) <= _now():
        return None
    user = db.get(User, s.user_id)
    if user is None or not user.is_active:
        return None
    return user, s


def revoke_token(db: Session, token: str) -> bool:
    s = db.execute(select(AuthSession).where(AuthSession.token_hash == token_hash(token))).scalar_one_or_none()
    if s is None or s.revoked_at is not None:
        return False
    s.revoked_at = _now()
    return True


def setup_token_matches(given: str | None) -> bool:
    expected = os.environ.get("POLICYLENS_SETUP_TOKEN", "")
    return bool(expected) and bool(given) and hmac.compare_digest(given.strip(), expected)
