"""3D bounding boxes and monocular depth maps.

Revision ID: 0002_three_d
Revises: 0001_initial
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_three_d"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

KINDS = ("rect", "obbox", "polygon", "classification", "box3d")

# The bare name. Alembic and SQLAlchemy both expand it through the naming
# convention below, so passing the expanded form would produce
# ``ck_annotation_ck_annotation_kind`` and fail to find the constraint.
CHECK = "kind"
CONVENTION = {"ck": "ck_%(table_name)s_%(constraint_name)s"}


def _annotation_table(kinds: tuple[str, ...]) -> sa.Table:
    """The annotation table as it should look after this revision.

    Spelled out rather than imported from ``db.tables``: SQLite cannot alter a
    CHECK constraint, so batch mode rebuilds the table from this definition,
    and a migration that read the live metadata would rebuild it differently
    after every later schema change.
    """
    vocabulary = ",".join(f"'{kind}'" for kind in kinds)
    return sa.Table(
        "annotation", sa.MetaData(naming_convention=CONVENTION),
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("image_id", sa.Integer,
                  sa.ForeignKey("image.id", ondelete="CASCADE", name="fk_annotation_image_id"),
                  nullable=False),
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
        sa.CheckConstraint(f"kind IN ({vocabulary})", name=CHECK),
        # Declared here too: a batch rebuild recreates only what this
        # definition carries, so an omitted index would be dropped silently.
        sa.Index("ix_annotation_image", "image_id"),
        sa.Index("ix_annotation_label", "label"),
    )


def _set_kinds(kinds: tuple[str, ...]) -> None:
    vocabulary = ",".join(f"'{kind}'" for kind in kinds)
    if op.get_bind().dialect.name == "sqlite":
        # recreate="always": with no column operations batch mode would
        # otherwise decide it had nothing to do, and the constraint is only
        # changed by rebuilding the table around it.
        with op.batch_alter_table(
            "annotation", copy_from=_annotation_table(kinds), recreate="always",
        ):
            pass
    else:
        op.drop_constraint(CHECK, "annotation", type_="check")
        op.create_check_constraint(CHECK, "annotation", f"kind IN ({vocabulary})")


def upgrade() -> None:
    op.create_table(
        "depth_map",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("min_depth", sa.Float(), nullable=False),
        sa.Column("max_depth", sa.Float(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["image_id"], ["image.id"],
                                name=op.f("fk_depth_map_image_id"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_depth_map")),
        sa.UniqueConstraint("image_id", name=op.f("uq_depth_map_image_id")),
    )
    op.add_column("annotation", sa.Column("box3d", sa.Text(), nullable=True))
    _set_kinds(KINDS)


def downgrade() -> None:
    op.execute("DELETE FROM annotation WHERE kind = 'box3d'")
    _set_kinds(tuple(k for k in KINDS if k != "box3d"))
    op.drop_column("annotation", "box3d")
    op.drop_table("depth_map")
