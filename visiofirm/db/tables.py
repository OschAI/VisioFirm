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
    # definitions, edge cases. The newest version; ``guide_version`` has them all.
    Column("labeling_guide", Text, nullable=False, default="", server_default=""),
    # "organisation": every member of the owning organisation sees it, with
    # their role there. "private": only its creator and the organisation's owners.
    Column("visibility", String(16), nullable=False, default="organisation", server_default="organisation"),
    # Set while the project is archived: readable, but every write is refused.
    Column("archived_at", _Timestamp),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    # The current version of the project's schema document (``project.json``).
    # Server-side default only: the model is also used against older migration
    # snapshots (tests/migrations) whose project table lacks this column.
    Column("schema_version", Integer, nullable=False, server_default="1"),
    Index("ix_project_org", "org_id"),
)

# One annotation task of a project: a type from the registry
# (``visiofirm.annotypes``), its options, and its own classes. A preset such
# as "Bounding Box" is a project with one task; ``project.setup_type`` names
# the preset, and "Multi-task" a project with several.
project_task = Table(
    "project_task",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    # What URLs, the API and exports call it: "vehicles", "pose".
    Column("key", String(64), nullable=False),
    Column("type_key", String(64), nullable=False),
    # The type's geometry version its rows were written with.
    Column("type_version", Integer, nullable=False, default=1),
    Column("name", String(255), nullable=False),
    # The type's per-task options, as JSON.
    Column("config", Text, nullable=False, default="{}"),
    Column("position", Integer, nullable=False, default=0),
    # Set instead of deleting a task that still has annotations.
    Column("archived_at", _Timestamp),
    UniqueConstraint("project_id", "key", name="uq_project_task_project_id_key"),
)

project_class = Table(
    "project_class",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(255), nullable=False),
    # YOLO imports map a numeric class id onto this list, so the order is data,
    # not presentation: it must not depend on row order.
    Column("position", Integer, nullable=False, default=0),
    # Unique per task: "person" may be a class of a Pose task and of a Boxes task.
    UniqueConstraint("task_id", "name", name="uq_project_class_task_id_name"),
    # The class's attribute schema, as JSON (a list of ``fields.AttributeDef``).
    Column("attributes", Text, nullable=False, default="[]", server_default="[]"),
    # A keypoint class's skeleton template, as JSON; NULL when it has none.
    Column("skeleton", Text),
    # The key that picks the class in the editors ("c", "shift+3"), besides
    # 1-9 by position; NULL when it has none of its own.
    Column("hotkey", String(16)),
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
    # Read-only item metadata (device, site, shift...), as JSON; NULL when none.
    Column("meta", Text),
    # When the image's annotations or answers last changed (maintained by saves
    # and reviews); indexed for the browser's "updated between" filter and sort.
    Column("updated_at", _Timestamp),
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
)

# Who has an image open: a soft claim, renewed by the editor's heartbeat and
# stale after ten minutes. It never blocks a save; it tells the others that
# someone is on it, and keeps the queue from handing it out twice.
image_claim = Table(
    "image_claim",
    metadata,
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("claimed_at", _Timestamp, nullable=False, default=_now),
    Index("ix_image_claim_user", "user_id"),
)

# The geometries a row can carry. "geometry" is any registry type beyond the
# in-tree ones: its shape is JSON in the ``geometry`` column, and plugin types
# need no new migration. Keypoints, polyline and point keep their JSON there too.
_KINDS = (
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp),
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
    CheckConstraint(_KINDS, name="kind"),
    Index("ix_annotation_image", "image_id"),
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
)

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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp, nullable=False, default=_now),
    Column("submitted_at", _Timestamp),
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("geometry", Text),
    Column("attributes", Text),
    Column("text", Text),
    Column("reading_order", Integer),
    Column("text_meta", Text),
    CheckConstraint(_KINDS, name="kind"),
    Index("ix_set_annotation_set", "set_id"),
)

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
    Column("started_at", _Timestamp, nullable=False, default=_now),
    CheckConstraint("seconds >= 0", name="seconds_nonnegative"),
    Index("ix_annotation_time_project", "project_id", "user_id", "started_at"),
    Index("ix_annotation_time_image", "image_id", "user_id"),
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    CheckConstraint(
        "action IN ('started','draft','submitted','approved','returned',"
        "'accepted','edited','imported','merged','restored')",
        name="action",
    ),
    Index("ix_annotation_save_image", "image_id", "id"),
    Index("ix_annotation_save_set", "set_id"),
)

