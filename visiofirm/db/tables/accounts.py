"""The people who sign in."""

from __future__ import annotations

from sqlalchemy import Column, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("username", String(120), nullable=False, unique=True),
    Column("email", String(255), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("first_name", String(120), nullable=False),
    Column("last_name", String(120), nullable=False),
    Column("company", String(255), nullable=False, default=""),
    Column("api_key", String(255), unique=True),
    # Personal display preferences, as JSON (``visiofirm.schemas.Preferences``):
    # only the values that differ from the defaults are stored.
    Column("preferences", Text),
    Column("created_at", Timestamp, nullable=False, default=_now),
    # Set by an administrator: the account cannot sign in or use its tokens.
    Column("disabled_at", Timestamp),
)
