"""Sign-in, first-administrator setup and staff account management. See services/auth.py."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models.user import User
from backend.app.schemas.auth import (
    AuthStatusOut,
    LoginIn,
    LoginOut,
    MeOut,
    PasswordChange,
    PasswordReset,
    SetupIn,
    UserCreate,
    UserOut,
    UserUpdate,
)
from backend.app.services import audit
from backend.app.services import auth as svc
from backend.app.services.authz import CurrentUser, auth_mode, bearer_token, get_current_user, require_admin

router = APIRouter(tags=["auth"])


@router.get("/auth/status", response_model=AuthStatusOut)
def auth_status(db: Session = Depends(get_db)):
    import os

    return AuthStatusOut(auth_mode=auth_mode(), setup_required=svc.user_count(db) == 0,
                         setup_via_web=bool(os.environ.get("POLICYLENS_SETUP_TOKEN")))


@router.post("/auth/setup", response_model=LoginOut, status_code=201)
def first_admin_setup(payload: SetupIn, db: Session = Depends(get_db)):
    """Creates the first administrator. Refused once any account exists, and without the one-time setup
    token printed by scripts/run_app.py."""
    if svc.user_count(db) > 0:
        raise HTTPException(status_code=409, detail="Setup is already complete. Sign in instead.")
    if not svc.setup_token_matches(payload.setup_token):
        audit.record(db, "anonymous", "auth.setup_refused")
        db.commit()
        raise HTTPException(status_code=403, detail="The setup code is not correct. Use the code shown in the "
                                                    "window where you started PolicyLens.")
    try:
        svc.create_user(db, payload.username, payload.password, "admin", payload.display_name)
        sign_in = svc.authenticate(db, payload.username, payload.password)
    except svc.AuthError as e:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(e))
    audit.record(db, sign_in.user.username, "auth.first_admin_created")
    db.commit()
    return LoginOut(token=sign_in.token, expires_at=sign_in.expires_at, user=UserOut.model_validate(sign_in.user))


@router.post("/auth/login", response_model=LoginOut)
def login(payload: LoginIn, db: Session = Depends(get_db)):
    try:
        sign_in = svc.authenticate(db, payload.username, payload.password)
    except svc.AuthError as e:
        audit.record(db, "anonymous", "auth.login_failed", username=payload.username.strip().lower()[:64])
        db.commit()
        raise HTTPException(status_code=401, detail=str(e))
    audit.record(db, sign_in.user.username, "auth.login")
    db.commit()
    return LoginOut(token=sign_in.token, expires_at=sign_in.expires_at, user=UserOut.model_validate(sign_in.user))


@router.post("/auth/logout", status_code=204)
def logout(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    token = bearer_token(authorization)
    if token and svc.revoke_token(db, token):
        db.commit()


@router.get("/auth/me", response_model=MeOut)
def me(user: CurrentUser = Depends(get_current_user)):
    return MeOut(authenticated=not user.is_anonymous, auth_mode=auth_mode(), role=user.role.value,
                 username=user.username, display_name=user.display_name)


@router.post("/auth/change-password", status_code=204)
def change_password(payload: PasswordChange, user: CurrentUser = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if user.db_id is None:
        raise HTTPException(status_code=401, detail="Sign in with a staff account to change a password.")
    account = db.get(User, user.db_id)
    if not svc.verify_password(payload.current_password, account.password_hash):
        raise HTTPException(status_code=403, detail="The current password is not correct.")
    try:
        svc.set_password(db, account, payload.new_password)  # also signs out every session of this account
    except svc.AuthError as e:
        raise HTTPException(status_code=422, detail=str(e))
    audit.record(db, user.actor, "auth.password_changed")
    db.commit()


# ---- administrator: accounts -------------------------------------------------------

@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _admin: CurrentUser = Depends(require_admin)):
    return db.execute(select(User).order_by(User.id)).scalars().all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(payload: UserCreate, db: Session = Depends(get_db), admin: CurrentUser = Depends(require_admin)):
    try:
        user = svc.create_user(db, payload.username, payload.password, payload.role, payload.display_name)
    except svc.AuthError as e:
        raise HTTPException(status_code=422, detail=str(e))
    audit.record(db, admin.actor, "user.created", target=user.username, role=user.role)
    db.commit()
    db.refresh(user)
    return user


def _get_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail=f"User {user_id} not found")
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdate, db: Session = Depends(get_db),
                admin: CurrentUser = Depends(require_admin)):
    user = _get_user(db, user_id)
    loses_admin = user.role == "admin" and user.is_active and (
        (payload.role is not None and payload.role != "admin") or payload.is_active is False)
    if loses_admin and svc.active_admin_count(db) <= 1:
        raise HTTPException(status_code=409, detail="This is the last active administrator; "
                                                    "create another administrator first.")
    changed = []
    if payload.role is not None and payload.role != user.role:
        user.role = payload.role
        changed.append("role")
    if payload.is_active is not None and payload.is_active != user.is_active:
        user.is_active = payload.is_active
        changed.append("is_active")
        if not payload.is_active:
            svc.revoke_user_sessions(db, user.id)
    if "display_name" in payload.model_fields_set:
        user.display_name = (payload.display_name or "").strip() or None
        changed.append("display_name")
    audit.record(db, admin.actor, "user.updated", target=user.username, fields=changed)
    db.commit()
    db.refresh(user)
    return user


@router.post("/users/{user_id}/reset-password", status_code=204)
def reset_password(user_id: int, payload: PasswordReset, db: Session = Depends(get_db),
                   admin: CurrentUser = Depends(require_admin)):
    user = _get_user(db, user_id)
    try:
        svc.set_password(db, user, payload.new_password)
    except svc.AuthError as e:
        raise HTTPException(status_code=422, detail=str(e))
    audit.record(db, admin.actor, "user.password_reset", target=user.username)
    db.commit()
