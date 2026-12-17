"""Agents over HTTP: the tool catalogue, chat sessions and LLM endpoints.

``/agent/tools`` is what the separate ``visiofirm-mcp`` server bridges to MCP:
it lists these tools and forwards calls, so a tool added to VisioFirm reaches
every MCP client without an MCP release. Clients that want provenance and undo
create a session first and send its id in ``X-VisioFirm-Agent-Session``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import Field
from sqlalchemy import func, select

from visiofirm import tokens
from visiofirm.actor import current as current_actor
from visiofirm.actor import require_every_project
from visiofirm.admin import is_admin, require_admin
from visiofirm.agent import chat, mcp_setup, providers, tools
from visiofirm.agent.llm import complete, list_models
from visiofirm.agent.switch import install_enabled, require_enabled
from visiofirm.api.deps import BrowserSession, CurrentUser, Jobs, WritingUser, open_project
from visiofirm.db.engine import connection
from visiofirm.db.tables import llm_usage
from visiofirm.errors import ValidationFailed
from visiofirm.models.user import User
from visiofirm.plugins import registry
from visiofirm.schemas import (
    AgentChannel,
    AgentConversation,
    AgentDecided,
    AgentMessageSent,
    AgentProvider,
    AgentProviderTest,
    AgentSession,
    AgentStatus,
    AgentStopping,
    LlmUsage,
    McpConnected,
    McpDisconnected,
    McpInstalled,
    McpSnippetsOut,
    McpStatus,
    McpSwitched,
    Schema,
)
from visiofirm.services.jobs import JobBackend


def _agents_on() -> None:
    # Not Depends(require_enabled) directly: its org_id would become a query parameter.
    require_enabled()


router = APIRouter(prefix="/agent", tags=["agent"], dependencies=[Depends(_agents_on)])
# Readable even when agents are off, so the UI can explain why the panel is gone.
status_router = APIRouter(prefix="/agent", tags=["agent"])


class ToolCall(Schema):
    arguments: dict[str, Any] = Field(default_factory=dict)


class SessionIn(Schema):
    project: str | None = None
    title: str = ""
    channel: AgentChannel = "chat"
    provider_id: int | None = None
    ref: str | None = None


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
    name: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    vision: bool | None = None


def _ctx(user: User, jobs: JobBackend | None = None) -> tools.ToolContext:
    return tools.ToolContext(user=user, jobs=jobs, session_id=current_actor().session_id)


def _provider(user: User, provider_id: int | None) -> providers.Provider:
    ctx = _ctx(user)
    found = providers.available(ctx)
    if not found:
        raise ValidationFailed("Add an LLM endpoint first (Settings > Assistant)")
    if provider_id is None:
        return found[0]
    return providers.get(ctx, provider_id)


# ------------------------------------------------------------------------ tools
@router.get("/tools", summary="Tools available to agents")
async def list_tools(user: CurrentUser) -> list[dict[str, Any]]:
    return [t.describe() for t in tools.catalogue(_ctx(user))]


@router.post("/tools/{tool_name}", summary="Call one tool")
def call_tool(tool_name: str, body: ToolCall, user: CurrentUser, jobs: Jobs) -> dict[str, Any]:
    """MCP ``tools/call`` semantics: errors come back as ``isError`` content,
    not HTTP failures, so the model can read them and recover. Destructive
    tools return a dry run unless ``confirm`` is true."""
    result = tools.call(_ctx(user, jobs=jobs), tool_name, body.arguments)
    return result.as_payload()


# --------------------------------------------------------------------- sessions
@router.post(
    "/sessions",
    response_model=AgentSession,
    status_code=status.HTTP_201_CREATED,
    summary="Start an agent session",
)
async def create_session(body: SessionIn, user: CurrentUser) -> dict[str, Any]:
    if body.project:
        open_project(body.project, user, write=False)
    elif body.channel != "mcp":
        # An MCP client's session only marks its writes; a conversation is read back.
        require_every_project("This token is limited to some projects; name the one to talk about")
    provider = None
    if body.provider_id is not None:
        provider = _provider(user, body.provider_id)
    return chat.create_session(
        user.id, project=body.project, title=body.title, channel=body.channel, provider=provider, ref=body.ref
    )


@router.get("/sessions", response_model=list[AgentSession], summary="Your agent sessions")
async def list_agent_sessions(user: CurrentUser) -> list[dict[str, Any]]:
    return chat.list_sessions(user.id)


@router.get("/sessions/{session_id}", response_model=AgentSession, summary="One session")
async def get_session(session_id: str, user: CurrentUser) -> dict[str, Any]:
    return chat.get_session(session_id, user.id)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a session")
async def delete_session(session_id: str, user: WritingUser) -> None:
    chat.delete_session(session_id, user.id)


@router.get(
    "/sessions/{session_id}/messages", response_model=AgentConversation, summary="Conversation, long-polled"
)
def get_messages(
    session_id: str,
    user: CurrentUser,
    after: int = Query(default=0, ge=0),
    wait: float = Query(
        default=0, ge=0, le=60, description="Hold up to this many seconds for something new."
    ),
) -> dict[str, Any]:
    session = chat.get_session(session_id, user.id)
    # A session that is not working says nothing more until someone does:
    # waiting would only hold a caller who polled just after it finished.
    busy = session["status"] == "running" or session["running"]
    found = chat.wait_for_messages(
        session_id, after, wait if busy else 0, seen=(session["status"], session["running"])
    )
    return {"session": chat.get_session(session_id, user.id), "messages": found}


@router.post(
    "/sessions/{session_id}/messages",
    response_model=AgentMessageSent,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Say something",
)
def post_message(session_id: str, body: MessageIn, user: CurrentUser, jobs: Jobs) -> dict[str, Any]:
    provider = _provider(user, body.provider_id)
    seq = chat.send(session_id, user, provider, jobs, body.text, body.upload_id)
    return {"seq": seq, "provider": provider.public()}


@router.post(
    "/sessions/{session_id}/approvals",
    response_model=AgentDecided,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Answer an approval",
)
def post_decision(session_id: str, body: DecisionIn, user: CurrentUser, jobs: Jobs) -> dict[str, Any]:
    provider = _provider(user, body.provider_id)
    chat.decide(session_id, user, provider, jobs, body.tool_call_id, body.approve)
    return {"ok": True}


@router.post("/sessions/{session_id}/stop", response_model=AgentStopping, summary="Stop a running session")
async def stop_session(session_id: str, user: CurrentUser) -> dict[str, Any]:
    return {"stopping": chat.stop(session_id, user.id)}


# -------------------------------------------------------------------- providers
@router.get("/providers", response_model=list[AgentProvider], summary="LLM endpoints you can chat through")
async def list_providers(user: CurrentUser) -> list[dict[str, Any]]:
    return [p.public() for p in providers.available(_ctx(user))]


@router.post(
    "/providers",
    response_model=AgentProvider,
    status_code=status.HTTP_201_CREATED,
    summary="Add your own LLM endpoint",
)
async def add_provider(body: ProviderIn, user: WritingUser) -> dict[str, Any]:
    """Any OpenAI-compatible base URL: Ollama (http://localhost:11434/v1), vLLM, LM Studio,
    OpenRouter, OpenAI, Anthropic's compatibility endpoint. The key is stored encrypted."""
    for source in registry.provider_sources:
        if any(item.get("managed") for item in source(_ctx(user))):
            raise ValidationFailed("Your organisation manages the LLM endpoints")
    provider_id = providers.create(user.id, **body.model_dump())
    return providers.get(_ctx(user), provider_id).public()


@router.patch("/providers/{provider_id}", response_model=AgentProvider, summary="Change your LLM endpoint")
async def patch_provider(provider_id: int, body: ProviderPatch, user: WritingUser) -> dict[str, Any]:
    providers.change(provider_id, {"user_id": user.id}, **body.model_dump(exclude_unset=True))
    return providers.get(_ctx(user), provider_id).public()


@router.delete(
    "/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove an endpoint"
)
async def delete_provider(provider_id: int, user: WritingUser) -> None:
    providers.remove(provider_id, {"user_id": user.id})


@router.get("/providers/{provider_id}/models", summary="Models the endpoint serves")
def provider_models(provider_id: int, user: CurrentUser) -> list[str]:
    return list_models(providers.get(_ctx(user), provider_id))


@router.post(
    "/providers/{provider_id}/test", response_model=AgentProviderTest, summary="Check the endpoint answers"
)
def test_provider(provider_id: int, user: CurrentUser) -> dict[str, Any]:
    provider = providers.get(_ctx(user), provider_id)
    reply = complete(provider, [{"role": "user", "content": "Reply with the single word: ready"}])
    return {"ok": True, "reply": reply.content[:200], "tokens": reply.prompt_tokens + reply.completion_tokens}


# ------------------------------------------------------------------------ usage
@router.get("/usage", response_model=LlmUsage, summary="Your LLM token usage")
async def my_usage(user: CurrentUser, days: int = Query(default=30, ge=1, le=366)) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days)
    with connection() as conn:
        rows = conn.execute(
            select(
                llm_usage.c.model,
                func.sum(llm_usage.c.prompt_tokens),
                func.sum(llm_usage.c.completion_tokens),
                func.count(),
            )
            .where(llm_usage.c.user_id == user.id, llm_usage.c.ts >= since)
            .group_by(llm_usage.c.model)
        ).all()
    by_model = [
        {"model": r[0], "prompt_tokens": int(r[1] or 0), "completion_tokens": int(r[2] or 0), "calls": r[3]}
        for r in rows
    ]
    total = {key: sum(m[key] for m in by_model) for key in ("prompt_tokens", "completion_tokens", "calls")}
    return {"days": days, "by_model": by_model, "total": total}


