"""Keep what each prediction run wrote, so it can be evaluated on approved images.

Revision ID: 0023_run_predictions
Revises: 0022_keyboard

``run_prediction`` is a copy of every prediction as its run wrote it: accepting,
editing or approving changes or removes the ``annotation`` row, never the copy.
The predictions still pending are copied here; those decided on before are gone.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0023_run_predictions"
down_revision = "0022_keyboard"
branch_labels = None
depends_on = None

_COPIED = (
    "run_id, image_id, task_id, kind, label, confidence, x, y, width, height, rotation, "
    "segmentation, box3d, geometry, text"
)


def upgrade() -> None:
    op.create_table(
        "run_prediction",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("x", sa.Float(), nullable=True),
        sa.Column("y", sa.Float(), nullable=True),
        sa.Column("width", sa.Float(), nullable=True),
        sa.Column("height", sa.Float(), nullable=True),
        sa.Column("rotation", sa.Float(), nullable=False),
        sa.Column("segmentation", sa.Text(), nullable=True),
        sa.Column("box3d", sa.Text(), nullable=True),
        sa.Column("geometry", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id"], ["prediction_run.id"], name="fk_run_prediction_run_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name="fk_run_prediction_image_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["project_task.id"], name="fk_run_prediction_task_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_run_prediction"),
    )
    op.create_index("ix_run_prediction_run", "run_prediction", ["run_id", "task_id"])
    op.create_index("ix_run_prediction_image", "run_prediction", ["image_id", "run_id"])
    op.execute(
        f"INSERT INTO run_prediction ({_COPIED}) SELECT {_COPIED} FROM annotation "
        "WHERE confidence IS NOT NULL AND run_id IN (SELECT id FROM prediction_run)"
    )


def downgrade() -> None:
    op.drop_index("ix_run_prediction_image", table_name="run_prediction")
    op.drop_index("ix_run_prediction_run", table_name="run_prediction")
    op.drop_table("run_prediction")
