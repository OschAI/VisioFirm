"""Where a delivery goes: to the address that was checked, and to no other the receiver or its name points to."""

from __future__ import annotations

import httpx
import pytest

from tests import test_checked_addresses, webhooking
from tests.webhooking import (
    METADATA,
    Receiver,
    new_hook,
    new_project,
)
from visiofirm.db.engine import transaction
from visiofirm.db.tables import webhook as webhook_table
from visiofirm.errors import ValidationFailed
from visiofirm.services.webhooks import endpoints, queueing

pytestmark = pytest.mark.slow
install, receiver, names = webhooking.install, webhooking.receiver, webhooking.names


lookups = test_checked_addresses.names
OUTSIDE = "8.8.8.8"  # no request leaves these tests


@pytest.fixture
def connected(monkeypatch) -> list[str]:
    """The addresses that would have been connected to; each answers 200."""
    found: list[str] = []

    async def answer(self, request: httpx.Request) -> httpx.Response:
        found.append(request.url.host)
        return httpx.Response(200, stream=httpx.ByteStream(b"ok"))

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    return found


def _tested(client, webhook_id: int) -> dict:
    sent = client.post(f"/webhooks/{webhook_id}/test")
    assert sent.status_code == 200, sent.text
    return sent.json()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_not_followed(install, receiver, status):
    client = install["client"]
    elsewhere = Receiver()
    try:
        receiver.location = elsewhere.url
        receiver.default_status = status
        hook = new_hook(client, new_project(client), receiver.url)
        sent = _tested(client, hook["id"])
        assert (sent["status"], sent["response_status"], sent["error"]) == (
            "failed",
            status,
            f"HTTP {status}",
        )
        assert len(receiver.requests) == 1 and elsewhere.requests == []
    finally:
        elsewhere.close()


@pytest.mark.parametrize("refused", ["169.254.169.254", "fd00:ec2::254", "0.0.0.0"])
def test_a_name_that_moves_after_the_check_is_connected_to_where_it_was_checked(
    install, lookups, connected, refused
):
    client = install["client"]
    lookups.answers["moving.test"] = [[OUTSIDE]]
    hook = new_hook(client, new_project(client), "https://moving.test/cb")
    lookups.answers["moving.test"], lookups.lookups = [[OUTSIDE], [refused]], []
    assert _tested(client, hook["id"])["status"] == "success"
    assert connected == [OUTSIDE] and lookups.lookups == ["moving.test"]

    # From now on it leads to a refused address, and nothing is sent.
    sent = _tested(client, hook["id"])
    assert (sent["status"], sent["attempts"]) == ("failed", 0) and "disallowed" in sent["error"]
    assert connected == [OUTSIDE]


@pytest.mark.parametrize("private", ["10.0.0.7", "192.168.1.10", "127.0.0.1", "fd12::1"])
def test_a_name_that_moves_into_a_private_network_is_not_called(install, lookups, connected, private):
    client = install["client"]
    lookups.answers["moving.test"] = [[OUTSIDE]]
    hook = new_hook(client, new_project(client), "http://moving.test/cb")
    lookups.answers["moving.test"] = [[private]]
    sent = _tested(client, hook["id"])
    assert (sent["status"], sent["attempts"]) == ("failed", 0) and "disallowed" in sent["error"]
    assert connected == []


def test_url_validation_allows_local_and_refuses_dangerous_targets(names):
    assert endpoints.validate_url("http://127.0.0.1:9000/hook") == "http://127.0.0.1:9000/hook"
    assert endpoints.validate_url("https://example.com/cb") == "https://example.com/cb"
    assert endpoints.validate_url("http://192.168.1.10:8080/x") == "http://192.168.1.10:8080/x"
    for bad in (
        "ftp://example.com/x",
        "file:///etc/passwd",
        "https://user:pass@example.com/x",
        "http://[::1]:99999/x",
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/computeMetadata/v1",
        "http://0.0.0.0/x",
        "http://[::1/x",
        "https://[nowhere]/x",
        "http://example.com/a b",
        "",
    ):
        with pytest.raises(ValidationFailed):
            endpoints.validate_url(bad)


@pytest.mark.parametrize("host", [*METADATA, "rebound.test", "six.test", "0.0.0.0", "0", "224.0.0.1"])
def test_metadata_addresses_are_refused_however_they_are_spelled(names, host):
    with pytest.raises(ValidationFailed):
        endpoints.validate_url(f"http://{host}/latest/meta-data")


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "[::1]", "192.168.1.10", "inside.test", "new.test"]
)
def test_local_and_unknown_receivers_stay_allowed(names, host):
    names["localhost"] = "::1"
    assert endpoints.validate_url(f"http://{host}:9000/hook") == f"http://{host}:9000/hook"


def test_metadata_addresses_are_refused_at_create_update_and_send(install, names, monkeypatch):
    sent: list[str] = []

    async def record(self, request):
        sent.append(str(request.url))
        raise httpx.ConnectError("no request leaves this test")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", record)
    client = install["client"]
    folder = new_project(client)
    where = {"events": ["annotations.saved"], "project": folder}
    hook = client.post("/webhooks", json={"url": "http://inside.test/cb", **where}).json()
    agent = {"project": folder, "url": "http://0xa9fea9fe/"}
    for url in ("http://2852039166/", "http://[fd00:ec2::254]/", "http://rebound.test/"):
        assert client.post("/webhooks", json={"url": url, **where}).status_code == 400
        assert client.patch(f"/webhooks/{hook['id']}", json={"url": url}).status_code == 400
        for confirm in (False, True):
            body = {"arguments": {**agent, "url": url, "confirm": confirm}}
            assert client.post("/agent/tools/create_webhook", json=body).json()["isError"]
        llm = {"name": "x", "base_url": url, "model": "m"}
        assert client.post("/agent/providers", json=llm).status_code == 400
    # The name moves after the webhook was made, and a row from before this check is refused as well.
    names["inside.test"] = "fd00:ec2::254"
    for stored in ("http://inside.test/cb", "http://0251.0376.0251.0376/"):
        with transaction() as conn:
            conn.execute(webhook_table.update().where(webhook_table.c.id == hook["id"]).values(url=stored))
        delivery = queueing.send_test(hook["id"])
        assert delivery.status == "failed" and "disallowed" in (delivery.error or "")
    assert sent == []


def test_delivery_refuses_a_link_local_target_before_posting(install, names):
    from sqlalchemy import update

    from visiofirm.db.tables import webhook as webhook_table

    client = install["client"]
    folder = new_project(client)
    hook = client.post(
        "/webhooks",
        json={"url": "https://receiver.example/cb", "events": ["annotations.saved"], "project": folder},
    ).json()
    with transaction() as conn:
        conn.execute(
            update(webhook_table)
            .where(webhook_table.c.id == hook["id"])
            .values(url="http://169.254.169.254/x")
        )
    delivery = queueing.send_test(hook["id"])
    assert delivery.status == "failed" and "disallowed" in (delivery.error or "")
    assert delivery.response_status is None
