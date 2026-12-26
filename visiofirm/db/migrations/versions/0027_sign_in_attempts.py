"""Count wrong passwords and second-step codes, for the wait before the next try.

Revision ID: 0027_sign_in_attempts
Revises: 0026_commit_home

Kept in the database so that several servers count together. The lock of the
second step (``user_totp.failures`` and ``locked_until``) is no longer used.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0027_sign_in_attempts"
down_revision = "0026_commit_home"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sign_in_attempt",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("failures", sa.Float(), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_sign_in_attempt")),
    )
    op.create_index(op.f("ix_sign_in_attempt_last_at"), "sign_in_attempt", ["last_at"])


def downgrade() -> None:
    op.drop_table("sign_in_attempt")
