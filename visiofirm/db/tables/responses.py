"""Answers to the fields of an image or a video."""

from __future__ import annotations

from sqlalchemy import (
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

# One item's answers to the item fields, per annotation set. ``set_id`` is 0 for
# the final (approved) answer and an ``annotation_set.id`` for a personal pass.
item_response = Table(
    "item_response",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE")),
    Column("video_id", Integer, ForeignKey("video.id", ondelete="CASCADE")),
    # 0 is the final answer; a positive id is an annotation_set.
    Column("set_id", Integer, nullable=False, default=0, server_default="0"),
    # Field values as JSON, keyed by field key.
    Column("values", Text, nullable=False, default="{}", server_default="{}"),
    Column("schema_version", Integer, nullable=False, default=1, server_default="1"),
    Column("origin", String(120)),
    Column("confidence", Float),
    Column("run_id", String(64)),
    Column("etag", String(64), nullable=False, default=""),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp),
    CheckConstraint(
        "(image_id IS NOT NULL AND video_id IS NULL) OR (image_id IS NULL AND video_id IS NOT NULL)",
        name="one_item",
    ),
    UniqueConstraint("image_id", "set_id", name="uq_item_response_image_id_set_id"),
    UniqueConstraint("video_id", "set_id", name="uq_item_response_video_id_set_id"),
    Index("ix_item_response_video", "video_id"),
)
