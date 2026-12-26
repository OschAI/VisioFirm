"""Who did what."""

from __future__ import annotations

from sqlalchemy import Column, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

audit_event = Table(
    "audit_event",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", Timestamp, nullable=False, default=_now),
    Column("org_id", Integer),
    Column("project_id", Integer),
    Column("user_id", Integer),
    Column("actor", String(16), nullable=False, default="human"),  # human | agent | service
    Column("session_id", String(36)),
    Column("action", String(64), nullable=False),
    Column("target", String(500)),
    Column("details", Text, nullable=False, default="{}"),
    Column("ip", String(64)),
    # How the request came in: web | api | mcp | agent | cli | system.
    Column("channel", String(16)),
    Index("ix_audit_event_ts", "ts"),
    Index("ix_audit_event_org", "org_id", "ts"),
)
