"""Each person's own annotation of an image, beside the final one."""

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

from visiofirm.db.tables.annotations import KINDS
from visiofirm.db.tables.base import Timestamp, _now, metadata

# One person's own annotation of one image, beside the image's final one.
#
# The ``annotation`` table stays the final, approved set every export, version
# and tool reads; a person working in a shared project may instead annotate
# the image on their own, here, so that several independent passes can be
# compared and merged into the final set.
annotation_set = Table(
    "annotation_set",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("owner_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("status", String(16), nullable=False, default="draft"),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp, nullable=False, default=_now),
    Column("submitted_at", Timestamp),
    CheckConstraint("status IN ('draft','submitted')", name="status"),
    # One set per person per image: a second pass by the same person would
    # only agree with the first.
    UniqueConstraint("image_id", "owner_id", name="uq_annotation_set_image_id_owner_id"),
)

# The objects of an annotation set: the geometry of ``annotation``, without a
# confidence -- a person drew or accepted every one of them.
set_annotation = Table(
    "set_annotation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("set_id", Integer, ForeignKey("annotation_set.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("label", String(255), nullable=False),
    Column("x", Float),
    Column("y", Float),
    Column("width", Float),
    Column("height", Float),
    Column("rotation", Float, nullable=False, default=0.0),
    Column("segmentation", Text),
    Column("box3d", Text),
    Column("origin", String(120)),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("geometry", Text),
    Column("attributes", Text),
    Column("text", Text),
    Column("reading_order", Integer),
    Column("text_meta", Text),
    CheckConstraint(KINDS, name="kind"),
    Index("ix_set_annotation_set", "set_id"),
)
