"""Keep the time of each picture of a video whose frame rate varies.

Revision ID: 0030_picture_times
Revises: 0029_image_list_indexes

``frame_times`` stays empty for the videos of before: their annotations were drawn on the pictures that the
frame rate gives, and stay on them (``visiofirm.utils.frame_times``). Their file does not tell when they came,
nor do their frames' timestamps for sure: frames can be deleted, and a frame made again has the rate's.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0030_picture_times"
down_revision = "0029_image_list_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("video", sa.Column("frame_times", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("video", "frame_times")
