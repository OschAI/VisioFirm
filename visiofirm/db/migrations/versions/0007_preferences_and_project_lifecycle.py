"""Personal preferences, project visibility and archiving.

Revision ID: 0007_preferences_and_project_lifecycle
Revises: 0006_image_browser_index

Three columns, no data change: ``users.preferences`` holds what a person
changed from the default display settings, ``project.visibility`` narrows a
project in a shared organisation to its creator and the owners, and
``project.archived_at`` makes a project read-only.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_preferences_and_project_lifecycle"
down_revision = "0006_image_browser_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("preferences", sa.Text(), nullable=True))
    with op.batch_alter_table("project", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("visibility", sa.String(length=16), nullable=False, server_default="organisation")
        )
        batch_op.add_column(sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("project", schema=None) as batch_op:
        batch_op.drop_column("archived_at")
        batch_op.drop_column("visibility")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("preferences")
