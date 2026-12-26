"""Organisations, who is in them and who is invited."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Index, Integer, String, Table

from visiofirm.db.tables.base import Timestamp, _now, metadata

organisation = Table(
    "organisation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("slug", String(64), nullable=False, unique=True),
    # A personal organisation is created on first sign-in and holds one member,
    # so a single annotator never meets the concept.
    Column("personal", Boolean, nullable=False, default=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
)

membership = Table(
    "membership",
    metadata,
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("added_at", Timestamp, nullable=False, default=_now),
    CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="role"),
    Index("ix_membership_user", "user_id"),
)

# An invitation into an organisation: to one email address, or a link anyone
# holding it may use until it expires or an owner cancels it. Only the
# token's hash is kept, as for access tokens.
invitation = Table(
    "invitation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("email", String(255)),  # NULL for a link
    Column("role", String(16), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("expires_at", Timestamp, nullable=False),
    Column("accepted_at", Timestamp),
    Column("accepted_by", Integer),
    Column("cancelled_at", Timestamp),
    Index("ix_invitation_org", "org_id"),
)
