"""The assistant's conversations, models, schedules and tools."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from visiofirm.db.tables.base import Timestamp, _now, metadata

agent_session = Table(
    "agent_session",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE")),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("title", String(255), nullable=False, default=""),
    # "chat" for the in-app panel, "mcp" for an external client, "schedule" for a run the scheduler started.
    Column("channel", String(16), nullable=False, default="chat"),
    Column("provider", String(120)),
    Column("model", String(255)),
    Column("ref", String(255)),
    Column("status", String(16), nullable=False, default="idle"),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("updated_at", Timestamp, nullable=False, default=_now),
    Index("ix_agent_session_user", "user_id"),
)

agent_message = Table(
    "agent_message",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("session_id", String(36), ForeignKey("agent_session.id", ondelete="CASCADE"), nullable=False),
    Column("seq", Integer, nullable=False),
    # OpenAI chat roles plus "event" for things the UI shows but the model
    # never sees (an approval asked for, a tool refused by policy).
    Column("role", String(16), nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("session_id", "seq", name="uq_agent_message_session_id_seq"),
)

agent_schedule = Table(
    "agent_schedule",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(120), nullable=False),
    Column("trigger", String(12), nullable=False),  # cron | on_upload
    Column("cron", String(120)),
    Column("prompt", Text, nullable=False),
    Column("provider_id", Integer),
    Column("open_mr", Boolean, nullable=False, default=True),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_by", Integer),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("last_run_at", Timestamp),
    Column("last_status", Text),
)

llm_provider = Table(
    "llm_provider",
    metadata,
    Column("id", Integer, primary_key=True),
    # A user's own endpoint or one an org admin set up for everyone (through
    # a plugin). Exactly one of the two is set.
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE")),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE")),
    Column("name", String(120), nullable=False),
    Column("base_url", String(500), nullable=False),
    # Whether it may lead to the server's own network, as a webhook's.
    Column("inside", Boolean),
    # Encrypted with a key derived from the install's secret.
    Column("api_key", Text),
    Column("model", String(255), nullable=False),
    Column("vision", Boolean, nullable=False, default=True),
    Column("created_at", Timestamp, nullable=False, default=_now),
)

llm_usage = Table(
    "llm_usage",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", Timestamp, nullable=False, default=_now),
    Column("user_id", Integer),
    Column("org_id", Integer),
    Column("project_id", Integer),
    Column("session_id", String(36)),
    Column("provider", String(120)),
    Column("model", String(255)),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("cost", Float, nullable=False, default=0.0),
    Index("ix_llm_usage_ts", "ts"),
)

custom_tool = Table(
    "custom_tool",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(64), nullable=False),
    Column("description", Text, nullable=False),
    Column("input_schema", Text, nullable=False),
    Column("url", String(1000), nullable=False),
    Column("headers", Text),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_at", Timestamp, nullable=False, default=_now),
    UniqueConstraint("org_id", "name", name="uq_custom_tool_org_id_name"),
)
