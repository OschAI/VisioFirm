"""Videos, their frames, tracks and timelines."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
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

video = Table(
    "video",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("path", Text, nullable=False),
    Column("name", String(255), nullable=False),
    Column("duration", Float, nullable=False, default=0.0),
    Column("fps", Float, nullable=False, default=0.0),
    Column("frame_count", Integer, nullable=False, default=0),
    Column("width", Integer, nullable=False, default=0),
    Column("height", Integer, nullable=False, default=0),
    # Read-only item metadata (device, site, shift...), as JSON; NULL when none.
    Column("meta", Text),
    # The seconds of each frame where every picture is one, at a rate that varies; NULL where the rate tells them.
    Column("frame_times", JSON(none_as_null=True)),
    # The seconds of each picture as the file has them, [] where the rate tells them. NULL until they are
    # measured, and where they are those of the frames.
    Column("picture_times", JSON(none_as_null=True)),
    # When the first picture that is not damaged is shown, in seconds from the first of all; NULL until it is measured.
    Column("begins_at", Float),
    UniqueConstraint("project_id", "path", name="uq_video_project_id_path"),
)

# One persistent object identity in a video: its label and per-track attribute
# values. Frame annotations point at it through ``annotation.track_id``.
video_track = Table(
    "video_track",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("video_id", Integer, ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
    Column("label", String(255), nullable=False),
    # Per-track attribute values, as JSON; NULL when none are set.
    Column("attributes", Text),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Index("ix_video_track_video", "video_id"),
    sqlite_autoincrement=True,  # stored history names its ids: none is given twice (migration 0026)
)

# Frames reuse the image table through a virtual path (``<video>#<n>``) rather
# than being extracted to disk, so annotating a video costs no storage.
frame = Table(
    "frame",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("video_id", Integer, ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("frame_number", Integer, nullable=False),
    Column("subsampled", Boolean, nullable=False, default=False),
    Column("timestamp", Float, nullable=False, default=0.0),
    UniqueConstraint("video_id", "frame_number", name="uq_frame_video_id_frame_number"),
    Index("ix_frame_video", "video_id", "frame_number"),
    Index("ix_frame_image", "image_id"),
)

# A video's timeline items: events (a moment, ``frame``) and segments
# (``frame`` to ``end_frame``), each with a label and its class's attribute values.
timeline_item = Table(
    "timeline_item",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("video_id", Integer, ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(8), nullable=False),
    Column("label", String(255), nullable=False),
    Column("frame", Integer, nullable=False),
    Column("end_frame", Integer),
    # Values for the label class's attribute schema, as JSON.
    Column("values", Text, nullable=False, default="{}", server_default="{}"),
    Column("schema_version", Integer, nullable=False, default=1, server_default="1"),
    Column("origin", String(120)),
    Column("confidence", Float),
    Column("run_id", String(64)),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp),
    CheckConstraint("kind IN ('event','segment')", name="kind"),
    CheckConstraint("frame >= 0", name="frame_positive"),
    CheckConstraint(
        "(kind = 'segment' AND end_frame IS NOT NULL AND end_frame > frame) OR "
        "(kind = 'event' AND end_frame IS NULL)",
        name="span",
    ),
    Index("ix_timeline_item_video", "video_id", "task_id", "frame"),
)