# A remark on one image, for whoever annotates or reviews it next: a thread
# (replies point at the comment that opened it), optionally pinned to a
# point of the image, and resolved once dealt with.
image_comment = Table(
    "image_comment",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("author_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("parent_id", Integer, ForeignKey("image_comment.id", ondelete="CASCADE")),
    Column("body", Text, nullable=False),
    Column("x", Float),
    Column("y", Float),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp),
    Column("resolved_at", _Timestamp),
    Column("resolved_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    # An issue is a comment that says something is wrong, filed under a
    # category (``visiofirm.schemas.IssueCategory``); a rejection opens one.
    Column("kind", String(8), nullable=False, default="comment", server_default="comment"),
    Column("category", String(24)),
    CheckConstraint("kind IN ('comment','issue')", name="kind"),
    Index("ix_image_comment_image", "image_id"),
)

# Who a comment names with @username, so they can find what is asked of them.
comment_mention = Table(
    "comment_mention",
    metadata,
    Column("comment_id", Integer, ForeignKey("image_comment.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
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
    # Read-only item metadata (device, site, shift...), as JSON; NULL when none.
    Column("meta", Text),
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Index("ix_video_track_video", "video_id"),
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

# Every version of a project's schema document (``project.json``): tasks, fields
# and columns. ``project.schema_version`` names the current one; a response
# records the version it was written against.
project_schema = Table(
    "project_schema",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("version", Integer, nullable=False),
    Column("document", Text, nullable=False),
    Column("note", String(500)),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "version", name="uq_project_schema_project_id_version"),
)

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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp),
    CheckConstraint(
        "(image_id IS NOT NULL AND video_id IS NULL) OR (image_id IS NULL AND video_id IS NOT NULL)",
        name="one_item",
    ),
    UniqueConstraint("image_id", "set_id", name="uq_item_response_image_id_set_id"),
    UniqueConstraint("video_id", "set_id", name="uq_item_response_video_id_set_id"),
    Index("ix_item_response_video", "video_id"),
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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp),
    CheckConstraint("kind IN ('event','segment')", name="kind"),
    CheckConstraint("frame >= 0", name="frame_positive"),
    CheckConstraint(
        "(kind = 'segment' AND end_frame IS NOT NULL AND end_frame > frame) OR "
        "(kind = 'event' AND end_frame IS NULL)",
        name="span",
    ),
    Index("ix_timeline_item_video", "video_id", "task_id", "frame"),
)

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
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp),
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
    Column("updated_at", _Timestamp),
    CheckConstraint(
        "(image_id IS NOT NULL AND video_id IS NULL) OR (image_id IS NULL AND video_id IS NOT NULL)",
        name="one_item",
    ),
    UniqueConstraint("column_id", "image_id", name="uq_column_value_column_id_image_id"),
    UniqueConstraint("column_id", "video_id", name="uq_column_value_column_id_video_id"),
    Index("ix_column_value_image_num", "column_id", "image_id", "num"),
    Index("ix_column_value_image_text", "column_id", "image_id", "text"),
)

# A saved project.json template (built-in templates ship in code); "Save as
# template" and "Copy from project" read and write this table.
template = Table(
    "template",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("key", String(64), nullable=False, unique=True),
    Column("name", String(255), nullable=False),
    Column("description", Text, nullable=False, default=""),
    Column("media", String(16), nullable=False, default="image"),
    Column("document", Text, nullable=False),
    Column("builtin", Boolean, nullable=False, default=False),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

# One write of model predictions: a pre-annotation job, a one-image detection,
# a tracker, an agent tool call or a dataset import. Predictions carry its id
# (``annotation.run_id``), so filters, custom columns and evaluation can pick
# one run apart from another.
prediction_run = Table(
    "prediction_run",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="SET NULL")),
    Column("kind", String(24), nullable=False, default="model", server_default="model"),
    Column("model", String(255), nullable=False, default="", server_default=""),
    Column("version", String(120)),
    Column("parameters", Text, nullable=False, default="{}", server_default="{}"),
    Column("origin", String(120)),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("image_count", Integer, nullable=False, default=0, server_default="0"),
    Column("prediction_count", Integer, nullable=False, default=0, server_default="0"),
    Column("by_class", Text),
    Index("ix_prediction_run_project", "project_id", "created_at"),
    Index("ix_prediction_run_task", "project_id", "task_id"),
)

# What each run wrote on each image, as it wrote it. A pending proposal is an
# ``annotation`` row a person accepts, edits or clears; this copy stays, so a
# run can be evaluated on the images they have approved. Never shown to
# annotators; a new run that replaces pending proposals replaces it too.
run_prediction = Table(
    "run_prediction",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", String(32), ForeignKey("prediction_run.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("label", String(255), nullable=False),
    Column("confidence", Float, nullable=False),
    # The geometry and text columns of ``annotation``.
    Column("x", Float),
    Column("y", Float),
    Column("width", Float),
    Column("height", Float),
    Column("rotation", Float, nullable=False, default=0.0),
    Column("segmentation", Text),
    Column("box3d", Text),
    Column("geometry", Text),
    Column("text", Text),
    Index("ix_run_prediction_run", "run_id", "task_id"),
    Index("ix_run_prediction_image", "image_id", "run_id"),
)

# A run measured against the Final (human) annotations, optionally beside a
# baseline run. The full per-class, confusion-matrix and per-item result is
# stored as JSON so old evaluations read back exactly as they were computed.
evaluation = Table(
    "evaluation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("run_id", String(32), ForeignKey("prediction_run.id", ondelete="CASCADE"), nullable=False),
    Column("baseline_run_id", String(32), ForeignKey("prediction_run.id", ondelete="SET NULL")),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="SET NULL")),
    Column("parameters", Text, nullable=False, default="{}", server_default="{}"),
    Column("result", Text, nullable=False),
    Column("baseline_result", Text),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Index("ix_evaluation_project", "project_id", "created_at"),
    Index("ix_evaluation_run", "run_id"),
)

from visiofirm.db.platform_tables import *  # noqa: E402,F403 - one metadata, split for size
from visiofirm.db.platform_tables import __all__ as _platform_tables  # noqa: E402

__all__ = [
    *_platform_tables,
    "annotation",
    "annotation_save",
    "annotation_set",
    "annotation_time",
    "column_value",
    "comment_mention",
    "depth_map",
    "evaluation",
    "frame",
    "image",
    "image_claim",
    "image_comment",
    "item_response",
    "membership",
    "metadata",
    "organisation",
    "project",
    "project_class",
    "project_column",
    "project_schema",
    "prediction_run",
    "project_task",
    "set_annotation",
    "template",
    "timeline_item",
    "users",
    "video",
    "video_track",
]
