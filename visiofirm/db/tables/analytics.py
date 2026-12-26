"""How long people worked on an image."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Index, Integer, Table

from visiofirm.db.tables.base import Timestamp, _now, metadata

# Active seconds a person spent on one image visit, reported by the editor
# (idle time above a minute is not counted). The source of time-per-image,
# per-day throughput and the admin console's active time.
annotation_time = Table(
    "annotation_time",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("seconds", Float, nullable=False),
    Column("started_at", Timestamp, nullable=False, default=_now),
    CheckConstraint("seconds >= 0", name="seconds_nonnegative"),
    Index("ix_annotation_time_project", "project_id", "user_id", "started_at"),
    Index("ix_annotation_time_image", "image_id", "user_id"),
)
