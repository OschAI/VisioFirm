"""Semantic segmentation: an annotation can be a class's pixels.

Revision ID: 0009_semantic_masks
Revises: 0008_invitations_and_administration

A ``mask`` annotation holds one class's pixels on one image as COCO's RLE, in
the ``segmentation`` column polygons already use; the label map of a Semantic
Segmentation image is its masks. Only the ``kind`` vocabulary changes.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_semantic_masks"
down_revision = "0008_invitations_and_administration"
branch_labels = None
depends_on = None

KINDS = ("rect", "obbox", "polygon", "classification", "box3d", "mask")

# The bare name: Alembic expands it through the naming convention (see 0002).
CHECK = "kind"
CONVENTION = {"ck": "ck_%(table_name)s_%(constraint_name)s"}


def _annotation_table(kinds: tuple[str, ...]) -> sa.Table:
    """The annotation table as of this revision, for SQLite's rebuild.

    Spelled out rather than read from ``db.tables``, as in 0002: SQLite cannot
    alter a CHECK constraint, so batch mode rebuilds the table from this.
    """
    vocabulary = ",".join(f"'{kind}'" for kind in kinds)
    return sa.Table(
        "annotation",
        sa.MetaData(naming_convention=CONVENTION),
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "image_id",
            sa.Integer,
            sa.ForeignKey("image.id", ondelete="CASCADE", name="fk_annotation_image_id"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Integer),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("x", sa.Float),
        sa.Column("y", sa.Float),
        sa.Column("width", sa.Float),
        sa.Column("height", sa.Float),
        sa.Column("rotation", sa.Float, nullable=False),
        sa.Column("segmentation", sa.Text),
        sa.Column("box3d", sa.Text),
        sa.Column("confidence", sa.Float),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("origin", sa.String(120)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(f"kind IN ({vocabulary})", name=CHECK),
        sa.Index("ix_annotation_image", "image_id"),
        sa.Index("ix_annotation_label", "label"),
    )


def _set_kinds(kinds: tuple[str, ...]) -> None:
    vocabulary = ",".join(f"'{kind}'" for kind in kinds)
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("annotation", copy_from=_annotation_table(kinds), recreate="always"):
            pass
    else:
        op.drop_constraint(CHECK, "annotation", type_="check")
        op.create_check_constraint(CHECK, "annotation", f"kind IN ({vocabulary})")


def upgrade() -> None:
    _set_kinds(KINDS)


def downgrade() -> None:
    op.execute("DELETE FROM annotation WHERE kind = 'mask'")
    _set_kinds(KINDS[:-1])
