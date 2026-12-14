"""The database schema, as one dialect-neutral definition.

SQLAlchemy Core -- not the ORM. The repository still writes its own queries;
Core is here to render them for whichever dialect is configured, and to give
Alembic something to diff against. VisioFirm runs on SQLite with no
configuration and on PostgreSQL when a deployment outgrows a single file, and
both come from this file.

Everything lives in one database. Before 1.4 each project carried its own
SQLite file, which made "list the projects this account may open" a directory
walk and cross-project questions unanswerable. A ``project_id`` column answers
both, and is the only shape PostgreSQL could have taken anyway.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.types import DateTime

# Explicit names let Alembic emit ALTER statements for constraints on every
# dialect; without them SQLite produces unnamed constraints Alembic cannot
# address later.
metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def _now() -> datetime:
    """Timestamps are generated in Python so both dialects agree on UTC."""
    return datetime.now(UTC)


_Timestamp = DateTime(timezone=True)


def as_utc(value: datetime) -> datetime:
    """A stored timestamp, aware: SQLite hands ``_Timestamp`` columns back naive."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("username", String(120), nullable=False, unique=True),
    Column("email", String(255), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("first_name", String(120), nullable=False),
    Column("last_name", String(120), nullable=False),
    Column("company", String(255), nullable=False, default=""),
    Column("api_key", String(255), unique=True),
    # Personal display preferences, as JSON (``visiofirm.schemas.Preferences``):
    # only the values that differ from the defaults are stored.
    Column("preferences", Text),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    # Set by an administrator: the account cannot sign in or use its tokens.
    Column("disabled_at", _Timestamp),
)

organisation = Table(
    "organisation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("slug", String(64), nullable=False, unique=True),
    # A personal organisation is created on first sign-in and holds one member,
    # so a single annotator never meets the concept.
    Column("personal", Boolean, nullable=False, default=False),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

membership = Table(
    "membership",
    metadata,
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("added_at", _Timestamp, nullable=False, default=_now),
    CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="role"),
    Index("ix_membership_user", "user_id"),
)

project = Table(
    "project",
    metadata,
    Column("id", Integer, primary_key=True),
    # ``folder`` is the directory under projects/ and the key every URL uses;
    # ``name`` is what the annotator typed and may differ after sanitising.
    Column("folder", String(255), nullable=False, unique=True),
    Column("name", String(255), nullable=False),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("description", Text, nullable=False, default=""),
    Column("setup_type", String(64), nullable=False),
    Column("annotation_style", Text),
    # Free text an annotator (or an agent) reads before labelling: class
    # definitions, edge cases. The newest version; EE keeps the history.
    Column("labeling_guide", Text, nullable=False, default="", server_default=""),
    # "organisation": every member of the owning organisation sees it, with
    # their role there. "private": only its creator and the organisation's owners.
    Column("visibility", String(16), nullable=False, default="organisation", server_default="organisation"),
    # Set while the project is archived: readable, but every write is refused.
    Column("archived_at", _Timestamp),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Index("ix_project_org", "org_id"),
)

project_class = Table(
    "project_class",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(255), nullable=False),
    # YOLO imports map a numeric class id onto this list, so the order is data,
    # not presentation: it must not depend on row order.
    Column("position", Integer, nullable=False, default=0),
    UniqueConstraint("project_id", "name", name="uq_project_class_project_id_name"),
)

image = Table(
    "image",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("path", Text, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    Column("reviewed_at", _Timestamp),
    Column("reviewed_by", Integer),
    UniqueConstraint("project_id", "path", name="uq_image_project_id_path"),
    Index("ix_image_project_id", "project_id", "id"),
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp),
    CheckConstraint("kind IN ('rect','obbox','polygon','classification','box3d','mask')", name="kind"),
    Index("ix_annotation_image", "image_id"),
    Index("ix_annotation_label", "label"),
)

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
    UniqueConstraint("project_id", "path", name="uq_video_project_id_path"),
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

from visiofirm.db.platform_tables import *  # noqa: E402,F403 - one metadata, split for size
from visiofirm.db.platform_tables import __all__ as _platform_tables  # noqa: E402

__all__ = [
    *_platform_tables,
    "annotation",
    "depth_map",
    "frame",
    "image",
    "membership",
    "metadata",
    "organisation",
    "project",
    "project_class",
    "users",
    "video",
]
