"""Commits, branches and tags of a dataset, and merge requests."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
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

# Content-addressed per-image annotation sets: a commit is a manifest of
# image -> blob hash, so an unchanged image costs nothing in a new commit.
annotation_blob = Table(
    "annotation_blob",
    metadata,
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
    Column("hash", String(64), primary_key=True),
    Column("content", Text, nullable=False),
)

dataset_commit = Table(
    "dataset_commit",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("sha", String(40), nullable=False),
    Column("parent_sha", String(40)),
    Column("merge_parent_sha", String(40)),
    Column("branch", String(255), nullable=False, default="main"),
    Column("message", Text, nullable=False, default=""),
    Column("author_id", Integer),
    Column("origin", String(120)),
    # zlib-compressed JSON {"images": {image name: blob hash}, "tasks": [...]}, or only the images before 2.0.
    Column("manifest", LargeBinary, nullable=False),
    Column("home_task_id", Integer),  # of an older commit's objects that name none; may be deleted since
    Column("stats", Text, nullable=False, default="{}"),
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "sha", name="uq_dataset_commit_project_id_sha"),
)

dataset_ref = Table(
    "dataset_ref",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(255), nullable=False),
    Column("kind", String(8), nullable=False),  # "branch" | "tag"
    Column("commit_sha", String(40)),
    Column("protected", Boolean, nullable=False, default=False),
    Column("created_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "kind", "name", name="uq_dataset_ref_project_id_kind_name"),
)

# A branch's working state: images whose annotations differ from the commit
# the branch started at. Everything else reads through to that commit.
branch_entry = Table(
    "branch_entry",
    metadata,
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
    Column("branch", String(255), primary_key=True),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), primary_key=True),
    Column("blob_hash", String(64), nullable=False),
    Column("updated_by", Integer),
    Column("updated_at", Timestamp, nullable=False, default=_now),
    Index("ix_branch_entry_image", "image_id"),
)

merge_request = Table(
    "merge_request",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("number", Integer, nullable=False),
    Column("title", String(255), nullable=False),
    Column("description", Text, nullable=False, default=""),
    Column("source_branch", String(255), nullable=False),
    Column("target_branch", String(255), nullable=False, default="main"),
    Column("status", String(8), nullable=False, default="open"),  # open | merged | closed
    Column("required_approvals", Integer, nullable=False, default=1),
    Column("author_id", Integer),
    Column("origin", String(120)),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("merged_at", Timestamp),
    Column("merged_by", Integer),
    Column("merge_commit_sha", String(40)),
    UniqueConstraint("project_id", "number", name="uq_merge_request_project_id_number"),
)

mr_approval = Table(
    "mr_approval",
    metadata,
    Column("mr_id", Integer, ForeignKey("merge_request.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("created_at", Timestamp, nullable=False, default=_now),
)

mr_comment = Table(
    "mr_comment",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("mr_id", Integer, ForeignKey("merge_request.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer),
    Column("body", Text, nullable=False),
    Column("image", Text),
    Column("created_at", Timestamp, nullable=False, default=_now),
)
