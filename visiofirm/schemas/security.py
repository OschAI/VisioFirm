"""Wire contracts for how an account signs in: sessions, password, two-step codes, passkeys and tokens."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, get_args

from pydantic import Field

from visiofirm.schemas.base import Schema

LEAST_PASSWORD = 8  # characters, wherever a new one is set; shorter ones from before go on working


class SessionOut(Schema):
    """A browser signed in to this account."""

    id: int
    method: str = Field(description="password, passkey or sso.")
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool = Field(description="This browser.")


class PasswordConfirm(Schema):
    """Re-entering the password guards changes to how the account signs in."""

    password: str = Field(min_length=1)


class PasswordChange(Schema):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=LEAST_PASSWORD, max_length=1024)


class TwoFactorStatus(Schema):
    enabled: bool
    recovery_codes_left: int


class TwoFactorEnrolment(Schema):
    """Scan ``qr_svg`` (or type ``secret``) into an authenticator app, then confirm with its code."""

    secret: str
    uri: str
    qr_svg: str


class TwoFactorCode(Schema):
    code: str = Field(min_length=6, max_length=16)


class RecoveryCodes(Schema):
    """Shown once; each code signs in once in place of an app code."""

    codes: list[str]


class PasskeyOut(Schema):
    id: int
    name: str
    created_at: datetime
    last_used_at: datetime | None


class PasskeyCreate(Schema):
    credential: str = Field(
        description="The JSON of the browser's PublicKeyCredential (credential.toJSON())."
    )
    name: str = Field(default="Passkey", max_length=120)


class PasskeyRename(Schema):
    name: str = Field(min_length=1, max_length=120)


TokenScope = Literal["read", "write", "review", "admin"]


class TokenIn(Schema):
    """A fine-grained personal access token, as GitHub and Hugging Face issue them."""

    name: str = Field(min_length=1, max_length=120)
    expires_in_days: int | None = Field(
        default=90,
        ge=1,
        le=3650,
        description="Days until it stops working; null for never (not recommended).",
    )
    scopes: list[TokenScope] = Field(
        default_factory=lambda: list(get_args(TokenScope)),
        description="read: see projects. write: change annotations and media. review: accept and reject. "
        "admin: manage projects and members.",
    )
    projects: list[str] | None = Field(default=None, description="Only these projects; null for all of them.")


class TokenOut(Schema):
    id: int
    kind: str
    name: str
    scopes: list[str]
    projects: list[str] | None
    client_id: str | None
    expires_at: datetime | None
    created_at: datetime
    last_used_at: datetime | None
    revoked: bool


class TokenCreated(TokenOut):
    token: str = Field(description="The secret. Shown only in this response.")