@status_router.get(
    "/status", response_model=AgentStatus, summary="Whether the assistant is available, and why not"
)
async def agent_status(user: CurrentUser) -> dict[str, Any]:
    """The chat panel opens only when agents are on and an endpoint is configured."""
    enabled = install_enabled()
    found = providers.available(_ctx(user)) if enabled else []
    return {
        "agents_enabled": enabled,
        "configured": bool(found),
        "chat_available": enabled and bool(found),
        "providers": [p.public() for p in found],
        "is_admin": is_admin(user.id),
        "mcp_enabled": enabled and mcp_setup.enabled(user.id),
    }


# ----------------------------------------------------------------------- MCP setup
class McpSwitch(Schema):
    enabled: bool


class McpConnect(Schema):
    clients: list[str] = Field(min_length=1, max_length=20)
    project: str | None = None


class McpSnippets(Schema):
    project: str | None = None
    remote_url: str | None = None
    token_name: str = "MCP"


def _base_url(request: Request) -> str:
    return str(request.base_url).rstrip("/")


@router.get(
    "/mcp",
    response_model=McpStatus,
    summary="MCP server: installed?, which agents are here, and what can be done from this browser",
)
def mcp_status(request: Request, user: CurrentUser) -> dict[str, Any]:
    installed = mcp_setup.command() is not None
    local = mcp_setup.is_local(request)
    return {
        "enabled": mcp_setup.enabled(user.id),
        "installed": installed,
        "version": mcp_setup.version() if installed else None,
        "source": mcp_setup.source(),
        "local": local,
        "can_install_server": local and is_admin(user.id),
        "can_configure_clients": local and installed,
        "server_url": _base_url(request),
        "clients": mcp_setup.clients(_base_url(request)) if installed else [],
        "connected": [
            t.public()
            for t in tokens.of_user(user.id, "pat")
            if (t.client_id or "").startswith("mcp:") and t.revoked_at is None
        ],
    }


