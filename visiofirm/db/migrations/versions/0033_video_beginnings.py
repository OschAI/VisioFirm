"""Keep when a video's first whole picture is shown, once it is measured.

Revision ID: 0033_video_beginnings
Revises: 0032_times_in_files

Empty for the videos of before until one is opened: to measure them here would read every video while the
server starts, and fetch it from an object storage.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0033_video_beginnings"
down_revision = "0032_times_in_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("video", sa.Column("begins_at", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("video", "begins_at")
