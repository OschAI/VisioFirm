"""A minimal client for OpenAI-compatible chat completion endpoints.

Ollama, vLLM, LM Studio, llama.cpp's server, OpenRouter, OpenAI and
Anthropic's OpenAI-compatible endpoint all accept the same request: messages,
a ``tools`` list of JSON-schema functions, and they answer with
``tool_calls``. No SDK: one POST with httpx keeps the dependency surface flat.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm.accounts import administrators
from visiofirm.agent.chat_completions import (
    ChatAnswer,
    ChatMessage,
    ChatRequest,
    Choice,
    ModelList,
    ToolOffered,
    read_json,
)
from visiofirm.core import netguard
from visiofirm.core.addresses import fits_header
from visiofirm.core.fields import is_nested_over, json_fault, readable_text
from visiofirm.db.agent_sessions import Call
from visiofirm.errors import EndpointFailed

logger = logging.getLogger(__name__)

UNREADABLE = "_unparsed"  # holds the text of arguments that could not be read
LEVELS = 60  # of lists and objects in each other; stored conversations hold a few more


class PublicProvider(TypedDict):
    """An endpoint as anyone who may use it sees it: whether it has a key, never the key."""

    id: int | None
    name: str
    base_url: str
    model: str
    vision: bool
    source: str
    is_local: bool
    has_key: bool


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
    inside: bool | None = None  # may lead to the server's own network, as it did when it was saved

    @property
    def is_local(self) -> bool:
        """Served from this machine or a private network: data stays in-house.

        A local gateway can still forward to the cloud: Ollama's ``:cloud``
        models (and ``-cloud`` variants) run on ollama.com, so they are not local
        whatever the address says.
        """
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

    def public(self) -> PublicProvider:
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
    tool_calls: list[Call] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _headers(provider: Provider) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if provider.api_key:
        if not fits_header(provider.api_key):  # stored before keys were checked
            raise EndpointFailed(
                "The endpoint's API key has a character that cannot be sent: enter the key again",
                provider=provider.name,
            )
        headers["Authorization"] = f"Bearer {provider.api_key}"
    return headers


def may_be_local(user_id: int | None) -> bool:
    """Whether the endpoints of this user (None: a workspace's) may be on this machine or a private network."""
    return user_id is None or administrators.is_admin(user_id)


def _request(
    provider: Provider, method: str, path: str, *, timeout: float, body: ChatRequest | None = None
) -> httpx.Response:
    url = provider.base_url.rstrip("/") + path
    local = provider.inside is not False and may_be_local(provider.user_id)
    with netguard.client(url, local=local, timeout=timeout) as client:
        return client.request(method, url, json=body, headers=_headers(provider))


def _upstream_message(response: httpx.Response) -> str:
    """The endpoint's own error text, which says what to fix (key, model name, quota)."""
    try:
        body: JsonValue = response.json()
    except ValueError:
        return response.reason_phrase  # not an LLM API's JSON error: don't relay arbitrary pages
    if not isinstance(body, dict):
        return str(body)[:300]
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error)[:300]
    return str(error or body.get("message") or body.get("detail") or body)[:300]


def _answer(
    provider: Provider, method: str, path: str, *, timeout: float, body: ChatRequest | None = None
) -> httpx.Response:
    """What the endpoint answers, or :class:`EndpointFailed` with the reason in words."""
    try:
        response = _request(provider, method, path, timeout=timeout, body=body)
    except httpx.TimeoutException as exc:
        raise EndpointFailed(
            f"The language model did not answer within {timeout:.0f} seconds", provider=provider.name
        ) from exc
    except httpx.HTTPError as exc:
        raise EndpointFailed(f"Could not reach the language model: {exc}", provider=provider.name) from exc
    if response.status_code >= 400:
        raise EndpointFailed(
            f"The language model answered {response.status_code}: {_upstream_message(response)}",
            provider=provider.name,
            status=response.status_code,
        )
    return response


def complete(
    provider: Provider, messages: list[ChatMessage], tools: list[ToolOffered] | None = None
) -> Completion:
    body = ChatRequest(model=provider.model, messages=messages)
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    response = _answer(provider, "POST", "/chat/completions", body=body, timeout=provider.timeout)
    try:
        answer = ChatAnswer.model_validate(read_json(response.content))
    except ValueError as exc:
        raise EndpointFailed("Unexpected response from the language model", body=response.text[:500]) from exc
    choice = answer.choices[0]
    reply = choice.message
    return Completion(
        content=reply.content or "",
        tool_calls=_calls(choice, messages),
        prompt_tokens=answer.usage.prompt_tokens,
        completion_tokens=answer.usage.completion_tokens,
    )


def _calls(choice: Choice, messages: list[ChatMessage]) -> list[Call]:
    """The calls of a reply, each with an id of its own.

    Replies and approvals name a call by its id, and some endpoints give none or repeat them.
    """
    taken = {made["id"] for sent in messages for made in sent.get("tool_calls", [])}
    calls = []
    for call in choice.message.tool_calls:
        call_id = call.id
        if not call_id or call_id in taken:
            call_id = f"call_{uuid.uuid4().hex}"
        taken.add(call_id)
        arguments = _arguments(call.function.arguments, choice)
        calls.append(Call(id=call_id, name=call.function.name or "", arguments=arguments))
    return calls


def _arguments(given: object, choice: Choice) -> dict[str, JsonValue]:
    """The arguments of a call; under :data:`UNREADABLE` what is no JSON object, or holds what cannot be stored.

    Nothing is mended here: a call without the arguments that got lost is another call. So nothing of an answer that
    was cut is read, and no text at all stands for no arguments only where the endpoint says that the answer is whole.
    """
    text = readable_text(given) if isinstance(given, str) else ""
    if choice.is_cut:
        return {UNREADABLE: text}
    if given is None or (isinstance(given, str) and not given.strip()):
        return {} if choice.is_whole else {UNREADABLE: ""}
    read = given
    if isinstance(given, str):
        try:
            read = json.loads(given)
        except (ValueError, RecursionError):
            return {UNREADABLE: text}
    if not isinstance(read, dict) or is_nested_over(read, LEVELS) or json_fault(read) is not None:
        return {UNREADABLE: text}
    return read


def list_models(provider: Provider) -> list[str]:
    response = _answer(provider, "GET", "/models", timeout=20)
    try:
        served = ModelList.model_validate(read_json(response.content))
    except ValueError as exc:
        raise EndpointFailed("Its list of models cannot be read", provider=provider.name) from exc
    return sorted(model.id for model in served.data if model.id)
