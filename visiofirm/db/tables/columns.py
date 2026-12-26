"""The image browser's custom columns and their values."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from visiofirm.db.tables.base import Timestamp, _now, metadata

# A custom grid column: at most ten per project, each sourced from an item
# field, metadata, or a computed count, agreement, aggregate or prediction stat.
project_column = Table(
    "project_column",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("key", String(64), nullable=False),
    Column("name", String(255), nullable=False),
    # ColumnSource as JSON.
    Column("source", Text, nullable=False),
    Column("format", String(16), nullable=False, default="text"),
    Column("position", Integer, nullable=False, default=0),
    Column("sortable", Boolean, nullable=False, default=True),
    Column("filterable", Boolean, nullable=False, default=True),
    Column("show_in_grid", Boolean, nullable=False, default=True),
    Column("show_in_editor", Boolean, nullable=False, default=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp),
    UniqueConstraint("project_id", "key", name="uq_project_column_project_id_key"),
    Index("ix_project_column_project", "project_id", "position"),
)

# A custom column's value for one item, materialised when it is saved so sorting
# and filtering 100k images stays an indexed query. ``num`` is the sortable
# number, ``text`` the display string.
column_value = Table(
    "column_value",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("column_id", Integer, ForeignKey("project_column.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE")),
    Column("video_id", Integer, ForeignKey("video.id", ondelete="CASCADE")),
    Column("num", Float),
    Column("text", Text),
    Column("updated_at", Timestamp),
    CheckConstraint(
        "(image_id IS NOT NULL AND video_id IS NULL) OR (image_id IS NULL AND video_id IS NOT NULL)",
        name="one_item",
    ),
    UniqueConstraint("column_id", "image_id", name="uq_column_value_column_id_image_id"),
    UniqueConstraint("column_id", "video_id", name="uq_column_value_column_id_video_id"),
    Index("ix_column_value_image_num", "column_id", "image_id", "num"),
    Index("ix_column_value_image_text", "column_id", "image_id", "text"),
    # A deleted item's values are looked for in every column.
    Index("ix_column_value_image", "image_id"),
)
Index(
    "ix_column_value_video",
    column_value.c.video_id,
    postgresql_where=column_value.c.video_id.is_not(None),
    sqlite_where=column_value.c.video_id.is_not(None),
)
