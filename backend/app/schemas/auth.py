from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

StaffRole = Literal["reviewer", "admin"]


class AuthStatusOut(BaseModel):
    auth_mode: str
    setup_required: bool  # no staff account exists yet
    setup_via_web: bool  # a one-time setup token is configured (scripts/run_app.py prints it)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class SetupIn(LoginIn):
    setup_token: str = Field(min_length=1, max_length=200)
    display_name: Optional[str] = Field(default=None, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: Optional[str]
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: Optional[datetime]


class MeOut(BaseModel):
    authenticated: bool
    auth_mode: str
    role: str
    username: Optional[str]
    display_name: Optional[str]


class LoginOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    role: StaffRole
    display_name: Optional[str] = Field(default=None, max_length=200)


class UserUpdate(BaseModel):
    """Only the fields sent are changed. `role` and `is_active` cannot be null; a null or blank
    `display_name` clears it."""

    model_config = ConfigDict(extra="forbid")

    role: Optional[StaffRole] = None
    is_active: Optional[bool] = None
    display_name: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def no_null_for_required(self) -> "UserUpdate":
        for name in ("role", "is_active"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)