@router.put("/mcp", response_model=McpSwitched, summary="Turn MCP access on or off for yourself")
async def mcp_switch(body: McpSwitch, browser: BrowserSession) -> dict[str, Any]:
    """A browser session only: a token, MCP's own included, must not switch MCP access."""
    user, _ = browser
    mcp_setup.set_enabled(user.id, body.enabled)
    return {"enabled": body.enabled}


@router.post(
    "/mcp/server",
    response_model=McpInstalled,
    summary="Install visiofirm-mcp on this machine (administrators, from this machine)",
)
def mcp_install_server(request: Request, user: CurrentUser) -> dict[str, Any]:
    require_admin(user.id)
    mcp_setup.require_local(request)
    return mcp_setup.install_server()


@router.post(
    "/mcp/clients",
    response_model=list[McpConnected],
    summary="Register visiofirm-mcp with agents installed on this machine",
)
def mcp_connect(body: McpConnect, request: Request, browser: BrowserSession) -> list[dict[str, Any]]:
    user, _ = browser
    mcp_setup.require_local(request)
    if not mcp_setup.enabled(user.id):
        raise ValidationFailed("Turn MCP on first")
    return mcp_setup.connect(user.id, _base_url(request), body.clients, body.project)


@router.delete(
    "/mcp/clients/{client_id}",
    response_model=McpDisconnected,
    summary="Remove visiofirm-mcp from an agent and revoke its token",
)
def mcp_disconnect(client_id: str, request: Request, user: WritingUser) -> dict[str, Any]:
    mcp_setup.require_local(request)
    return mcp_setup.disconnect(user.id, client_id)


@router.post(
    "/mcp/snippets",
    response_model=McpSnippetsOut,
    summary="Configuration to paste into each agent, with a new token filled in",
)
def mcp_snippets(body: McpSnippets, request: Request, browser: BrowserSession) -> dict[str, Any]:
    user, _ = browser
    if not mcp_setup.enabled(user.id):
        raise ValidationFailed("Turn MCP on first")
    raw, token = tokens.create(user.id, body.token_name or "MCP", client_id="mcp:manual")
    found = mcp_setup.clients(_base_url(request), raw, body.project, body.remote_url)
    if not found:
        # The server is not installed here: still give the universal stdio form.
        found = [
            {
                "id": "any",
                "name": "Any MCP client",
                "kind": "terminal",
                "detected": False,
                "note": "",
                "snippet": json.dumps(
                    {
                        "mcpServers": {
                            "visiofirm": {
                                "command": "uvx",
                                "args": mcp_setup.uvx_argv()[1:],
                                "env": {"VISIOFIRM_URL": _base_url(request), "VISIOFIRM_API_KEY": raw},
                            }
                        }
                    },
                    indent=2,
                ),
            }
        ]
    return {
        "token": raw,
        "token_id": token.id,
        "clients": found,
        "install": f"{' '.join(mcp_setup.uvx_argv())} --version   # needs uv; or: pip install {mcp_setup.source()}",
    }
