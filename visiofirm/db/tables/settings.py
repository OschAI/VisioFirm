"""Settings that administrators change while the server runs."""

from __future__ import annotations

from sqlalchemy import Column, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

# Policies (LLM gateway, agent tool rules, retention, storage, class locks,
# model pinning) are small JSON documents keyed by scope; one table instead of
# a table per policy.
platform_setting = Table(
    "platform_setting",
    metadata,
    Column("scope", String(16), primary_key=True),  # install | org | project
    Column("scope_id", Integer, primary_key=True),  # 0 for install
    Column("key", String(64), primary_key=True),
    Column("value", Text, nullable=False),
    Column("updated_at", Timestamp, nullable=False, default=_now),
)
