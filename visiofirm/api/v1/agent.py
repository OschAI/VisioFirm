"""Agents over HTTP: the tool catalogue, chat sessions and LLM endpoints.

``/agent/tools`` is what the separate ``visiofirm-mcp`` server bridges to MCP:
it lists these tools and forwards calls, so a tool added to VisioFirm reaches
every MCP client without an MCP release. Clients that want provenance and undo
create a session first and send its id in ``X-VisioFirm-Agent-Session``.
"""

from __future__ import annotations

import json
import shlex
from datetime import UTC, datetime, timedelta

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, Depends, Query, Request, status

from visiofirm.accounts import tokens
from visiofirm.accounts.access import open_project
from visiofirm.accounts.administrators import is_admin, require_admin
from visiofirm.accounts.user import User
from visiofirm.agent import chat, mcp_setup, providers, tools
from visiofirm.agent.chat_completions import ChatMessage
from visiofirm.agent.llm import Provider, complete, list_models
from visiofirm.agent.switch import install_enabled, require_enabled
from visiofirm.api.deps import BrowserSession, CurrentUser, Jobs, Projects, WritingUser
from visiofirm.api.errors import refusals
from visiofirm.config import public_url
from visiofirm.core.actor import current as current_actor
from visiofirm.core.actor import require_every_project
from visiofirm.db.agent_sessions import AT_WORK, usage_since
from visiofirm.errors import EndpointFailed, ValidationFailed
from visiofirm.plugins import registry
from visiofirm.schemas.agent import (
    AgentConversation,
    AgentDecided,
    AgentMessageSent,
    AgentProvider,
    AgentProviderTest,
    AgentSession,
    AgentStatus,
    AgentStopping,
    DecisionIn,
    LlmModelUsage,
    LlmTotals,
    LlmUsage,
    McpClientOut,
    McpConnect,
    McpConnected,
    McpDisconnected,
    McpInstalled,
    McpSnippets,
    McpSnippetsOut,
    McpStatus,
    McpSwitch,
    McpSwitched,
    MessageIn,
    ProviderIn,
    ProviderPatch,
    SessionIn,
    ToolCall,
)
from visiofirm.schemas.assists import UndoRequest, UndoResult
from visiofirm.services.annotating import undoing
from visiofirm.services.jobs import JobBackend


def _agents_on() -> None:
    # Not Depends(require_enabled) directly: its org_id would become a query parameter.
    require_enabled()


router = APIRouter(prefix="/agent", tags=["agent"], dependencies=[Depends(_agents_on)])
# Readable even when agents are off, so the UI can explain why the panel is gone.
status_router = APIRouter(prefix="/agent", tags=["agent"])
# And what an agent did can be undone then.
undo_router = APIRouter(prefix="/projects/{name}", tags=["assist"])


def _ctx(user: User, jobs: JobBackend | None = None) -> tools.ToolContext:
    return tools.ToolContext(user=user, jobs=jobs, session_id=current_actor().session_id)


def _provider(user: User, provider_id: int | None) -> Provider:
    ctx = _ctx(user)
    found = providers.available(ctx)
    if not found:
        raise ValidationFailed("Add an LLM endpoint first (Settings > Assistant)")
    if provider_id is None:
        return found[0]
    return providers.get(ctx, provider_id)


def _shown(provider: Provider) -> AgentProvider:
    return AgentProvider.model_validate(provider.public())


# ------------------------------------------------------------------------ tools
@router.get("/tools", summary="Tools available to agents")
def list_tools(user: CurrentUser) -> list[dict[str, object]]:
    return [t.describe() for t in tools.catalogue(_ctx(user))]


# Tools have threads of their own: they work with models and files of the object storage, and one that
# hangs must not keep the pages and the rest of the API from an answer.
_TOOLS = CapacityLimiter(20)


