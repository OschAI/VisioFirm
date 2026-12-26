"""Remember whether a saved address may lead to the server's own network.

Revision ID: 0028_saved_addresses
Revises: 0027_sign_in_attempts

``inside`` is what the address of a webhook or an LLM endpoint led to when it was
saved. The rows of before stay empty here: the server looks their addresses up
when it next starts (``visiofirm.db.saved_addresses``).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0028_saved_addresses"
down_revision = "0027_sign_in_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("webhook", "llm_provider"):
        op.add_column(table, sa.Column("inside", sa.Boolean(), nullable=True))


def downgrade() -> None:
    for table in ("webhook", "llm_provider"):
        op.drop_column(table, "inside")
