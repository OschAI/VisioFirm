"""Who is to do what on an image, and who has it open."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, Index, Integer, String, Table, UniqueConstraint

from visiofirm.db.tables.base import Timestamp, _now, metadata

# One person's task on one image: to annotate it or to review it. The team
# workflow (``visiofirm.services.workflow``) opens it when a lead assigns the
# image, closes it when the person submits or decides, and marks it skipped
# when they skip; a skip without an assignment is recorded here too.
review_assignment = Table(
    "review_assignment",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("assignee_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(12), nullable=False, default="review"),  # review | annotate | consensus
    Column("assigned_by", Integer),
    Column("due_at", Timestamp),
    Column("status", String(8), nullable=False, default="open"),  # open | done | skipped
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("completed_at", Timestamp),
    UniqueConstraint("project_id", "image_id", "assignee_id", "kind", name="uq_review_assignment_unique"),
    Index("ix_review_assignment_assignee", "project_id", "assignee_id", "status"),
    Index("ix_review_assignment_image", "image_id"),
)

# Who has an image open: a soft claim, renewed by the editor's heartbeat and
# stale after ten minutes. It never blocks a save; it tells the others that
# someone is on it, and keeps the queue from handing it out twice.
image_claim = Table(
    "image_claim",
    metadata,
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("claimed_at", Timestamp, nullable=False, default=_now),
    Index("ix_image_claim_user", "user_id"),
)
