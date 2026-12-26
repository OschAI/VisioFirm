"""Unexpected errors, grouped, and each time they happened."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

# Unexpected errors from the server, jobs, agents and browsers, grouped by
# fingerprint, which is the id: the same bug keeps its id.
incident = Table(
    "incident",
    metadata,
    Column("id", String(12), primary_key=True),
    Column("source", String(16), nullable=False),
    Column("status", String(16), nullable=False, default="open"),
    Column("title", String(255), nullable=False),
    Column("message", Text, nullable=False, default=""),
    Column("culprit", String(255), nullable=False, default=""),
    Column("release", String(64), nullable=False),
    Column("first_seen", Timestamp, nullable=False, default=_now),
    Column("last_seen", Timestamp, nullable=False, default=_now),
    Column("count", Integer, nullable=False, default=1),
    CheckConstraint("source IN ('server', 'browser', 'job', 'agent')", name="source"),
    CheckConstraint("status IN ('open', 'resolved', 'ignored')", name="status"),
    Index("ix_incident_status_last_seen", "status", "last_seen"),
)

incident_event = Table(
    "incident_event",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("incident_id", String(12), ForeignKey("incident.id", ondelete="CASCADE"), nullable=False),
    Column("ts", Timestamp, nullable=False, default=_now),
    Column("request_id", String(64)),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="SET NULL")),
    Column("route", String(255)),
    Column("method", String(8)),
    Column("status", Integer),
    Column("duration_ms", Integer),
    Column("message", Text, nullable=False, default=""),
    # Redacted before it is stored, like everything else in these two tables.
    Column("traceback", Text, nullable=False, default=""),
    Column("breadcrumbs", Text, nullable=False, default="[]"),
    Column("context", Text, nullable=False, default="{}"),
    Column("user_agent", String(255)),
    Column("release", String(64), nullable=False),
    Column("trace_id", String(32)),
    Index("ix_incident_event_incident_ts", "incident_id", "ts"),
    Index("ix_incident_event_request_id", "request_id"),
    Index("ix_incident_event_ts", "ts"),
)
