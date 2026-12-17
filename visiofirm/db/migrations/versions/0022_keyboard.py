"""Class hotkeys, the log of an image's saves, and a version for every labelling guide.

Revision ID: 0022_keyboard
Revises: 0021_webhooks

``project_class.hotkey`` is the key that picks a class in the editors.
``annotation_save`` records each save of an image's final annotation or of a
person's set, for the editor's history panel. ``guide_version`` (created by
0004) is now written with every change of a project's labelling guide; a guide
written before this gets its first version here, so it can be acknowledged.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0022_keyboard"
down_revision = "0021_webhooks"
branch_labels = None
depends_on = None


def _version_guides() -> None:
    project = sa.table("project", sa.column("id", sa.Integer), sa.column("labeling_guide", sa.Text))
    version = sa.table(
        "guide_version",
        sa.column("project_id", sa.Integer),
        sa.column("version", sa.Integer),
        sa.column("body", sa.Text),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    bind = op.get_bind()
    newest: dict[int, tuple[int, str]] = {
        row.project_id: (row.version, row.body)
        for row in bind.execute(
            sa.select(version.c.project_id, version.c.version, version.c.body).order_by(version.c.version)
        )
    }
    now = datetime.now(UTC)
    missing = []
    for row in bind.execute(sa.select(project).where(project.c.labeling_guide != "")).all():
        number, body = newest.get(row.id, (0, ""))
        if body != row.labeling_guide:
            missing.append(
                {"project_id": row.id, "version": number + 1, "body": row.labeling_guide, "created_at": now}
            )
    if missing:
        bind.execute(sa.insert(version), missing)


def upgrade() -> None:
    op.add_column("project_class", sa.Column("hotkey", sa.String(length=16), nullable=True))
    op.create_table(
        "annotation_save",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("set_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("origin", sa.String(length=120), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("objects", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["image_id"], ["image.id"], name="fk_annotation_save_image_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["set_id"], ["annotation_set.id"], name="fk_annotation_save_set_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_annotation_save_user_id", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_annotation_save"),
        sa.CheckConstraint(
            "action IN ('started','draft','submitted','approved','returned',"
            "'accepted','edited','imported','merged','restored')",
            name="ck_annotation_save_action",
        ),
    )
    op.create_index("ix_annotation_save_image", "annotation_save", ["image_id", "id"])
    op.create_index("ix_annotation_save_set", "annotation_save", ["set_id"])
    _version_guides()


def downgrade() -> None:
    op.drop_index("ix_annotation_save_set", table_name="annotation_save")
    op.drop_index("ix_annotation_save_image", table_name="annotation_save")
    op.drop_table("annotation_save")
    op.drop_column("project_class", "hotkey")