@router.post("/tools/{tool_name}", summary="Call one tool")
async def call_tool(tool_name: str, body: ToolCall, user: CurrentUser, jobs: Jobs) -> dict[str, object]:
    """MCP ``tools/call`` semantics: errors come back as ``isError`` content,
    not HTTP failures, so the model can read them and recover. Destructive
    tools return a dry run unless ``confirm`` is true."""
    result = await to_thread.run_sync(
        tools.call, _ctx(user, jobs=jobs), tool_name, body.arguments, limiter=_TOOLS
    )
    return result.as_payload()


# --------------------------------------------------------------------- sessions
@router.post(
    "/sessions",
    response_model=AgentSession,
    status_code=status.HTTP_201_CREATED,
    summary="Start an agent session",
)
def create_session(body: SessionIn, user: CurrentUser) -> AgentSession:
    if body.project:
        open_project(body.project, user, write=False)
    elif body.channel != "mcp":
        # An MCP client's session only marks its writes; a conversation is read back.
        require_every_project("This token is limited to some projects; name the one to talk about")
    provider = None
    if body.provider_id is not None:
        provider = _provider(user, body.provider_id)
    made = chat.create_session(
        user.id, project=body.project, title=body.title, channel=body.channel, provider=provider, ref=body.ref
    )
    return AgentSession.model_validate(made)


@router.get("/sessions", response_model=list[AgentSession], summary="Your agent sessions")
def list_agent_sessions(user: CurrentUser) -> list[AgentSession]:
    return [AgentSession.model_validate(chat.shown(session)) for session in chat.list_sessions(user.id)]


@router.get("/sessions/{session_id}", response_model=AgentSession, summary="One session")
def get_session(session_id: str, user: CurrentUser) -> AgentSession:
    return AgentSession.model_validate(chat.shown(chat.get_session(session_id, user.id)))


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a session")
def delete_session(session_id: str, user: WritingUser) -> None:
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
) -> AgentConversation:
    session = chat.get_session(session_id, user.id)
    # A session that is not working says nothing more until someone does:
    # waiting would only hold a caller who polled just after it finished.
    busy = session["status"] in AT_WORK or session["running"]
    found = chat.wait_for_messages(
        session_id, after, wait if busy else 0, seen=(session["status"], session["running"])
    )
    return AgentConversation.model_validate(
        {"session": chat.shown(chat.get_session(session_id, user.id)), "messages": found}
    )


@router.post(
    "/sessions/{session_id}/messages",
    response_model=AgentMessageSent,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Say something",
)
def post_message(session_id: str, body: MessageIn, user: CurrentUser, jobs: Jobs) -> AgentMessageSent:
    provider = _provider(user, body.provider_id)
    seq = chat.send(session_id, user, provider, jobs, body.text, body.upload_id)
    return AgentMessageSent(seq=seq, provider=_shown(provider))


@router.post(
    "/sessions/{session_id}/approvals",
    response_model=AgentDecided,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Answer an approval",
)
def post_decision(session_id: str, body: DecisionIn, user: WritingUser, jobs: Jobs) -> AgentDecided:
    # A token that may not write is refused here, and whoever is no person by chat.decide.
    provider = _provider(user, body.provider_id)
    chat.decide(session_id, user, provider, jobs, body.tool_call_id, body.approve)
    return AgentDecided(ok=True)


@router.post("/sessions/{session_id}/stop", response_model=AgentStopping, summary="Stop a running session")
def stop_session(session_id: str, user: CurrentUser) -> AgentStopping:
    return AgentStopping(stopping=chat.stop(session_id, user.id))


@undo_router.post(
    "/agent-sessions/{session_id}/undo",
    response_model=UndoResult,
    summary="Undo what an agent session changed",
)
def undo_agent(
    name: str, session_id: str, body: UndoRequest, user: CurrentUser, repo: Projects
) -> UndoResult:
    """Every image the session touched goes back to how it was before.

    Images a person edited after the agent are skipped (and listed) unless
    ``force``, so undoing an agent never silently throws away human work.
    """
    return UndoResult(**undoing.undo_session(repo, session_id, dry_run=body.dry_run, force=body.force))


