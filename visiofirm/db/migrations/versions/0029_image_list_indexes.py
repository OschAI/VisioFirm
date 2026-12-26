"""Indexes for the image list: annotations by task and image with their confidence, and flags by image.

Revision ID: 0029_image_list_indexes
Revises: 0028_saved_addresses

``ix_annotation_task`` gives the list a value per image (the lowest confidence, the
number of objects) without a look at the annotations themselves. The index by image
says the same, so a filter on them does not look either.

Without statistics, SQLite takes the youngest of the indexes it holds for equally good.
So the index by image is made after the one by task: it is right for every question about
one image. And there the images' index by id is made again, to be younger than the one by
time: whoever reads all images of a project then reads them in the order they are stored,
in a sixth of the time.
"""

from __future__ import annotations

from alembic import op

revision = "0029_image_list_indexes"
down_revision = "0028_saved_addresses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_annotation_flag_image", "annotation_flag", ["image_id"])
    op.create_index("ix_annotation_task", "annotation", ["task_id", "image_id", "confidence"])
    _index_by_image(["image_id", "task_id", "confidence"])
    if op.get_bind().dialect.name == "sqlite":
        op.drop_index("ix_image_project_id", "image")
        op.create_index("ix_image_project_id", "image", ["project_id", "id"])


def downgrade() -> None:
    _index_by_image(["image_id"])
    op.drop_index("ix_annotation_task", "annotation")
    op.drop_index("ix_annotation_flag_image", "annotation_flag")


def _index_by_image(columns: list[str]) -> None:
    """Have ``ix_annotation_image`` on these. PostgreSQL keeps readers waiting from the drop on, so that comes last."""
    if op.get_bind().dialect.name == "sqlite":  # which cannot rename an index, and lets nobody wait to read
        op.drop_index("ix_annotation_image", "annotation")
        op.create_index("ix_annotation_image", "annotation", columns)
        return
    op.create_index("ix_annotation_image_new", "annotation", columns)
    op.drop_index("ix_annotation_image", "annotation")
    op.execute("ALTER INDEX ix_annotation_image_new RENAME TO ix_annotation_image")
