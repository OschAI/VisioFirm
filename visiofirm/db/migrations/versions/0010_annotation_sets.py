"""Several people annotating one image: annotation sets and agreement.

Revision ID: 0010_annotation_sets
Revises: 0009_semantic_masks

An ``annotation_set`` is one person's own pass over one image and
``set_annotation`` holds its objects. The ``annotation`` table is unchanged:
it stays the image's final set, so no existing row moves. ``image`` gains the
cached agreement between those passes, with and without the model's
predictions counted as one more annotator.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_annotation_sets"
down_revision = "0009_semantic_masks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "annotation_set",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('draft','submitted')", name=op.f("ck_annotation_set_status")),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name=op.f("fk_annotation_set_image_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_annotation_set_owner_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_annotation_set")),
        sa.UniqueConstraint("image_id", "owner_id", name="uq_annotation_set_image_id_owner_id"),
    )
    op.create_table(
        "set_annotation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("set_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("x", sa.Float(), nullable=True),
        sa.Column("y", sa.Float(), nullable=True),
        sa.Column("width", sa.Float(), nullable=True),
        sa.Column("height", sa.Float(), nullable=True),
        sa.Column("rotation", sa.Float(), nullable=False),
        sa.Column("segmentation", sa.Text(), nullable=True),
        sa.Column("box3d", sa.Text(), nullable=True),
        sa.Column("origin", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('rect','obbox','polygon','classification','box3d','mask')",
            name=op.f("ck_set_annotation_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["set_id"], ["annotation_set.id"], name=op.f("fk_set_annotation_set_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_set_annotation")),
    )
    op.create_index("ix_set_annotation_set", "set_annotation", ["set_id"])
    with op.batch_alter_table("image", schema=None) as batch_op:
        batch_op.add_column(sa.Column("agreement", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("agreement_ai", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("image", schema=None) as batch_op:
        batch_op.drop_column("agreement_ai")
        batch_op.drop_column("agreement")
    op.drop_index("ix_set_annotation_set", table_name="set_annotation")
    op.drop_table("set_annotation")
    op.drop_table("annotation_set")