# -------------------------------------------------------------------- providers
@router.get("/providers", response_model=list[AgentProvider], summary="LLM endpoints you can chat through")
def list_providers(user: CurrentUser) -> list[AgentProvider]:
    return [_shown(p) for p in providers.available(_ctx(user))]


@router.post(
    "/providers",
    response_model=AgentProvider,
    status_code=status.HTTP_201_CREATED,
    summary="Add your own LLM endpoint",
)
def add_provider(body: ProviderIn, user: WritingUser) -> AgentProvider:
    """Any OpenAI-compatible base URL: Ollama (http://localhost:11434/v1), vLLM, LM Studio,
    OpenRouter, OpenAI, Anthropic's compatibility endpoint. The key is stored encrypted."""
    for source in registry.provider_sources:
        if any(item.get("managed") for item in source(_ctx(user))):
            raise ValidationFailed("Your workspace manages the LLM endpoints")
    provider_id = providers.create(user.id, **body.model_dump())
    return _shown(providers.get(_ctx(user), provider_id))


@router.patch("/providers/{provider_id}", response_model=AgentProvider, summary="Change your LLM endpoint")
def patch_provider(provider_id: int, body: ProviderPatch, user: WritingUser) -> AgentProvider:
    providers.change(provider_id, {"user_id": user.id}, **body.model_dump(exclude_unset=True))
    return _shown(providers.get(_ctx(user), provider_id))


@router.delete(
    "/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove an endpoint"
)
def delete_provider(provider_id: int, user: WritingUser) -> None:
    providers.remove(provider_id, {"user_id": user.id})


@router.get(
    "/providers/{provider_id}/models",
    summary="Models the endpoint serves",
    responses=refusals(EndpointFailed),
)
def provider_models(provider_id: int, user: CurrentUser) -> list[str]:
    return list_models(providers.get(_ctx(user), provider_id))


@router.post(
    "/providers/{provider_id}/test", response_model=AgentProviderTest, summary="Check the endpoint answers"
)
def test_provider(provider_id: int, user: CurrentUser) -> AgentProviderTest:
    """Asks its model for one word. ``ok`` is false where none came, and ``reason`` says why."""
    provider = providers.get(_ctx(user), provider_id)
    try:
        reply = complete(provider, [ChatMessage(role="user", content="Reply with the single word: ready")])
    except EndpointFailed as failed:
        return AgentProviderTest(ok=False, reason=failed.detail)
    return AgentProviderTest(
        ok=True, reply=reply.content[:200], tokens=reply.prompt_tokens + reply.completion_tokens
    )


# ------------------------------------------------------------------------ usage
@router.get("/usage", response_model=LlmUsage, summary="Your LLM token usage")
def my_usage(user: CurrentUser, days: int = Query(default=30, ge=1, le=366)) -> LlmUsage:
    used = usage_since(user.id, datetime.now(UTC) - timedelta(days=days))
    total = LlmTotals(
        prompt_tokens=sum(model["prompt_tokens"] for model in used),
        completion_tokens=sum(model["completion_tokens"] for model in used),
        calls=sum(model["calls"] for model in used),
    )
    return LlmUsage(days=days, by_model=[LlmModelUsage.model_validate(model) for model in used], total=total)


@status_router.get(
    "/status", response_model=AgentStatus, summary="Whether the assistant is available, and why not"
)
def agent_status(user: CurrentUser) -> AgentStatus:
    """The chat panel opens only when agents are on and an endpoint is configured."""
    enabled = install_enabled()
    found = providers.available(_ctx(user)) if enabled else []
    return AgentStatus(
        agents_enabled=enabled,
        configured=bool(found),
        chat_available=enabled and bool(found),
        providers=[_shown(p) for p in found],
        is_admin=is_admin(user.id),
        mcp_enabled=enabled and mcp_setup.enabled(user.id),
    )


