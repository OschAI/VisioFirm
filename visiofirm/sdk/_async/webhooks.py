"""Webhook subscriptions and their delivery log: ``project.webhooks`` and ``client.org_webhooks(...)``."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue

from visiofirm.schemas.webhooks import (
    WebhookCreated,
    WebhookDelivery,
    WebhookEvents,
    WebhookOut,
    WebhookUpdate,
)
from visiofirm.sdk._http import Json
from visiofirm.sdk.models import many, one

if TYPE_CHECKING:
    from visiofirm.sdk._async.client import AsyncClient


class AsyncWebhooks:
    """The webhook subscriptions of a project (``project.webhooks``) or of a workspace
    (``client.org_webhooks("field-lab")``), and their delivery log.

    ``create`` and ``rotate_secret`` return the signing secret once; the other methods read or
    change subscriptions, send a test delivery, redeliver a past one, and list the log.
    """

    def __init__(self, client: AsyncClient, scope: Mapping[Literal["project", "org"], str]) -> None:
        self.client = client
        self._scope = {str(key): name for key, name in scope.items()}

    async def events(self) -> list[str]:
        """Every documented event name a subscription may subscribe to."""
        found = one(WebhookEvents, await self.client._call("GET", "/webhooks/events"))
        return found.events

    async def get(self, webhook_id: int) -> WebhookOut:
        return one(
            WebhookOut, await self.client._call("GET", "/webhooks/{webhook_id}", {"webhook_id": webhook_id})
        )

    async def create(
        self,
        url: str,
        *,
        events: Iterable[str] = ("*",),
        name: str = "",
        enabled: bool = True,
    ) -> WebhookCreated:
        """Subscribe ``url``; the answer carries its signing ``secret`` once."""
        body: dict[str, Json] = {
            "url": url,
            "events": list(events),
            "name": name,
            "enabled": enabled,
            **self._scope,
        }
        return one(WebhookCreated, await self.client._call("POST", "/webhooks", json=body))

    async def update(
        self,
        webhook_id: int,
        *,
        url: str | None = None,
        events: Iterable[str] | None = None,
        name: str | None = None,
        enabled: bool | None = None,
    ) -> WebhookOut:
        body: dict[str, JsonValue] = {}
        if url is not None:
            body["url"] = url
        if events is not None:
            body["events"] = list(events)
        if name is not None:
            body["name"] = name
        if enabled is not None:
            body["enabled"] = enabled
        validated = WebhookUpdate.model_validate(body).model_dump(mode="json", exclude_unset=True)
        return one(
            WebhookOut,
            await self.client._call(
                "PATCH", "/webhooks/{webhook_id}", {"webhook_id": webhook_id}, json=validated
            ),
        )

    async def rotate_secret(self, webhook_id: int) -> WebhookCreated:
        """Replace a lost or leaked signing secret; the answer carries the new one once."""
        return one(
            WebhookCreated,
            await self.client._call("POST", "/webhooks/{webhook_id}/secret", {"webhook_id": webhook_id}),
        )

    async def delete(self, webhook_id: int) -> None:
        await self.client._call("DELETE", "/webhooks/{webhook_id}", {"webhook_id": webhook_id})

    async def deliveries(
        self,
        webhook_id: int | None = None,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[WebhookDelivery]:
        """The delivery log of one subscription, or of all of them when ``webhook_id`` is omitted."""
        params = {"status": status, "limit": limit}
        if webhook_id is None:
            found = await self.client._call("GET", "/deliveries", params={**self._scope, **params})
        else:
            found = await self.client._call(
                "GET",
                "/webhooks/{webhook_id}/deliveries",
                {"webhook_id": webhook_id},
                params=params,
            )
        return many(WebhookDelivery, found)

    async def test(self, webhook_id: int) -> WebhookDelivery:
        """Send a synthetic ``webhook.test`` event once, synchronously, and return its log row."""
        return one(
            WebhookDelivery,
            await self.client._call("POST", "/webhooks/{webhook_id}/test", {"webhook_id": webhook_id}),
        )

    async def redeliver(self, webhook_id: int, delivery_id: int) -> WebhookDelivery:
        """Deliver a past event again as a new delivery (scheduled; poll ``deliveries`` for the result)."""
        return one(
            WebhookDelivery,
            await self.client._call(
                "POST",
                "/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver",
                {"webhook_id": webhook_id, "delivery_id": delivery_id},
            ),
        )

    async def list(self) -> list[WebhookOut]:
        """Newest first; a workspace's include those of its projects you can see."""
        found = await self.client._call("GET", "/webhooks", params=self._scope)
        return many(WebhookOut, found)
