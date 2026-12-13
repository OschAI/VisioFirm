"""An index for paging through a project's images.

Revision ID: 0006_image_browser_index
Revises: 0005_account_security

The image browser walks a project's images in id order from a cursor. With
only the primary key, that meant reading every image of every project and
discarding the other projects' rows; ``(project_id, id)`` makes a page a
short index range however large the install.
"""

from __future__ import annotations

from alembic import op

revision = "0006_image_browser_index"
down_revision = "0005_account_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("image", schema=None) as batch_op:
        batch_op.create_index("ix_image_project_id", ["project_id", "id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("image", schema=None) as batch_op:
        batch_op.drop_index("ix_image_project_id")