# ----------------------------------------------------------------------- MCP setup
@router.get(
    "/mcp",
    response_model=McpStatus,
    summary="MCP server: installed?, which agents are here, and what can be done from this browser",
)
def mcp_status(request: Request, user: CurrentUser) -> McpStatus:
    installed = mcp_setup.command() is not None
    local = mcp_setup.is_local(request)
    return McpStatus(
        enabled=mcp_setup.enabled(user.id),
        installed=installed,
        version=mcp_setup.version() if installed else None,
        source=mcp_setup.source(),
        local=local,
        can_install_server=local and is_admin(user.id),
        can_configure_clients=local and installed,
        server_url=public_url(request),
        clients=mcp_setup.clients(public_url(request)) if installed else [],
        connected=[
            t.public()
            for t in tokens.of_user(user.id, "pat")
            if (t.client_id or "").startswith("mcp:") and t.revoked_at is None
        ],
    )


@router.put("/mcp", response_model=McpSwitched, summary="Turn MCP access on or off for yourself")
def mcp_switch(body: McpSwitch, browser: BrowserSession) -> McpSwitched:
    """A browser session only: a token, MCP's own included, must not switch MCP access."""
    user, _ = browser
    mcp_setup.set_enabled(user.id, body.enabled)
    return McpSwitched(enabled=body.enabled)


@router.post(
    "/mcp/server",
    response_model=McpInstalled,
    summary="Install visiofirm-mcp on this machine (administrators, from this machine)",
)
def mcp_install_server(request: Request, user: CurrentUser) -> McpInstalled:
    require_admin(user.id)
    mcp_setup.require_local(request)
    return mcp_setup.install_server()


@router.post(
    "/mcp/clients",
    response_model=list[McpConnected],
    summary="Register visiofirm-mcp with agents installed on this machine",
)
def mcp_connect(body: McpConnect, request: Request, browser: BrowserSession) -> list[McpConnected]:
    user, _ = browser
    mcp_setup.require_local(request)
    if not mcp_setup.enabled(user.id):
        raise ValidationFailed("Turn MCP on first")
    return mcp_setup.connect(user.id, public_url(request), body.clients, body.project)


@router.delete(
    "/mcp/clients/{client_id}",
    response_model=McpDisconnected,
    summary="Remove visiofirm-mcp from an agent and revoke its token",
)
def mcp_disconnect(client_id: str, request: Request, user: WritingUser) -> McpDisconnected:
    mcp_setup.require_local(request)
    return mcp_setup.disconnect(user.id, client_id)


@router.post(
    "/mcp/snippets",
    response_model=McpSnippetsOut,
    summary="Configuration to paste into each agent, with a new token filled in",
)
def mcp_snippets(body: McpSnippets, request: Request, browser: BrowserSession) -> McpSnippetsOut:
    user, _ = browser
    if not mcp_setup.enabled(user.id):
        raise ValidationFailed("Turn MCP on first")
    raw, token = tokens.create(user.id, body.token_name or "MCP", client_id="mcp:manual")
    url = public_url(request)
    return McpSnippetsOut(
        token=raw,
        token_id=token.id,
        # Without the server installed here, still the universal stdio form.
        clients=mcp_setup.clients(url, raw, body.project, body.remote_url) or [_any_client(url, raw)],
        install=f"{shlex.join(mcp_setup.uvx_argv())} --version   "
        f"# needs uv; or: pip install {shlex.quote(mcp_setup.source())}",
    )


def _any_client(url: str, token: str) -> McpClientOut:
    server = {
        "command": "uvx",
        "args": mcp_setup.uvx_argv()[1:],
        "env": {"VISIOFIRM_URL": url, "VISIOFIRM_API_KEY": token},
    }
    snippet = json.dumps({"mcpServers": {"visiofirm": server}}, indent=2)
    return McpClientOut(id="any", name="Any MCP client", kind="terminal", detected=False, snippet=snippet)
