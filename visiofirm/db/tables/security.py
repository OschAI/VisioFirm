"""What people and programs sign in with: sessions, codes, passkeys and tokens."""

from __future__ import annotations

from sqlalchemy import (
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from visiofirm.db.tables.base import Timestamp, _now, metadata

# A signed-in browser. The session cookie carries ``sid``; deleting or revoking
# the row signs that browser out, which a bare signed cookie could not do.
user_session = Table(
    "user_session",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("sid", String(64), nullable=False, unique=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("method", String(16), nullable=False),  # password | passkey | sso
    Column("ip", String(64)),
    Column("user_agent", String(255)),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("last_seen_at", Timestamp, nullable=False, default=_now),
    Column("expires_at", Timestamp, nullable=False),
    Column("revoked_at", Timestamp),
    Index("ix_user_session_user", "user_id"),
)

# Time-based one-time passwords. The secret is encrypted at rest; a row with no
# confirmed_at is an enrolment the user has not finished.
user_totp = Table(
    "user_totp",
    metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("secret", Text, nullable=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("confirmed_at", Timestamp),
    # The last time step accepted, so a code cannot be used twice.
    Column("last_step", Integer, nullable=False, default=0),
    # Unused since sign_in_attempt counts the wrong codes.
    Column("failures", Integer, nullable=False, default=0),
    Column("locked_until", Timestamp),
)

# Wrong passwords and codes: a row per browser, account and address, and per pair of these, named by a
# hash. See visiofirm.accounts.attempts.
sign_in_attempt = Table(
    "sign_in_attempt",
    metadata,
    Column("key", String(64), primary_key=True),
    # Wrong tries, less those forgotten by ``last_at``.
    Column("failures", Float, nullable=False),
    Column("last_at", Timestamp, nullable=False, default=_now, index=True),
)

recovery_code = Table(
    "recovery_code",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("code_hash", String(64), nullable=False),
    Column("used_at", Timestamp),
    Index("ix_recovery_code_user", "user_id"),
)

passkey = Table(
    "passkey",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("credential_id", String(512), nullable=False, unique=True),  # base64url
    Column("public_key", LargeBinary, nullable=False),
    Column("sign_count", Integer, nullable=False, default=0),
    Column("name", String(120), nullable=False, default=""),
    Column("transports", Text, nullable=False, default="[]"),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("last_used_at", Timestamp),
    Index("ix_passkey_user", "user_id"),
)

sso_identity = Table(
    "sso_identity",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("provider", String(64), nullable=False),
    Column("subject", String(255), nullable=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("provider", "subject", name="uq_sso_identity_provider_subject"),
)

# Tokens other than the account's single API key: personal access tokens,
# service-account tokens and OAuth access tokens, each scoped and expiring.
access_token = Table(
    "access_token",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(16), nullable=False),  # pat | service | oauth
    Column("name", String(120), nullable=False, default=""),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("scopes", Text, nullable=False, default="[]"),
    Column("projects", Text),  # JSON list of folders, NULL = every project
    Column("client_id", String(64)),
    Column("expires_at", Timestamp),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("last_used_at", Timestamp),
    Column("revoked_at", Timestamp),
)

service_account = Table(
    "service_account",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    # A backing user row, so every existing authorisation path applies.
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("name", String(120), nullable=False),
    Column("created_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
)

oauth_client = Table(
    "oauth_client",
    metadata,
    Column("client_id", String(64), primary_key=True),
    Column("client_secret_hash", String(64)),
    Column("name", String(255), nullable=False, default=""),
    Column("redirect_uris", Text, nullable=False, default="[]"),
    Column("created_at", Timestamp, nullable=False, default=_now),
)

oauth_code = Table(
    "oauth_code",
    metadata,
    Column("code_hash", String(64), primary_key=True),
    Column("client_id", String(64), nullable=False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("redirect_uri", Text, nullable=False),
    Column("code_challenge", String(128), nullable=False),
    Column("scopes", Text, nullable=False, default="[]"),
    Column("resource", Text),
    Column("expires_at", Timestamp, nullable=False),
)
