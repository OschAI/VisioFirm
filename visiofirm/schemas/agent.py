"""Wire contracts for the assistant: LLM endpoints, chat sessions and the MCP setup.

The message bodies (``AgentMessage.content``) stay open JSON: what a message
holds depends on its role, and a tool's result is whatever the tool answers.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, JsonValue

from visiofirm.schemas.base import Kept, Schema
from visiofirm.schemas.security import TokenOut

AgentChannel = Literal["chat", "mcp", "schedule"]


class ToolCall(Schema):
    arguments: dict[str, object] = Field(default_factory=dict)


class SessionIn(Schema):
    project: str | None = None
    title: str = ""
    channel: AgentChannel = "chat"
    provider_id: int | None = None
    ref: str | None = Field(default=None, max_length=255)


class MessageIn(Schema):
    text: str = Field(min_length=1, max_length=20_000)
    provider_id: int | None = None
    upload_id: str | None = Field(
        default=None, description="Files attached to the message, sent first through /uploads."
    )


class DecisionIn(Schema):
    tool_call_id: str
    approve: bool
    provider_id: int | None = None


class ProviderIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    model: str = Field(min_length=1, max_length=255)
    api_key: str | None = None
    vision: bool = True


class ProviderPatch(Schema):
    name: Kept[Annotated[str, Field(min_length=1, max_length=120)]] = None
    base_url: Kept[Annotated[str, Field(min_length=8, max_length=500)]] = None
    model: Kept[Annotated[str, Field(min_length=1, max_length=255)]] = None
    api_key: str | None = None
    vision: Kept[bool] = None


class McpSwitch(Schema):
    enabled: bool


class McpConnect(Schema):
    clients: list[str] = Field(min_length=1, max_length=20)
    project: str | None = None


class McpSnippets(Schema):
    project: str | None = None
    remote_url: str | None = None
    token_name: str = Field(default="MCP", max_length=120)


class AgentProvider(Schema):
    """An LLM endpoint to chat through. Its key is never read back, only whether it has one."""

    id: int | None
    name: str
    base_url: str
    model: str
    vision: bool
    source: str = Field(description="user: your own; org: offered by your workspace.")
    is_local: bool = Field(description="Served from this machine or a private network.")
    has_key: bool


class AgentStatus(Schema):
    agents_enabled: bool
    configured: bool = Field(description="Whether an LLM endpoint is set up for you.")
    chat_available: bool
    providers: list[AgentProvider]
    is_admin: bool
    mcp_enabled: bool


def _as_shown(status: object) -> object:
    """One that is being stopped still runs."""
    return "running" if status == "stopping" else status


class AgentSession(Schema):
    """One conversation, or one run of an MCP client, and what it has used."""

    id: str
    project_id: int | None
    project: str | None
    user_id: int
    title: str
    channel: str
    status: Annotated[str, BeforeValidator(_as_shown)] = Field(
        description="idle, running, or waiting for an approval."
    )
    running: bool = Field(description="Whether its worker is at work now.")
    provider: str | None
    model: str | None
    ref: str | None
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime
    updated_at: datetime


class AgentMessage(Schema):
    seq: int
    role: Literal["user", "assistant", "tool", "event"]
    content: dict[str, JsonValue]
    created_at: datetime


class AgentConversation(Schema):
    session: AgentSession
    messages: list[AgentMessage]


class AgentMessageSent(Schema):
    seq: int = Field(description="The message's number: read the reply with after=seq.")
    provider: AgentProvider


class AgentDecided(Schema):
    ok: bool


class AgentStopping(Schema):
    stopping: bool


class AgentProviderTest(Schema):
    ok: bool
    reply: str = Field(default="", description="What the model said.")
    tokens: int = 0
    reason: str | None = Field(default=None, description="Why it did not answer, when it did not.")


class LlmModelUsage(Schema):
    model: str
    prompt_tokens: int
    completion_tokens: int
    calls: int


class LlmTotals(Schema):
    prompt_tokens: int
    completion_tokens: int
    calls: int


class LlmUsage(Schema):
    days: int
    by_model: list[LlmModelUsage]
    total: LlmTotals


class McpClientOut(Schema):
    """An agent visiofirm-mcp knows how to set up, and what to paste into it."""

    id: str
    name: str
    kind: str
    detected: bool = Field(description="Whether it is installed on the server's machine.")
    note: str = ""
    remote_ok: bool = Field(default=False, description="Whether it can use a server over HTTP.")
    snippet: str | None = None


class McpStatus(Schema):
    enabled: bool
    installed: bool
    version: str | None
    source: str
    local: bool = Field(description="Whether you are calling from the server's own machine.")
    can_install_server: bool
    can_configure_clients: bool
    server_url: str
    clients: list[McpClientOut]
    connected: list[TokenOut]


class McpSwitched(Schema):
    enabled: bool


class McpInstalled(Schema):
    installed: bool
    version: str | None
    output: str


class McpConnected(Schema):
    client: str
    ok: bool
    message: str
    note: str = ""
    token_id: int | None = None


class McpDisconnected(Schema):
    client: str
    message: str
    revoked_tokens: int


class McpSnippetsOut(Schema):
    token: str = Field(description="A new access token, already filled in to the snippets. Shown once.")
    token_id: int
    clients: list[McpClientOut]
    install: str
