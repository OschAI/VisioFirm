"""Annotation attributes, class skeletons and the keypoints/polyline/point kinds.

Revision ID: 0015_annotation_attributes
Revises: 0014_annotation_tasks

``project_class`` gains ``attributes`` (its JSON attribute schema) and
``skeleton`` (a keypoint class's template). ``annotation`` and
``set_annotation`` gain ``attributes`` (the values), and their ``kind`` check
accepts the three new geometry kinds: keypoints, polyline and point. Those
three store their geometry as JSON in the existing ``geometry`` column, as the
registry types do.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_annotation_attributes"
down_revision = "0014_annotation_tasks"
branch_labels = None
depends_on = None

OLD_KINDS = ("rect", "obbox", "polygon", "classification", "box3d", "mask", "geometry")
NEW_KINDS = (*OLD_KINDS, "keypoints", "polyline", "point")
NEW_KIND_NAMES = ("keypoints", "polyline", "point")
CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}


def _kinds(kinds: tuple[str, ...]) -> str:
    return "kind IN ({})".format(",".join(f"'{k}'" for k in kinds))


def _kind_check(kinds: tuple[str, ...]) -> sa.CheckConstraint:
    return sa.CheckConstraint(_kinds(kinds), name="kind")


def _annotation(with_attributes: bool) -> sa.Table:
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
        sa.Column(
            "task_id",
            sa.Integer,
            sa.ForeignKey("project_task.id", ondelete="CASCADE", name="fk_annotation_task_id"),
            nullable=False,
        ),
        sa.Column("geometry", sa.Text),
        *([sa.Column("attributes", sa.Text)] if with_attributes else []),
        _kind_check(NEW_KINDS if with_attributes else OLD_KINDS),
        sa.Index("ix_annotation_image", "image_id"),
        sa.Index("ix_annotation_label", "label"),
    )


def _set_annotation(with_attributes: bool) -> sa.Table:
    return sa.Table(
        "set_annotation",
        sa.MetaData(naming_convention=CONVENTION),
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "set_id",
            sa.Integer,
            sa.ForeignKey("annotation_set.id", ondelete="CASCADE", name="fk_set_annotation_set_id"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("x", sa.Float),
        sa.Column("y", sa.Float),
        sa.Column("width", sa.Float),
        sa.Column("height", sa.Float),
        sa.Column("rotation", sa.Float, nullable=False),
        sa.Column("segmentation", sa.Text),
        sa.Column("box3d", sa.Text),
        sa.Column("origin", sa.String(120)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "task_id",
            sa.Integer,
            sa.ForeignKey("project_task.id", ondelete="CASCADE", name="fk_set_annotation_task_id"),
            nullable=False,
        ),
        sa.Column("geometry", sa.Text),
        *([sa.Column("attributes", sa.Text)] if with_attributes else []),
        _kind_check(NEW_KINDS if with_attributes else OLD_KINDS),
        sa.Index("ix_set_annotation_set", "set_id"),
    )


def _project_class(with_fields: bool) -> sa.Table:
    return sa.Table(
        "project_class",
        sa.MetaData(naming_convention=CONVENTION),
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer,
            sa.ForeignKey("project.id", ondelete="CASCADE", name="fk_project_class_project_id"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Integer,
            sa.ForeignKey("project_task.id", ondelete="CASCADE", name="fk_project_class_task_id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        *(
            [
                sa.Column("attributes", sa.Text, nullable=False, server_default="[]"),
                sa.Column("skeleton", sa.Text),
            ]
            if with_fields
            else []
        ),
        sa.UniqueConstraint("task_id", "name", name="uq_project_class_task_id_name"),
    )


_REBUILT = {"annotation": _annotation, "set_annotation": _set_annotation}


def upgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    op.add_column("project_class", sa.Column("attributes", sa.Text(), nullable=False, server_default="[]"))
    op.add_column("project_class", sa.Column("skeleton", sa.Text(), nullable=True))
    for table in ("annotation", "set_annotation"):
        op.add_column(table, sa.Column("attributes", sa.Text(), nullable=True))
    if sqlite:
        # SQLite cannot alter a CHECK constraint: rebuild both tables from the new definition.
        for table, rebuilt in _REBUILT.items():
            with op.batch_alter_table(table, copy_from=rebuilt(True), recreate="always"):
                pass
        return
    for table in ("annotation", "set_annotation"):
        op.drop_constraint(op.f(f"ck_{table}_kind"), table, type_="check")
        op.create_check_constraint(op.f(f"ck_{table}_kind"), table, _kinds(NEW_KINDS))


def downgrade() -> None:
    # What the old schema cannot hold: the three new geometry kinds. Their
    # attribute values and every class's schema/skeleton are gone with the columns.
    marks = ", ".join(f"'{kind}'" for kind in NEW_KIND_NAMES)
    op.execute(f"DELETE FROM annotation WHERE kind IN ({marks})")
    op.execute(f"DELETE FROM set_annotation WHERE kind IN ({marks})")
    sqlite = op.get_bind().dialect.name == "sqlite"
    if sqlite:
        for table, rebuilt in _REBUILT.items():
            with op.batch_alter_table(table, copy_from=rebuilt(False), recreate="always"):
                pass
        with op.batch_alter_table("project_class", copy_from=_project_class(False), recreate="always"):
            pass
        return
    for table in ("annotation", "set_annotation"):
        op.drop_constraint(op.f(f"ck_{table}_kind"), table, type_="check")
        op.create_check_constraint(op.f(f"ck_{table}_kind"), table, _kinds(OLD_KINDS))
        op.drop_column(table, "attributes")
    op.drop_column("project_class", "skeleton")
    op.drop_column("project_class", "attributes")
