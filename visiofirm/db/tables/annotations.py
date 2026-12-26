"""Annotations and predictions, their history and their flags."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

# The geometries a row can carry. "geometry" is any registry type beyond the
# in-tree ones: its shape is JSON in the ``geometry`` column, and plugin types
# need no new migration. Keypoints, polyline and point keep their JSON there too.
KINDS = (
    "kind IN ('rect','obbox','polygon','classification','box3d','mask',"
    "'keypoints','polyline','point','geometry')"
)

# One table for human annotations and model predictions, separated by a
# nullable confidence: NULL means a person drew it. Two tables with identical
# geometry forced every read, write and delete path to be written twice.
annotation = Table(
    "annotation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer),
    Column("kind", String(16), nullable=False),
    Column("label", String(255), nullable=False),
    Column("x", Float),
    Column("y", Float),
    Column("width", Float),
    Column("height", Float),
    Column("rotation", Float, nullable=False, default=0.0),
    # A polygon's flat points, or a mask's COCO RLE, as JSON.
    Column("segmentation", Text),
    # An oriented 3D box as JSON, the same way a polygon's points are stored:
    # it is always read and written whole, and never filtered on.
    Column("box3d", Text),
    Column("confidence", Float),
    # Who produced it: "human", "model:<name>", "agent:<session>", "import".
    # NULL on rows written before provenance existed, read as "human".
    Column("origin", String(120)),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp),
    # The task it answers; its type says how to read the row.
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    # A registry type's own geometry, as JSON, for every type but the six
    # built-in ones, which keep the columns above.
    Column("geometry", Text),
    # Values for the class's attribute schema, as JSON; NULL when none are set.
    Column("attributes", Text),
    # A text region's transcription, its place in reading order, and its
    # metadata (language, script, legibility, granularity) as JSON.
    Column("text", Text),
    Column("reading_order", Integer),
    Column("text_meta", Text),
    # The video track (``video_track``) this frame's object belongs to.
    Column("track_id", Integer, ForeignKey("video_track.id", ondelete="SET NULL")),
    # The prediction run (``prediction_run``) that wrote this proposal; kept on
    # an accepted annotation too, as provenance. Null on human work and on
    # predictions written before runs existed.
    Column("run_id", String(32)),
    CheckConstraint(KINDS, name="kind"),
    # With the confidence, the image list's filters and sort orders need no look at the rows.
    Index("ix_annotation_task", "task_id", "image_id", "confidence"),
    Index("ix_annotation_image", "image_id", "task_id", "confidence"),
    Index("ix_annotation_label", "label"),
    Index("ix_annotation_track", "track_id"),
    Index("ix_annotation_run", "run_id"),
    # Partial text search: a trigram GIN index on PostgreSQL, a plain one elsewhere.
    Index(
        "ix_annotation_text_trgm",
        "text",
        postgresql_using="gin",
        postgresql_ops={"text": "gin_trgm_ops"},
    ),
    sqlite_autoincrement=True,  # stored history names its ids: none is given twice (migration 0026)
)

# One save of an image's final annotation (``set_id`` NULL) or of a person's
# set, for the editor's history: who saved what, and what it did to the image.
annotation_save = Table(
    "annotation_save",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("set_id", Integer, ForeignKey("annotation_set.id", ondelete="CASCADE")),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("origin", String(120)),
    Column("action", String(16), nullable=False),
    Column("objects", Integer, nullable=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
    CheckConstraint(
        "action IN ('started','draft','submitted','approved','returned',"
        "'accepted','edited','imported','merged','restored')",
        name="action",
    ),
    Index("ix_annotation_save_image", "image_id", "id"),
    Index("ix_annotation_save_set", "set_id"),
)

annotation_flag = Table(
    "annotation_flag",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    # Annotation ids change when an image is saved whole, so the flag keeps
    # the id it was raised against for reference and is anchored to the image.
    Column("annotation_id", Integer),
    Column("reason", Text, nullable=False),
    Column("origin", String(120)),
    Column("created_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("resolved_at", Timestamp),
    Column("resolved_by", Integer),
    Column("resolution", Text),
    Index("ix_annotation_flag_project", "project_id", "resolved_at"),
    Index("ix_annotation_flag_image", "image_id"),
)
