"""The team workflow: an image's stage, soft claims, and issues.

Revision ID: 0013_team_workflow
Revises: 0012_incidents

``image`` gains its ``stage`` (new, in progress, submitted, in review, rework,
done) and who last submitted it. ``image_claim`` holds who has an image open.
``review_assignment``, there since 1.4, becomes the person's task on an image
and gets an index to find someone's tasks. ``image_comment`` gains its
``kind`` (a comment or an issue) and an issue's category.

An image approved before, or carrying a person's annotations, is done: that
is what the image browser already counted as annotated.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.schema import CreateColumn

revision = "0013_team_workflow"
down_revision = "0012_incidents"
branch_labels = None
depends_on = None

STAGES = "stage IN ('new','in_progress','submitted','in_review','rework','done')"
KINDS = "kind IN ('comment','issue')"


def _add_checked(table: str, column: sa.Column, check: str) -> None:
    """Add a column and its CHECK without rebuilding the table.

    Batch mode would rebuild the table on SQLite, and with foreign keys on,
    dropping the old copy cascades into every row that points at it: all the
    annotations, comments and sets of every image. SQLite accepts a CHECK in
    ``ADD COLUMN`` itself.
    """
    name = f"ck_{table}_{column.name}"
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        spec = CreateColumn(column).compile(dialect=bind.dialect)
        op.execute(f"ALTER TABLE {table} ADD COLUMN {spec} CONSTRAINT {name} CHECK ({check})")
    else:
        op.add_column(table, column)
        op.create_check_constraint(name, table, check)


def upgrade() -> None:
    _add_checked("image", sa.Column("stage", sa.String(length=12), server_default="new", nullable=False), STAGES)
    op.add_column("image", sa.Column("submitted_by", sa.Integer(), nullable=True))
    op.create_index("ix_image_project_stage", "image", ["project_id", "stage", "id"])
    op.execute(
        "UPDATE image SET stage = 'done' WHERE reviewed_at IS NOT NULL OR EXISTS ("
        "SELECT 1 FROM annotation WHERE annotation.image_id = image.id AND annotation.confidence IS NULL)"
    )
    op.create_table(
        "image_claim",
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name=op.f("fk_image_claim_image_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_image_claim_user_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("image_id", "user_id", name=op.f("pk_image_claim")),
    )
    op.create_index("ix_image_claim_user", "image_claim", ["user_id"])
    op.create_index(
        "ix_review_assignment_assignee", "review_assignment", ["project_id", "assignee_id", "status"]
    )
    _add_checked(
        "image_comment", sa.Column("kind", sa.String(length=8), server_default="comment", nullable=False), KINDS
    )
    op.add_column("image_comment", sa.Column("category", sa.String(length=24), nullable=True))


def downgrade() -> None:
    # Dropping a column drops its own CHECK too, on SQLite and PostgreSQL alike.
    op.drop_column("image_comment", "category")
    op.drop_column("image_comment", "kind")
    op.drop_index("ix_review_assignment_assignee", table_name="review_assignment")
    op.drop_index("ix_image_claim_user", table_name="image_claim")
    op.drop_table("image_claim")
    op.drop_index("ix_image_project_stage", table_name="image")
    op.drop_column("image", "submitted_by")
    op.drop_column("image", "stage")
