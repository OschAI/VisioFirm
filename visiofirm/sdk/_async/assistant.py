"""The in-app assistant from a script: ``client.assistant``."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.schemas.agent import (
    AgentChannel,
    AgentConversation,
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
)
from visiofirm.sdk.models import many, one

if TYPE_CHECKING:
    from visiofirm.sdk._async.client import AsyncClient


class AsyncAssistant:
    """The in-app assistant from a script: ``client.assistant``. Each account has its own
    conversations and LLM endpoints.

        chat = client.assistant
        talk = await chat.start(project="Cars")
        sent = await chat.say(talk.id, "How balanced are the classes?")
        reply = await chat.messages(talk.id, after=sent.seq, wait=30)

    To run the assistant's tools without a model, use :meth:`AsyncClient.call_tool`.
    """

    def __init__(self, client: AsyncClient) -> None:
        self.client = client

    async def status(self) -> AgentStatus:
        """Whether agents are on, an endpoint is set up and MCP is allowed."""
        return one(AgentStatus, await self.client._call("GET", "/agent/status"))

    async def usage(self, *, days: int = 30) -> LlmUsage:
        """Your LLM tokens, per model."""
        return one(LlmUsage, await self.client._call("GET", "/agent/usage", params={"days": days}))

    # ----------------------------------------------------------- conversations
    async def sessions(self) -> list[AgentSession]:
        """Your conversations, latest first, MCP clients' runs included."""
        return many(AgentSession, await self.client._call("GET", "/agent/sessions"))

    async def session(self, session_id: str) -> AgentSession:
        path = {"session_id": session_id}
        return one(AgentSession, await self.client._call("GET", "/agent/sessions/{session_id}", path))

    async def start(
        self,
        *,
        project: str | None = None,
        title: str = "",
        channel: AgentChannel = "chat",
        provider_id: int | None = None,
        ref: str | None = None,
    ) -> AgentSession:
        """Open a conversation, about ``project`` when given."""
        body: dict[str, JsonValue] = {
            "project": project,
            "title": title,
            "channel": channel,
            "provider_id": provider_id,
            "ref": ref,
        }
        return one(AgentSession, await self.client._call("POST", "/agent/sessions", json=body))

    async def delete(self, session_id: str) -> None:
        await self.client._call("DELETE", "/agent/sessions/{session_id}", {"session_id": session_id})

    async def messages(self, session_id: str, *, after: int = 0, wait: float = 0) -> AgentConversation:
        """The messages numbered above ``after``, with the session's state; ``wait`` holds the
        request up to that many seconds (60 at most) for something new while it is working."""
        found = await self.client._call(
            "GET",
            "/agent/sessions/{session_id}/messages",
            {"session_id": session_id},
            params={"after": after, "wait": wait},
            timeout=self.client.timeout + wait,
        )
        return one(AgentConversation, found)

    async def say(
        self, session_id: str, text: str, *, provider_id: int | None = None, upload_id: str | None = None
    ) -> AgentMessageSent:
        """Send a message; the reply arrives in :meth:`messages`. ``upload_id`` attaches files
        staged with :meth:`AsyncClient.upload`."""
        body: dict[str, JsonValue] = {"text": text, "provider_id": provider_id, "upload_id": upload_id}
        return one(
            AgentMessageSent,
            await self.client._call(
                "POST", "/agent/sessions/{session_id}/messages", {"session_id": session_id}, json=body
            ),
        )

    async def decide(
        self, session_id: str, tool_call_id: str, *, approve: bool, provider_id: int | None = None
    ) -> None:
        """Approve or refuse the tool call a conversation waits on."""
        body: dict[str, JsonValue] = {
            "tool_call_id": tool_call_id,
            "approve": approve,
            "provider_id": provider_id,
        }
        await self.client._call(
            "POST", "/agent/sessions/{session_id}/approvals", {"session_id": session_id}, json=body
        )

    async def stop(self, session_id: str) -> bool:
        """Interrupt a working conversation; False when it was not working."""
        path = {"session_id": session_id}
        found = await self.client._call("POST", "/agent/sessions/{session_id}/stop", path)
        return one(AgentStopping, found).stopping

    # --------------------------------------------------------------- endpoints
    async def providers(self) -> list[AgentProvider]:
        """The LLM endpoints you can chat through."""
        return many(AgentProvider, await self.client._call("GET", "/agent/providers"))

    async def add_provider(
        self, name: str, base_url: str, model: str, *, api_key: str | None = None, vision: bool = True
    ) -> AgentProvider:
        """Add an OpenAI-compatible endpoint (Ollama, vLLM, OpenRouter...); its key is stored encrypted."""
        body: dict[str, JsonValue] = {
            "name": name,
            "base_url": base_url,
            "model": model,
            "api_key": api_key,
            "vision": vision,
        }
        return one(AgentProvider, await self.client._call("POST", "/agent/providers", json=body))

    async def update_provider(
        self,
        provider_id: int,
        *,
        name: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        vision: bool | None = None,
    ) -> AgentProvider:
        """Change some of an endpoint; ``api_key=""`` forgets its key."""
        given = {"name": name, "base_url": base_url, "model": model, "api_key": api_key, "vision": vision}
        body: dict[str, JsonValue] = {key: value for key, value in given.items() if value is not None}
        path = {"provider_id": provider_id}
        return one(
            AgentProvider, await self.client._call("PATCH", "/agent/providers/{provider_id}", path, json=body)
        )

    async def delete_provider(self, provider_id: int) -> None:
        await self.client._call("DELETE", "/agent/providers/{provider_id}", {"provider_id": provider_id})

    async def provider_models(self, provider_id: int) -> list[str]:
        """The models the endpoint says it serves."""
        path = {"provider_id": provider_id}
        found = await self.client._call("GET", "/agent/providers/{provider_id}/models", path)
        return [str(model) for model in found] if isinstance(found, list) else []

    async def test_provider(self, provider_id: int) -> AgentProviderTest:
        """Ask the endpoint for one word."""
        path = {"provider_id": provider_id}
        return one(
            AgentProviderTest, await self.client._call("POST", "/agent/providers/{provider_id}/test", path)
        )

    # --------------------------------------------------------------- MCP setup
    async def mcp(self) -> McpStatus:
        """The MCP server: whether it is installed and allowed, and which agents are connected."""
        return one(McpStatus, await self.client._call("GET", "/agent/mcp"))

    async def set_mcp(self, enabled: bool) -> bool:
        """Let your MCP clients in, or shut them out at once; needs :meth:`AsyncClient.sign_in`."""
        return one(
            McpSwitched, await self.client._call("PUT", "/agent/mcp", json={"enabled": enabled})
        ).enabled

    async def install_mcp_server(self) -> McpInstalled:
        """Install visiofirm-mcp beside the server: administrators, from the server's own machine."""
        return one(McpInstalled, await self.client._call("POST", "/agent/mcp/server", timeout=600))

    async def connect_mcp(self, clients: Iterable[str], *, project: str | None = None) -> list[McpConnected]:
        """Register visiofirm-mcp with agents on the server's own machine, each with its own token;
        needs :meth:`AsyncClient.sign_in`."""
        body: dict[str, JsonValue] = {"clients": list(clients), "project": project}
        return many(
            McpConnected, await self.client._call("POST", "/agent/mcp/clients", json=body, timeout=600)
        )

    async def disconnect_mcp(self, client_id: str) -> McpDisconnected:
        """Remove visiofirm-mcp from an agent and revoke its tokens."""
        found = await self.client._call("DELETE", "/agent/mcp/clients/{client_id}", {"client_id": client_id})
        return one(McpDisconnected, found)

    async def mcp_snippets(
        self, *, project: str | None = None, remote_url: str | None = None, token_name: str = "MCP"
    ) -> McpSnippetsOut:
        """What to paste into each agent, with a new access token filled in; needs :meth:`AsyncClient.sign_in`."""
        body: dict[str, JsonValue] = {"project": project, "remote_url": remote_url, "token_name": token_name}
        return one(McpSnippetsOut, await self.client._call("POST", "/agent/mcp/snippets", json=body))
