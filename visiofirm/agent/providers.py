"""LLM endpoints a user may chat through.

Each user adds their own OpenAI-compatible endpoint, its key stored
encrypted. A plugin may add workspace endpoints through
``registry.provider_sources`` and restrict the list.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from visiofirm.accounts import administrators
from visiofirm.agent.llm import Provider, may_be_local
from visiofirm.core import netguard
from visiofirm.core.actor import current
from visiofirm.core.addresses import fits_header, shown
from visiofirm.core.secretbox import open_, seal
from visiofirm.db import llm_endpoints
from visiofirm.db.llm_endpoints import Endpoint
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed
from visiofirm.plugins import registry

if TYPE_CHECKING:
    from visiofirm.agent.tools import ToolContext


def _provider(kept: Endpoint, source: str) -> Provider:
    return Provider(
        id=kept.id,
        name=kept.name,
        base_url=kept.base_url,
        model=kept.model,
        api_key=open_(kept.api_key),
        vision=kept.vision,
        source=source,
        user_id=kept.user_id,
        inside=kept.inside,
    )


def user_providers(user_id: int) -> list[Provider]:
    return [_provider(kept, "user") for kept in llm_endpoints.of_user(user_id)]


def org_providers(org_ids: list[int]) -> list[Provider]:
    return [_provider(kept, "org") for kept in llm_endpoints.of_organisations(org_ids)]


def available(ctx: ToolContext) -> list[Provider]:
    """Every endpoint this user may use: their own plus what plugins offer.

    A plugin source returning ``{"replace": True, ...}`` entries means the
    workspace manages the list and personal endpoints are hidden.
    """
    mine = user_providers(ctx.user.id)
    offered: list[Provider] = []
    managed = False
    for source in registry.provider_sources:
        for item in source(ctx):
            if item.get("managed"):
                managed = True
            if "provider" in item:
                offered.append(item["provider"])
    return offered if managed else mine + offered


def get(ctx: ToolContext, provider_id: int) -> Provider:
    for provider in available(ctx):
        if provider.id == provider_id:
            return provider
    raise NotFound("No such LLM endpoint", provider_id=provider_id)


def check_url(base_url: str, user_id: int | None) -> None:
    """Refuse endpoints that would let the server be used to probe its own network.

    Cloud metadata services and other link-local addresses are refused outright. Loopback
    and private addresses, where a local Ollama or vLLM lives, are for install
    administrators only; on a laptop install that is the first account. Each request
    to the endpoint checks both again.
    """
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValidationFailed("base_url must be an http:// or https:// address", base_url=shown(base_url))
    if netguard.refused(base_url):
        raise ValidationFailed("That address cannot be used as an LLM endpoint", base_url=shown(base_url))
    # One that does not resolve is nothing to reach yet: the request will fail on its own.
    addresses = netguard.addresses_of(netguard.host_of(base_url))
    if any(map(netguard.is_local, addresses)) and not may_be_local(user_id):
        raise AuthorizationFailed(
            "Only an install administrator can add an endpoint on a local or private address",
            base_url=base_url,
        )


def _sealed(api_key: str | None) -> str | None:
    """The key as it is stored, without the line end that a copied one may bring; None for a blank one."""
    key = (api_key or "").strip()
    if not fits_header(key):
        raise ValidationFailed("The API key has a character that no key has: copy it again", field="api_key")
    return seal(key) if key else None


def _inside(base_url: str, user_id: int | None) -> bool:
    """Whether the endpoint may lead to the server's own network from now on.

    A workspace's is judged by who saves it.
    """
    saver = user_id if user_id is not None else current().user_id
    return administrators.may_lead_inside(base_url) and may_be_local(saver)


def create(
    user_id: int | None,
    *,
    name: str,
    base_url: str,
    model: str,
    api_key: str | None,
    vision: bool,
    org_id: int | None = None,
) -> int:
    check_url(base_url, user_id)
    return llm_endpoints.add(
        user_id=user_id,
        org_id=org_id,
        name=name,
        base_url=base_url.rstrip("/"),
        inside=_inside(base_url, user_id),
        model=model,
        api_key=_sealed(api_key),
        vision=vision,
    )


def change(provider_id: int, owner: dict[str, int], **values: str | bool | None) -> None:
    """Change an endpoint that ``owner`` (``{"user_id": ...}`` or ``{"org_id": ...}``) holds."""
    if "api_key" in values:
        values["api_key"] = _sealed(str(values["api_key"] or ""))
    if isinstance(base_url := values.get("base_url"), str):
        check_url(base_url, owner.get("user_id"))
        values |= {"base_url": base_url.rstrip("/"), "inside": _inside(base_url, owner.get("user_id"))}
    llm_endpoints.change(provider_id, owner, values)


def remove(provider_id: int, owner: dict[str, int]) -> None:
    llm_endpoints.remove(provider_id, owner)
