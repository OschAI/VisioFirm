"""The classes of a task, an organisation's lists of them, and the changes asked for."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, Integer, String, Table, Text, UniqueConstraint

from visiofirm.db.tables.base import Timestamp, _now, metadata

project_class = Table(
    "project_class",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(255), nullable=False),
    # Data, not presentation: YOLO imports map a numeric class id onto this order.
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

taxonomy = Table(
    "taxonomy",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(120), nullable=False),
    Column("classes", Text, nullable=False, default="[]"),
    Column("updated_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("org_id", "name", name="uq_taxonomy_org_id_name"),
)

class_change_request = Table(
    "class_change_request",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("action", String(16), nullable=False),  # add | rename | merge | delete
    Column("payload", Text, nullable=False),
    Column("status", String(10), nullable=False, default="pending"),
    Column("requested_by", Integer),
    Column("decided_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("decided_at", Timestamp),
)
