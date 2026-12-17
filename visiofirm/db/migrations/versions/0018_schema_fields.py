"""Fields, metadata, timeline items, custom columns and schema versions.

Revision ID: 0018_schema_fields
Revises: 0017_video_tracks

``project.json`` is versioned in ``project_schema`` with the current version
on ``project.schema_version``. Item answers live one JSON row per item and
annotation set in ``item_response``; video events and segments in
``timeline_item``; read-only item metadata on ``image.meta`` / ``video.meta``;
custom columns in ``project_column`` with their materialised ``column_value``;
and saved templates in ``template``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018_schema_fields"
down_revision = "0017_video_tracks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("image", sa.Column("meta", sa.Text(), nullable=True))
    op.add_column("video", sa.Column("meta", sa.Text(), nullable=True))

    op.create_table(
        "project_schema",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name="fk_project_schema_project_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_project_schema_created_by", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_project_schema"),
        sa.UniqueConstraint("project_id", "version", name="uq_project_schema_project_id_version"),
    )

    op.create_table(
        "item_response",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=True),
        sa.Column("video_id", sa.Integer(), nullable=True),
        sa.Column("set_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("values", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(length=120), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("etag", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name="fk_item_response_image_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["video_id"], ["video.id"], name="fk_item_response_video_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_item_response"),
        sa.UniqueConstraint("image_id", "set_id", name="uq_item_response_image_id_set_id"),
        sa.UniqueConstraint("video_id", "set_id", name="uq_item_response_video_id_set_id"),
        sa.CheckConstraint(
            "(image_id IS NOT NULL AND video_id IS NULL) OR (image_id IS NULL AND video_id IS NOT NULL)",
            name="ck_item_response_one_item",
        ),
    )
    op.create_index("ix_item_response_video", "item_response", ["video_id"])

    op.create_table(
        "timeline_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("video_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("frame", sa.Integer(), nullable=False),
        sa.Column("end_frame", sa.Integer(), nullable=True),
        sa.Column("values", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("origin", sa.String(length=120), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["video_id"], ["video.id"], name="fk_timeline_item_video_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["project_task.id"], name="fk_timeline_item_task_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_timeline_item"),
        sa.CheckConstraint("kind IN ('event','segment')", name="ck_timeline_item_kind"),
        sa.CheckConstraint("frame >= 0", name="ck_timeline_item_frame_positive"),
        sa.CheckConstraint(
            "(kind = 'segment' AND end_frame IS NOT NULL AND end_frame > frame) OR "
            "(kind = 'event' AND end_frame IS NULL)",
            name="ck_timeline_item_span",
        ),
    )
    op.create_index("ix_timeline_item_video", "timeline_item", ["video_id", "task_id", "frame"])

    op.create_table(
        "project_column",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("sortable", sa.Boolean(), nullable=False),
        sa.Column("filterable", sa.Boolean(), nullable=False),
        sa.Column("show_in_grid", sa.Boolean(), nullable=False),
        sa.Column("show_in_editor", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name="fk_project_column_project_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_project_column"),
        sa.UniqueConstraint("project_id", "key", name="uq_project_column_project_id_key"),
    )
    op.create_index("ix_project_column_project", "project_column", ["project_id", "position"])

    op.create_table(
        "column_value",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("column_id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=True),
        sa.Column("video_id", sa.Integer(), nullable=True),
        sa.Column("num", sa.Float(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["column_id"], ["project_column.id"], name="fk_column_value_column_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name="fk_column_value_image_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["video_id"], ["video.id"], name="fk_column_value_video_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_column_value"),
        sa.UniqueConstraint("column_id", "image_id", name="uq_column_value_column_id_image_id"),
        sa.UniqueConstraint("column_id", "video_id", name="uq_column_value_column_id_video_id"),
        sa.CheckConstraint(
            "(image_id IS NOT NULL AND video_id IS NULL) OR (image_id IS NULL AND video_id IS NOT NULL)",
            name="ck_column_value_one_item",
        ),
    )
    op.create_index("ix_column_value_image_num", "column_value", ["column_id", "image_id", "num"])
    op.create_index("ix_column_value_image_text", "column_value", ["column_id", "image_id", "text"])

    op.create_table(
        "template",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("media", sa.String(length=16), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_template_created_by", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_template"),
        sa.UniqueConstraint("key", name="uq_template_key"),
    )


def downgrade() -> None:
    op.drop_table("template")
    op.drop_index("ix_column_value_image_text", table_name="column_value")
    op.drop_index("ix_column_value_image_num", table_name="column_value")
    op.drop_table("column_value")
    op.drop_index("ix_project_column_project", table_name="project_column")
    op.drop_table("project_column")
    op.drop_index("ix_timeline_item_video", table_name="timeline_item")
    op.drop_table("timeline_item")
    op.drop_index("ix_item_response_video", table_name="item_response")
    op.drop_table("item_response")
    op.drop_table("project_schema")
    # SQLite has supported ALTER TABLE ... DROP COLUMN since 3.35; batch mode
    # would rebuild these parent tables and cascade-delete their children.
    op.drop_column("video", "meta")
    op.drop_column("image", "meta")
    op.drop_column("project", "schema_version")
