"""Incidents: unexpected errors, grouped, with their latest events.

Revision ID: 0012_incidents
Revises: 0011_image_comments

``incident`` is one bug in one place (its id is the start of its
fingerprint), with a status an administrator sets. ``incident_event`` keeps
the latest occurrences of each, redacted: request id, route, timing,
traceback, breadcrumbs. They replace the ``VisioFirm_session_*.json`` files.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_incidents"
down_revision = "0011_image_comments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "incident",
        sa.Column("id", sa.String(length=12), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("culprit", sa.String(length=255), nullable=False),
        sa.Column("release", sa.String(length=64), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("source IN ('server', 'browser', 'job', 'agent')", name=op.f("ck_incident_source")),
        sa.CheckConstraint("status IN ('open', 'resolved', 'ignored')", name=op.f("ck_incident_status")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incident")),
    )
    op.create_index("ix_incident_status_last_seen", "incident", ["status", "last_seen"])
    op.create_table(
        "incident_event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("incident_id", sa.String(length=12), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("route", sa.String(length=255), nullable=True),
        sa.Column("method", sa.String(length=8), nullable=True),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("traceback", sa.Text(), nullable=False),
        sa.Column("breadcrumbs", sa.Text(), nullable=False),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("release", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(
            ["incident_id"], ["incident.id"], name=op.f("fk_incident_event_incident_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_incident_event_user_id"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name=op.f("fk_incident_event_project_id"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incident_event")),
    )
    op.create_index("ix_incident_event_incident_ts", "incident_event", ["incident_id", "ts"])
    op.create_index("ix_incident_event_request_id", "incident_event", ["request_id"])
    op.create_index("ix_incident_event_ts", "incident_event", ["ts"])


def downgrade() -> None:
    op.drop_index("ix_incident_event_ts", table_name="incident_event")
    op.drop_index("ix_incident_event_request_id", table_name="incident_event")
    op.drop_index("ix_incident_event_incident_ts", table_name="incident_event")
    op.drop_table("incident_event")
    op.drop_index("ix_incident_status_last_seen", table_name="incident")
    op.drop_table("incident")
