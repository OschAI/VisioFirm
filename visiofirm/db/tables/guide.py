"""The labelling guide's versions, and the quiz on it."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, ForeignKey, Integer, Table, Text, UniqueConstraint

from visiofirm.db.tables.base import Timestamp, _now, metadata

guide_version = Table(
    "guide_version",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("version", Integer, nullable=False),
    Column("body", Text, nullable=False),
    Column("created_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "version", name="uq_guide_version_project_id_version"),
)

guide_ack = Table(
    "guide_ack",
    metadata,
    Column("guide_version_id", Integer, ForeignKey("guide_version.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("acked_at", Timestamp, nullable=False, default=_now),
)

guide_quiz = Table(
    "guide_quiz",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("question", Text, nullable=False),
    Column("choices", Text, nullable=False),
    Column("answer", Integer, nullable=False),
)

quiz_attempt = Table(
    "quiz_attempt",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("score", Float, nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
)
