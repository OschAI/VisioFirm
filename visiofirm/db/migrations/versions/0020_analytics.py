"""Data manager and analytics: active time per image visit, image updated_at and split.

Revision ID: 0020_analytics
Revises: 0019_prediction_runs

``annotation_time`` records the active seconds a person spent on one image
visit (the editor reports them; idle gaps above a minute are not counted).
``image`` gains ``updated_at`` (when its annotations or answers last changed,
backfilled from its annotations and review) with an index for the browser's
"updated between" filter and updated sort, and ``split`` for bulk-assigned
train/validation/test splits.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020_analytics"
down_revision = "0019_prediction_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("image", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("image", sa.Column("split", sa.String(length=16), nullable=True))
    # Existing images: the later of the last annotation change and the review time.
    op.execute(
        "UPDATE image SET updated_at = ("
        "SELECT MAX(COALESCE(annotation.updated_at, annotation.created_at)) "
        "FROM annotation WHERE annotation.image_id = image.id)"
        " WHERE EXISTS (SELECT 1 FROM annotation WHERE annotation.image_id = image.id)"
    )
    op.execute(
        "UPDATE image SET updated_at = reviewed_at "
        "WHERE reviewed_at IS NOT NULL AND (updated_at IS NULL OR reviewed_at > updated_at)"
    )
    op.create_index("ix_image_updated_at", "image", ["project_id", "updated_at", "id"])

    op.create_table(
        "annotation_time",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name="fk_annotation_time_project_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name="fk_annotation_time_image_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_annotation_time_user_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_annotation_time"),
        sa.CheckConstraint("seconds >= 0", name="ck_annotation_time_seconds_nonnegative"),
    )
    op.create_index("ix_annotation_time_project", "annotation_time", ["project_id", "user_id", "started_at"])
    op.create_index("ix_annotation_time_image", "annotation_time", ["image_id", "user_id"])


def downgrade() -> None:
    op.drop_index("ix_annotation_time_image", table_name="annotation_time")
    op.drop_index("ix_annotation_time_project", table_name="annotation_time")
    op.drop_table("annotation_time")
    op.drop_index("ix_image_updated_at", table_name="image")
    op.drop_column("image", "split")
    op.drop_column("image", "updated_at")
