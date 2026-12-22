"""A minimal client for OpenAI-compatible chat completion endpoints.

Ollama, vLLM, LM Studio, llama.cpp's server, OpenRouter, OpenAI and
Anthropic's OpenAI-compatible endpoint all accept the same request: messages,
a ``tools`` list of JSON-schema functions, and they answer with
``tool_calls``. No SDK: one POST with httpx keeps the dependency surface flat.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from visiofirm import admin, netguard
from visiofirm.errors import InferenceFailed

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Provider:
    name: str
    base_url: str
    model: str
    api_key: str | None = None
    vision: bool = True
    id: int | None = None
    source: str = "user"  # user | org
    user_id: int | None = None  # whose endpoint it is; None for an organisation's
    timeout: float = 180.0

    @property
    def is_local(self) -> bool:
        """Served from this machine or a private network: data stays in-house.

        A local gateway can still forward to the cloud: Ollama's ``:cloud``
        models (and ``-cloud`` variants) run on ollama.com, so they are not local
        whatever the address says.
        """
        import ipaddress
        from urllib.parse import urlparse

        model = self.model.lower()
        if model.endswith((":cloud", "-cloud")) or ":cloud-" in model:
            return False
        host = urlparse(self.base_url).hostname or ""
        if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
            return True
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        return address.is_loopback or address.is_private

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "vision": self.vision,
            "source": self.source,
            "is_local": self.is_local,
            "has_key": bool(self.api_key),
        }


@dataclass(slots=True)
class Completion:
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _headers(provider: Provider) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if provider.api_key:
        headers["Authorization"] = f"Bearer {provider.api_key}"
    return headers


def may_be_local(user_id: int | None) -> bool:
    """Whether the endpoints of this user (None: an organisation's) may be on this machine or a private network."""
    return user_id is None or admin.is_admin(user_id)


def _request(
    provider: Provider, method: str, path: str, *, timeout: float, json: dict[str, Any] | None = None
) -> httpx.Response:
    url = provider.base_url.rstrip("/") + path
    transport = netguard.CheckedTransport(url, local=may_be_local(provider.user_id))
    with httpx.Client(transport=transport, timeout=timeout) as client:
        return client.request(method, url, json=json, headers=_headers(provider))


def _upstream_message(response: httpx.Response) -> str:
    """The endpoint's own error text, which says what to fix (key, model name, quota)."""
    try:
        body = response.json()
    except ValueError:
        return response.reason_phrase  # not an LLM API's JSON error: don't relay arbitrary pages
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error)[:300]
    return str(error or body.get("message") or body.get("detail") or body)[:300]


def complete(
    provider: Provider, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
) -> Completion:
    body: dict[str, Any] = {"model": provider.model, "messages": messages}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    try:
        response = _request(provider, "POST", "/chat/completions", json=body, timeout=provider.timeout)
    except httpx.HTTPError as exc:
        raise InferenceFailed(
            "Could not reach the language model", provider=provider.name, cause=str(exc)
        ) from exc
    if response.status_code >= 400:
        raise InferenceFailed(
            f"The language model answered {response.status_code}: {_upstream_message(response)}",
            provider=provider.name,
            status=response.status_code,
        )
    payload = response.json()
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError) as exc:
        raise InferenceFailed("Unexpected response from the language model", body=str(payload)[:500]) from exc
    calls = []
    # Replies and approvals name a call by its id, and some endpoints give none or repeat them.
    taken = {made["id"] for sent in messages for made in sent.get("tool_calls") or []}
    for call in message.get("tool_calls") or []:
        function = call.get("function", {})
        arguments = function.get("arguments") or "{}"
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError:
                arguments = {"_unparsed": arguments}
        call_id = call.get("id")
        if not call_id or call_id in taken:
            call_id = f"call_{uuid.uuid4().hex}"
        taken.add(call_id)
        calls.append(
            {
                "id": call_id,
                "name": function.get("name", ""),
                "arguments": arguments,
            }
        )
    usage = payload.get("usage") or {}
    return Completion(
        content=message.get("content") or "",
        tool_calls=calls,
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
    )


def list_models(provider: Provider) -> list[str]:
    try:
        response = _request(provider, "GET", "/models", timeout=20)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise InferenceFailed("Could not list models", provider=provider.name, cause=str(exc)) from exc
    return sorted(m.get("id", "") for m in response.json().get("data", []))
