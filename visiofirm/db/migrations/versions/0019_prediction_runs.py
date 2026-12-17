"""Prediction runs and evaluations.

Revision ID: 0019_prediction_runs
Revises: 0018_schema_fields

Every pre-annotation, detection, tracker, agent or import write gets a
``prediction_run`` row (model, version, parameters, who, when, counts) and its
predictions carry ``annotation.run_id``. ``evaluation`` stores a run measured
against the Final annotations, optionally beside a baseline run.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019_prediction_runs"
down_revision = "0018_schema_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prediction_run",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False, server_default="model"),
        sa.Column("model", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("version", sa.String(length=120), nullable=True),
        sa.Column("parameters", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("origin", sa.String(length=120), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("image_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prediction_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("by_class", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name="fk_prediction_run_project_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["project_task.id"], name="fk_prediction_run_task_id", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_prediction_run_created_by", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_prediction_run"),
    )
    op.create_index("ix_prediction_run_project", "prediction_run", ["project_id", "created_at"])
    op.create_index("ix_prediction_run_task", "prediction_run", ["project_id", "task_id"])

    op.create_table(
        "evaluation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("baseline_run_id", sa.String(length=32), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("parameters", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("baseline_result", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name="fk_evaluation_project_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["prediction_run.id"], name="fk_evaluation_run_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["baseline_run_id"],
            ["prediction_run.id"],
            name="fk_evaluation_baseline_run_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["project_task.id"], name="fk_evaluation_task_id", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_evaluation_created_by", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_evaluation"),
    )
    op.create_index("ix_evaluation_project", "evaluation", ["project_id", "created_at"])
    op.create_index("ix_evaluation_run", "evaluation", ["run_id"])

    op.add_column("annotation", sa.Column("run_id", sa.String(length=32), nullable=True))
    op.create_index("ix_annotation_run", "annotation", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_annotation_run", table_name="annotation")
    # SQLite has supported ALTER TABLE ... DROP COLUMN since 3.35; batch mode
    # would rebuild this parent table.
    op.drop_column("annotation", "run_id")
    op.drop_index("ix_evaluation_run", table_name="evaluation")
    op.drop_index("ix_evaluation_project", table_name="evaluation")
    op.drop_table("evaluation")
    op.drop_index("ix_prediction_run_task", table_name="prediction_run")
    op.drop_index("ix_prediction_run_project", table_name="prediction_run")
    op.drop_table("prediction_run")
