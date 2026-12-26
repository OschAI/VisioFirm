"""Remarks on images, and who they name."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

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
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp),
    Column("resolved_at", Timestamp),
    Column("resolved_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    # An issue is a comment that says something is wrong, filed under a
    # category (``visiofirm.schemas.IssueCategory``); a rejection opens one.
    Column("kind", String(8), nullable=False, default="comment", server_default="comment"),
    Column("category", String(24)),
    CheckConstraint("kind IN ('comment','issue')", name="kind"),
    Index("ix_image_comment_image", "image_id"),
    Index("ix_image_comment_parent", "parent_id"),
)

# Who a comment names with @username, so they can find what is asked of them.
comment_mention = Table(
    "comment_mention",
    metadata,
    Column("comment_id", Integer, ForeignKey("image_comment.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
)
