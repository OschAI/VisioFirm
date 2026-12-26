"""Indexes for what goes with a deleted image: without them, each image is looked for in every row of five tables.

Revision ID: 0031_deletion_indexes
Revises: 0030_picture_times
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0031_deletion_indexes"
down_revision = "0030_picture_times"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_column_value_image", "column_value", "image_id"),
    ("ix_branch_entry_image", "branch_entry", "image_id"),
    ("ix_review_assignment_image", "review_assignment", "image_id"),
    ("ix_frame_image", "frame", "image_id"),
    ("ix_image_comment_parent", "image_comment", "parent_id"),
)


def upgrade() -> None:
    for name, table, column in INDEXES:
        op.create_index(name, table, [column])
    # Few values are a video's.
    of_video = sa.text("video_id IS NOT NULL")
    op.create_index(
        "ix_column_value_video", "column_value", ["video_id"], postgresql_where=of_video, sqlite_where=of_video
    )


def downgrade() -> None:
    op.drop_index("ix_column_value_video", "column_value")
    for name, table, _column in reversed(INDEXES):
        op.drop_index(name, table)
