"""Per-image camera intrinsics on a depth map.

Revision ID: 0003_depth_intrinsics
Revises: 0002_three_d

MoGe-2 infers the camera alongside the depth, and a point cloud unprojected
with the real focal length is the difference between a box that sits on the
object and one that leans off it. Nullable, because the YOLO26 depth heads
infer nothing and those rows keep falling back to an assumed field of view.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_depth_intrinsics"
down_revision = "0002_three_d"
branch_labels = None
depends_on = None

COLUMNS = ("fx", "fy", "cx", "cy")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column("depth_map", sa.Column(name, sa.Float(), nullable=True))


def downgrade() -> None:
    # Batch mode so SQLite, which cannot drop a column in place, rebuilds the
    # table instead of failing.
    with op.batch_alter_table("depth_map") as batch:
        for name in COLUMNS:
            batch.drop_column(name)
