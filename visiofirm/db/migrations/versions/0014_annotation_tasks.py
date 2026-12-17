"""Annotation tasks: a project holds tasks, each of one annotation type.

Revision ID: 0014_annotation_tasks
Revises: 0013_team_workflow

``project_task`` is new. Every existing project gets the one task its preset
always meant -- a Bounding Box project a ``box`` task, a Segmentation project
a ``polygon`` task -- and its classes and annotations are filed under it, so
no geometry moves. ``project.setup_type`` stays, as the preset's name.

Class names become unique per task rather than per project. ``annotation``
and ``set_annotation`` gain the task they answer and a ``geometry`` column for
registry types beyond the six built-in ones, whose rows carry the kind
``geometry``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014_annotation_tasks"
down_revision = "0013_team_workflow"
branch_labels = None
depends_on = None

OLD_KINDS = ("rect", "obbox", "polygon", "classification", "box3d", "mask")
NEW_KINDS = (*OLD_KINDS, "geometry")
CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}

# Each preset's one task: (setup type, type key, task name).
PRESETS = (
    ("Bounding Box", "box", "Box"),
    ("Oriented Bounding Box", "obb", "Rotated box"),
    ("Segmentation", "polygon", "Polygon"),
    ("Classification", "classification", "Image classification"),
    ("Video Detection", "box", "Box"),
    ("Video Segmentation", "polygon", "Polygon"),
    ("3D Bounding Box", "box3d", "3D box"),
    ("3D Scene", "box3d", "3D box"),
    ("Semantic Segmentation", "mask", "Semantic mask"),
)


def _kinds(kinds: tuple[str, ...]) -> str:
    return "kind IN ({})".format(",".join(f"'{k}'" for k in kinds))


def _kind_check(kinds: tuple[str, ...]) -> sa.CheckConstraint:
    return sa.CheckConstraint(_kinds(kinds), name="kind")


def _task_columns(table: str, tasks: bool) -> list[sa.Column]:
    if not tasks:
        return []
    return [
        sa.Column(
            "task_id",
            sa.Integer,
            sa.ForeignKey("project_task.id", ondelete="CASCADE", name=f"fk_{table}_task_id"),
            nullable=False,
        ),
        sa.Column("geometry", sa.Text),
    ]


def _annotation(tasks: bool) -> sa.Table:
    """The annotation table before (``tasks=False``) or after this revision, for SQLite's rebuild.

    Spelled out rather than read from ``db.tables``, as in 0009: SQLite cannot
    alter a CHECK constraint, so batch mode rebuilds the table from this.
    """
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
        *_task_columns("annotation", tasks),
        _kind_check(NEW_KINDS if tasks else OLD_KINDS),
        sa.Index("ix_annotation_image", "image_id"),
        sa.Index("ix_annotation_label", "label"),
    )


def _set_annotation(tasks: bool) -> sa.Table:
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
        *_task_columns("set_annotation", tasks),
        _kind_check(NEW_KINDS if tasks else OLD_KINDS),
        sa.Index("ix_set_annotation_set", "set_id"),
    )


def _project_class(tasks: bool) -> sa.Table:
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
        *(
            [
                sa.Column(
                    "task_id",
                    sa.Integer,
                    sa.ForeignKey("project_task.id", ondelete="CASCADE", name="fk_project_class_task_id"),
                    nullable=False,
                )
            ]
            if tasks
            else []
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.UniqueConstraint(
            "task_id" if tasks else "project_id",
            "name",
            name="uq_project_class_task_id_name" if tasks else "uq_project_class_project_id_name",
        ),
    )


# Which task each existing row belongs to: its project's only one.
_BACKFILL = {
    "project_class": "project_task.project_id = project_class.project_id",
    "annotation": "project_task.project_id = (SELECT image.project_id FROM image WHERE image.id = annotation.image_id)",
    "set_annotation": (
        "project_task.project_id = (SELECT image.project_id FROM annotation_set "
        "JOIN image ON image.id = annotation_set.image_id WHERE annotation_set.id = set_annotation.set_id)"
    ),
}
_REBUILT = {"project_class": _project_class, "annotation": _annotation, "set_annotation": _set_annotation}


def upgrade() -> None:
    op.create_table(
        "project_task",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("type_key", sa.String(length=64), nullable=False),
        sa.Column("type_version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("config", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"], name=op.f("fk_project_task_project_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_task")),
        sa.UniqueConstraint("project_id", "key", name="uq_project_task_project_id_key"),
    )
    type_key = " ".join(f"WHEN '{setup}' THEN '{key}'" for setup, key, _ in PRESETS)
    name = " ".join(f"WHEN '{setup}' THEN '{label}'" for setup, _, label in PRESETS)
    op.execute(
        "INSERT INTO project_task (project_id, key, type_key, type_version, name, config, position) "
        f"SELECT id, CASE setup_type {type_key} ELSE 'box' END, CASE setup_type {type_key} ELSE 'box' END, "
        f"1, CASE setup_type {name} ELSE 'Box' END, '{{}}', 0 FROM project"
    )

    sqlite = op.get_bind().dialect.name == "sqlite"
    for table, matches in _BACKFILL.items():
        op.add_column(table, sa.Column("task_id", sa.Integer(), nullable=True))
        if table != "project_class":
            op.add_column(table, sa.Column("geometry", sa.Text(), nullable=True))
        op.execute(f"UPDATE {table} SET task_id = (SELECT project_task.id FROM project_task WHERE {matches})")
        if sqlite:
            with op.batch_alter_table(table, copy_from=_REBUILT[table](True), recreate="always"):
                pass
            continue
        op.alter_column(table, "task_id", nullable=False)
        op.create_foreign_key(
            f"fk_{table}_task_id", table, "project_task", ["task_id"], ["id"], ondelete="CASCADE"
        )
    if not sqlite:
        op.drop_constraint("uq_project_class_project_id_name", "project_class", type_="unique")
        op.create_unique_constraint("uq_project_class_task_id_name", "project_class", ["task_id", "name"])
        for table in ("annotation", "set_annotation"):
            op.drop_constraint(op.f(f"ck_{table}_kind"), table, type_="check")
            op.create_check_constraint(op.f(f"ck_{table}_kind"), table, _kinds(NEW_KINDS))


def downgrade() -> None:
    # What the old schema cannot hold: other types' geometry, and a class
    # name a project now has in two tasks (the first one is kept).
    op.execute("DELETE FROM annotation WHERE kind = 'geometry'")
    op.execute("DELETE FROM set_annotation WHERE kind = 'geometry'")
    op.execute(
        "DELETE FROM project_class WHERE id NOT IN "
        "(SELECT keep FROM (SELECT MIN(id) AS keep FROM project_class GROUP BY project_id, name) AS kept)"
    )
    if op.get_bind().dialect.name == "sqlite":
        # Rebuilt from the old definitions: only their columns are copied across.
        for table, rebuilt in _REBUILT.items():
            with op.batch_alter_table(table, copy_from=rebuilt(False), recreate="always"):
                pass
    else:
        for table in ("annotation", "set_annotation"):
            op.drop_constraint(op.f(f"ck_{table}_kind"), table, type_="check")
            op.create_check_constraint(op.f(f"ck_{table}_kind"), table, _kinds(OLD_KINDS))
            op.drop_column(table, "geometry")
        op.drop_constraint("uq_project_class_task_id_name", "project_class", type_="unique")
        op.create_unique_constraint("uq_project_class_project_id_name", "project_class", ["project_id", "name"])
        for table in _REBUILT:
            op.drop_constraint(f"fk_{table}_task_id", table, type_="foreignkey")
            op.drop_column(table, "task_id")
    op.drop_table("project_task")
