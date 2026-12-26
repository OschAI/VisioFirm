"""The versions of a project's label schema, and templates of it."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Table, Text, UniqueConstraint

from visiofirm.db.tables.base import Timestamp, _now, metadata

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
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "version", name="uq_project_schema_project_id_version"),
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
    Column("created_at", Timestamp, nullable=False, default=_now),
)
