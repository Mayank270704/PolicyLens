"""Role-based access control, enforced on the server for every protected endpoint.

Roles, lowest to highest:
  public    anyone, no account: published consultations, their documents, submitting feedback
  reviewer  signed-in staff: analytics, comments (PII-redacted text), reports and permitted exports
  admin     signed-in staff: everything a reviewer can do, plus managing consultations, documents,
            imports, analysis runs and accounts
`researcher` is kept as an alias of reviewer's level for code written before accounts existed.

Authentication modes (POLICYLENS_AUTH_MODE):
  enforced  (the default) a request is anonymous (public) unless it carries a valid bearer token from
            POST /auth/login; protected endpoints answer 401 to anonymous requests and 403 to a
            signed-in user whose role is too low.
  dev       explicit opt-in for the synthetic demo launcher (scripts/run_demo.py) and tests: a request
            without a token is treated as an administrator, as before accounts existed. Never use dev
            mode with real submissions; scripts/run_app.py always runs in enforced mode.
A request that sends a token which is invalid or expired is refused with 401 in both modes, so a stale
session is reported rather than silently downgraded.
"""
from __future__ import annotations

import enum
import os
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from backend.app.database import get_db


class Role(str, enum.Enum):
    PUBLIC = "public"
    REVIEWER = "reviewer"
    RESEARCHER = "researcher"  # legacy name for the reviewer level
    ADMIN = "admin"


_ROLE_RANK = {Role.PUBLIC: 0, Role.REVIEWER: 1, Role.RESEARCHER: 1, Role.ADMIN: 2}
ANONYMOUS_ID = "anonymous"
DEV_ADMIN_ID = "dev-default-admin"


@dataclass
class CurrentUser:
    user_id: str
    role: Role
    username: Optional[str] = None
    display_name: Optional[str] = None
    db_id: Optional[int] = None

    @property
    def is_anonymous(self) -> bool:
        return self.user_id == ANONYMOUS_ID

    @property
    def actor(self) -> str:
        """How this user is named in audit records."""
        return self.username or self.user_id


def auth_mode() -> str:
    mode = os.environ.get("POLICYLENS_AUTH_MODE", "enforced").strip().lower()
    return "dev" if mode == "dev" else "enforced"


def default_user() -> CurrentUser:
    """Who a request without a token is: an administrator in dev mode, the public otherwise."""
    if auth_mode() == "dev":
        return CurrentUser(user_id=DEV_ADMIN_ID, role=Role.ADMIN, username=DEV_ADMIN_ID)
    return CurrentUser(user_id=ANONYMOUS_ID, role=Role.PUBLIC)


def bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> CurrentUser:
    token = bearer_token(authorization)
    if token is None:
        return default_user()
    from backend.app.services.auth import resolve_token

    found = resolve_token(db, token)
    if found is None:
        raise HTTPException(status_code=401, detail="Your session has expired or is invalid. Please sign in again.",
                            headers={"WWW-Authenticate": "Bearer"})
    user, _ = found
    return CurrentUser(user_id=f"user:{user.id}", role=Role(user.role), username=user.username,
                       display_name=user.display_name, db_id=user.id)


def require_role(minimum_role: Role):
    def _dependency(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if _ROLE_RANK[current_user.role] < _ROLE_RANK[minimum_role]:
            if current_user.is_anonymous:
                raise HTTPException(status_code=401, detail="Sign in with a staff account to use this feature.",
                                    headers={"WWW-Authenticate": "Bearer"})
            raise HTTPException(
                status_code=403,
                detail=f"Requires role '{minimum_role.value}' or higher; current role is '{current_user.role.value}'.",
            )
        return current_user

    return _dependency


require_reviewer = require_role(Role.REVIEWER)
require_admin = require_role(Role.ADMIN)
