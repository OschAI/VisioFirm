"""Image OCR: text regions carry a transcription, reading order and metadata.

Revision ID: 0016_ocr
Revises: 0014_annotation_tasks

``annotation`` and ``set_annotation`` gain ``text`` (the transcription),
``reading_order`` (1..n within an image) and ``text_meta`` (JSON: language,
script, legibility, granularity). On PostgreSQL a trigram GIN index makes
substring search over ``text`` cheap; SQLite searches with LIKE.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016_ocr"
down_revision = "0015_annotation_attributes"
branch_labels = None
depends_on = None

TABLES = ("annotation", "set_annotation")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("text", sa.Text(), nullable=True))
        op.add_column(table, sa.Column("reading_order", sa.Integer(), nullable=True))
        op.add_column(table, sa.Column("text_meta", sa.Text(), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        op.create_index(
            "ix_annotation_text_trgm",
            "annotation",
            ["text"],
            postgresql_using="gin",
            postgresql_ops={"text": "gin_trgm_ops"},
        )
    else:
        op.create_index("ix_annotation_text_trgm", "annotation", ["text"])


def downgrade() -> None:
    op.drop_index("ix_annotation_text_trgm", table_name="annotation")
    for table in TABLES:
        if op.get_bind().dialect.name == "sqlite":
            with op.batch_alter_table(table) as batch:
                batch.drop_column("text_meta")
                batch.drop_column("reading_order")
                batch.drop_column("text")
        else:
            op.drop_column(table, "text_meta")
            op.drop_column(table, "reading_order")
            op.drop_column(table, "text")
