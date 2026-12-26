"""The annotation tasks of a project."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, Integer, String, Table, Text, UniqueConstraint

from visiofirm.db.tables.base import Timestamp, metadata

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
    Column("archived_at", Timestamp),
    UniqueConstraint("project_id", "key", name="uq_project_task_project_id_key"),
    sqlite_autoincrement=True,  # stored history names its ids: none is given twice (migration 0026)
)
