"""Webhooks and their deliveries."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

webhook = Table(
    "webhook",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    # A project-scoped subscription (None for an organisation-wide one).
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=True),
    Column("name", String(120), nullable=False, default="", server_default=""),
    Column("url", String(1000), nullable=False),
    # Whether the URL may lead to the server's own network, as it did when it was saved.
    # None: saved before 2.0, and to be looked up (visiofirm.db.saved_addresses).
    Column("inside", Boolean),
    Column("events", Text, nullable=False, default='["*"]'),
    # The signing secret, sealed with secretbox; 512 holds a Fernet token.
    Column("secret", String(512), nullable=False),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("last_status", String(120)),
    Column("last_delivery_at", Timestamp),
    Index("ix_webhook_org", "org_id"),
    Index("ix_webhook_project", "project_id"),
)

webhook_delivery = Table(
    "webhook_delivery",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("webhook_id", Integer, ForeignKey("webhook.id", ondelete="CASCADE"), nullable=False),
    Column("event", String(120), nullable=False),
    Column("event_id", String(64), nullable=False),
    Column("payload", Text, nullable=False),
    Column("status", String(16), nullable=False, default="pending"),
    Column("attempts", Integer, nullable=False, default=0),
    Column("response_status", Integer),
    Column("response_excerpt", Text),
    Column("error", Text),
    Column("duration_ms", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("completed_at", Timestamp),
    Column("next_attempt_at", Timestamp),
    CheckConstraint("status IN ('pending', 'success', 'failed')", name="status"),
    Index("ix_webhook_delivery_webhook_created", "webhook_id", "created_at"),
    Index("ix_webhook_delivery_status", "status"),
)
