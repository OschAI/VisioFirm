"""LLM endpoints a user may chat through.

Each user adds their own OpenAI-compatible endpoint, its key stored
encrypted. A plugin may add organisation endpoints through
``registry.provider_sources`` and restrict the list.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from sqlalchemy import ColumnElement, Row, delete, insert, select, update

from visiofirm.agent.llm import Provider
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import llm_provider
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed
from visiofirm.secretbox import open_, seal

if TYPE_CHECKING:
    from visiofirm.agent.tools import ToolContext


def _provider(row: Row[Any], source: str) -> Provider:
    return Provider(
        id=row.id,
        name=row.name,
        base_url=row.base_url,
        model=row.model,
        api_key=open_(row.api_key),
        vision=bool(row.vision),
        source=source,
    )


def user_providers(user_id: int) -> list[Provider]:
    with connection() as conn:
        rows = conn.execute(
            select(llm_provider).where(llm_provider.c.user_id == user_id).order_by(llm_provider.c.id)
        ).all()
    return [_provider(r, "user") for r in rows]


def org_providers(org_ids: list[int]) -> list[Provider]:
    if not org_ids:
        return []
    with connection() as conn:
        rows = conn.execute(
            select(llm_provider).where(llm_provider.c.org_id.in_(org_ids)).order_by(llm_provider.c.id)
        ).all()
    return [_provider(r, "org") for r in rows]


def available(ctx: ToolContext) -> list[Provider]:
    """Every endpoint this user may use: their own plus what plugins offer.

    A plugin source returning ``{"replace": True, ...}`` entries means the
    organisation manages the list and personal endpoints are hidden.
    """
    from visiofirm.plugins import registry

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

    Link-local addresses (cloud metadata services) are refused outright. Loopback
    and private addresses, where a local Ollama or vLLM lives, are for install
    administrators only; on a laptop install that is the first account.
    """
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValidationFailed("base_url must be an http:// or https:// address", base_url=base_url)
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return  # unresolvable: nothing to reach yet, and the request will fail on its own
    addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in found]
    if any(a.is_link_local or a.is_multicast or a.is_unspecified for a in addresses):
        raise ValidationFailed("That address cannot be used as an LLM endpoint", base_url=base_url)
    if any(a.is_private or a.is_loopback for a in addresses) and user_id is not None:
        from visiofirm.admin import is_admin

        if not is_admin(user_id):
            raise AuthorizationFailed(
                "Only an install administrator can add an endpoint on a local or private address",
                base_url=base_url,
            )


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
    with transaction() as conn:
        return conn.execute(
            insert(llm_provider).values(
                user_id=user_id,
                org_id=org_id,
                name=name,
                base_url=base_url.rstrip("/"),
                model=model,
                api_key=seal(api_key),
                vision=vision,
            )
        ).inserted_primary_key[0]


def _owned(provider_id: int, owner: dict[str, int]) -> list[ColumnElement[bool]]:
    """The endpoint, if ``owner`` (``{"user_id": ...}`` or ``{"org_id": ...}``) holds it."""
    return [llm_provider.c.id == provider_id, *(llm_provider.c[k] == v for k, v in owner.items())]


def change(provider_id: int, owner: dict[str, int], **values: str | bool | None) -> None:
    if "api_key" in values:
        values["api_key"] = seal(values["api_key"]) if values["api_key"] else None
    if isinstance(values.get("base_url"), str):
        check_url(values["base_url"], owner.get("user_id"))
        values["base_url"] = values["base_url"].rstrip("/")
    with transaction() as conn:
        if (
            conn.execute(update(llm_provider).where(*_owned(provider_id, owner)).values(**values)).rowcount
            == 0
        ):
            raise NotFound("No such LLM endpoint", provider_id=provider_id)


def remove(provider_id: int, owner: dict[str, int]) -> None:
    with transaction() as conn:
        if conn.execute(delete(llm_provider).where(*_owned(provider_id, owner))).rowcount == 0:
            raise NotFound("No such LLM endpoint", provider_id=provider_id)
