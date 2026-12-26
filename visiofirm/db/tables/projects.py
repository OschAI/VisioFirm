"""Projects and the roles people have in one."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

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
    # What an annotator reads before labelling. The newest version; ``guide_version`` has them all.
    Column("labeling_guide", Text, nullable=False, default="", server_default=""),
    # "organisation": every member of the owning organisation sees it, with
    # their role there. "private": only its creator and the organisation's owners.
    Column("visibility", String(16), nullable=False, default="organisation", server_default="organisation"),
    # Set while the project is archived: readable, but every write is refused.
    Column("archived_at", Timestamp),
    Column("created_at", Timestamp, nullable=False, default=_now),
    # The current version of ``project.json``. Server-side default only: the model is also used against
    # older migration snapshots (tests/migrations) whose project table lacks this column.
    Column("schema_version", Integer, nullable=False, server_default="1"),
    Index("ix_project_org", "org_id"),
)

# Per-project roles, overriding the organisation role for one project.
project_member = Table(
    "project_member",
    metadata,
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("added_at", Timestamp, nullable=False, default=_now),
)
