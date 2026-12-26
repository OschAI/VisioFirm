"""Keep the time of each picture as a video's file has it, once it is measured.

Revision ID: 0032_times_in_files
Revises: 0031_deletion_indexes

Empty for the videos of before until somebody needs it: to measure them here would decode every video while
the server starts. Which picture a frame is does not change with it (``visiofirm.services.media.frame_times``).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0032_times_in_files"
down_revision = "0031_deletion_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("video", sa.Column("picture_times", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("video", "picture_times")
