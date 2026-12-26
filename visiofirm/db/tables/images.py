"""Images, and what is worked out from their pixels."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from visiofirm.db.tables.base import Timestamp, _now, metadata

image = Table(
    "image",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("path", Text, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    Column("reviewed_at", Timestamp),
    Column("reviewed_by", Integer),
    # Read-only item metadata (device, site, shift...), as JSON; NULL when none.
    Column("meta", Text),
    # When the image's annotations or answers last changed (maintained by saves
    # and reviews); indexed for the browser's "updated between" filter and sort.
    Column("updated_at", Timestamp),
    # The dataset split the image was assigned to (train, val, test...); NULL
    # lets an export draw it at random by ratio.
    Column("split", String(16)),
    # How far the people who annotated the image independently agree, 0..1,
    # and the same with the model's predictions counted as one more of them.
    # Kept here when a set changes, so the browser sorts and filters on it.
    Column("agreement", Float),
    Column("agreement_ai", Float),
    # Where the image stands in the team's workflow (``visiofirm.services.workflow``),
    # and who last submitted it: a reviewer is someone else, and a rejected
    # image may go back to them.
    Column("stage", String(12), nullable=False, default="new", server_default="new"),
    Column("submitted_by", Integer),
    CheckConstraint("stage IN ('new','in_progress','submitted','in_review','rework','done')", name="stage"),
    UniqueConstraint("project_id", "path", name="uq_image_project_id_path"),
    Index("ix_image_project_id", "project_id", "id"),
    Index("ix_image_project_stage", "project_id", "stage", "id"),
    Index("ix_image_updated_at", "project_id", "updated_at", "id"),
    sqlite_autoincrement=True,  # stored history names its ids: none is given twice (migration 0026)
)

# A monocular depth estimate for one image. The map itself is a 16-bit PNG on
# disk beside the image -- a float32 array per image would be megabytes in the
# database -- and these columns are what turn those integers back into metres.
depth_map = Table(
    "depth_map",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("path", Text, nullable=False),
    Column("model", String(120), nullable=False),
    Column("min_depth", Float, nullable=False),
    Column("max_depth", Float, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    # The camera the backend inferred, in pixels. Null for a backend that
    # infers none -- the viewer then falls back to an assumed field of view.
    Column("fx", Float, nullable=True),
    Column("fy", Float, nullable=True),
    Column("cx", Float, nullable=True),
    Column("cy", Float, nullable=True),
    Column("created_at", Timestamp, nullable=False, default=_now),
)

image_embedding = Table(
    "image_embedding",
    metadata,
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("model", String(120), nullable=False),
    Column("dim", Integer, nullable=False),
    # float32, L2-normalised, so similarity is one dot product.
    Column("vector", LargeBinary, nullable=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Index("ix_image_embedding_project", "project_id"),
)
