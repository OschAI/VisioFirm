"""Webhooks: project-scoped subscriptions, sealed secrets and a delivery log.

Revision ID: 0021_webhooks
Revises: 0020_analytics

``webhook`` (created by 0004 for plugins) gains the open-source columns:
``project_id`` for a project-scoped subscription, a display ``name``, the time
of the last delivery attempt, and a wider ``secret`` column for its
secretbox-sealed value. ``webhook_delivery`` records every delivery attempt:
the signed payload, status, response status and excerpt, error, latency and
retry state.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0021_webhooks"
down_revision = "0020_analytics"
branch_labels = None
depends_on = None


def _webhook(*, new: bool) -> sa.Table:
    """The ``webhook`` table before or after this migration, for SQLite's rebuild."""
    columns = [
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organisation.id", ondelete="CASCADE", name="fk_webhook_org_id"),
            nullable=False,
        ),
    ]
    if new:
        columns.extend(
            [
                sa.Column(
                    "project_id",
                    sa.Integer,
                    sa.ForeignKey("project.id", ondelete="CASCADE", name="fk_webhook_project_id"),
                    nullable=True,
                ),
                sa.Column("name", sa.String(120), nullable=False, server_default=""),
            ]
        )
    columns.extend(
        [
            sa.Column("url", sa.String(1000), nullable=False),
            sa.Column("events", sa.Text, nullable=False),
            sa.Column("secret", sa.String(512 if new else 128), nullable=False),
            sa.Column("enabled", sa.Boolean, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_status", sa.String(120)),
        ]
    )
    if new:
        columns.append(sa.Column("last_delivery_at", sa.DateTime(timezone=True), nullable=True))
    return sa.Table(
        "webhook",
        sa.MetaData(),
        *columns,
        sa.PrimaryKeyConstraint("id", name="pk_webhook"),
    )


def upgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    if sqlite:
        # SQLite cannot add a foreign key or widen a column in place: add the
        # columns, then rebuild from the new definition with the data copied.
        op.add_column("webhook", sa.Column("project_id", sa.Integer(), nullable=True))
        op.add_column("webhook", sa.Column("name", sa.String(120), nullable=False, server_default=""))
        op.add_column("webhook", sa.Column("last_delivery_at", sa.DateTime(timezone=True), nullable=True))
        with op.batch_alter_table("webhook", copy_from=_webhook(new=True), recreate="always"):
            pass
        op.create_index("ix_webhook_org", "webhook", ["org_id"])
        op.create_index("ix_webhook_project", "webhook", ["project_id"])
    else:
        op.add_column("webhook", sa.Column("project_id", sa.Integer(), nullable=True))
        op.add_column("webhook", sa.Column("name", sa.String(length=120), nullable=False, server_default=""))
        op.add_column("webhook", sa.Column("last_delivery_at", sa.DateTime(timezone=True), nullable=True))
        op.alter_column(
            "webhook",
            "secret",
            existing_type=sa.String(length=128),
            type_=sa.String(length=512),
            existing_nullable=False,
        )
        op.create_foreign_key(
            "fk_webhook_project_id", "webhook", "project", ["project_id"], ["id"], ondelete="CASCADE"
        )
        op.create_index("ix_webhook_org", "webhook", ["org_id"])
        op.create_index("ix_webhook_project", "webhook", ["project_id"])

    op.create_table(
        "webhook_delivery",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("webhook_id", sa.Integer(), nullable=False),
        sa.Column("event", sa.String(length=120), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("response_excerpt", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["webhook_id"], ["webhook.id"], name="fk_webhook_delivery_webhook_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_webhook_delivery"),
        sa.CheckConstraint("status IN ('pending', 'success', 'failed')", name="ck_webhook_delivery_status"),
    )
    op.create_index("ix_webhook_delivery_webhook_created", "webhook_delivery", ["webhook_id", "created_at"])
    op.create_index("ix_webhook_delivery_status", "webhook_delivery", ["status"])


def downgrade() -> None:
    op.drop_index("ix_webhook_delivery_status", table_name="webhook_delivery")
    op.drop_index("ix_webhook_delivery_webhook_created", table_name="webhook_delivery")
    op.drop_table("webhook_delivery")

    sqlite = op.get_bind().dialect.name == "sqlite"
    # Sealed secrets are longer than the old column; trim them so PostgreSQL
    # accepts the narrower type instead of refusing the downgrade.
    op.execute(sa.text("UPDATE webhook SET secret = substr(secret, 1, 128)"))
    op.drop_index("ix_webhook_project", table_name="webhook")
    op.drop_index("ix_webhook_org", table_name="webhook")
    if sqlite:
        with op.batch_alter_table("webhook", copy_from=_webhook(new=False), recreate="always"):
            pass
    else:
        op.drop_constraint("fk_webhook_project_id", "webhook", type_="foreignkey")
        op.alter_column(
            "webhook",
            "secret",
            existing_type=sa.String(length=512),
            type_=sa.String(length=128),
            existing_nullable=False,
        )
        op.drop_column("webhook", "last_delivery_at")
        op.drop_column("webhook", "name")
        op.drop_column("webhook", "project_id")
