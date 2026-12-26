"""Webhooks: subscriptions, signing, retries, the delivery log, test sends and redeliveries, secrets at rest."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx
import pytest

from tests import webhooking
from tests.webhooking import (
    new_hook,
    new_project,
    wait_delivery,
    wait_for_list,
)
from visiofirm import events
from visiofirm.core import secretbox
from visiofirm.db.engine import connection
from visiofirm.db.tables import webhook as webhook_table
from visiofirm.errors import ValidationFailed
from visiofirm.services.webhooks import attempting, catalogue, queueing, signing

pytestmark = pytest.mark.slow
install, receiver, names = webhooking.install, webhooking.receiver, webhooking.names


def test_event_catalogue_validation_and_matching():
    assert "annotations.saved" in catalogue.EVENTS
    assert {"track.created", "response.updated", "schema.updated", "ocr.completed"} <= set(catalogue.EVENTS)
    assert catalogue.validate_events(["annotations.*", "*"]) == ["annotations.*", "*"]
    with pytest.raises(ValidationFailed):
        catalogue.validate_events([])
    with pytest.raises(ValidationFailed):
        catalogue.validate_events(["not.an.event"])
    with pytest.raises(ValidationFailed):
        catalogue.validate_events(["bad event"])
    assert catalogue.event_matches("annotations.saved", ["annotations.*"])
    assert catalogue.event_matches("annotations.saved", ["*"])
    assert not catalogue.event_matches("agent.tool_called", ["*"])
    assert not catalogue.event_matches("images.added", ["annotations.*"])


def test_signature_is_hmac_sha256_over_the_raw_body():
    body = b'{"event": "annotations.saved"}'
    expected = hmac.new(b"whsec_test", body, hashlib.sha256).hexdigest()
    assert signing.sign_payload("whsec_test", body) == f"sha256={expected}"


def test_crud_secret_once_and_validation(install, names, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = new_project(client)
    created = client.post(
        "/webhooks",
        json={
            "url": "https://receiver.example/cb",
            "events": ["annotations.saved", "comment.*"],
            "name": "Review hook",
            "project": folder,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    secret = body["secret"]
    assert secret.startswith("whsec_") and len(secret) > 30
    webhook_id = body["id"]
    assert body["scope"] == "project" and body["project"] == folder
    assert body["events"] == ["annotations.saved", "comment.*"]

    listed = client.get("/webhooks", params={"project": folder}).json()
    assert len(listed) == 1 and "secret" not in listed[0]
    single = client.get(f"/webhooks/{webhook_id}").json()
    assert single["id"] == webhook_id and "secret" not in single
    assert secret not in json.dumps(listed) and secret not in json.dumps(single)

    # At rest the secret is sealed, not plaintext.
    with connection() as conn:
        stored = conn.execute(webhook_table.select().where(webhook_table.c.id == webhook_id)).mappings().one()
    assert stored["secret"] != secret and secret not in stored["secret"]
    assert secretbox.open_(stored["secret"]) == secret

    updated = client.patch(
        f"/webhooks/{webhook_id}",
        json={
            "enabled": False,
            "events": ["annotations.*"],
            "name": "Renamed",
            "url": "https://r.example/v2",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["enabled"] is False and updated.json()["events"] == ["annotations.*"]
    assert updated.json()["url"] == "https://r.example/v2" and updated.json()["name"] == "Renamed"

    for bad in (
        {"url": "ftp://x.example/a", "project": folder},
        {"url": "https://ok.example/a", "events": ["nope.event"], "project": folder},
        {"url": "https://ok.example/a", "events": [], "project": folder},
        {"url": "https://ok.example/a", "events": ["*"], "project": "no-such-project"},
    ):
        refused = client.post("/webhooks", json=bad)
        assert refused.status_code in (400, 404, 422), (bad, refused.status_code, refused.text)

    assert client.delete(f"/webhooks/{webhook_id}").status_code == 204
    assert client.get(f"/webhooks/{webhook_id}").status_code == 404
    assert client.get("/webhooks", params={"project": folder}).json() == []


def test_events_catalogue_route(install):
    client = install["client"]
    found = client.get("/webhooks/events").json()["events"]
    assert "annotations.saved" in found and "image.assigned" in found and "track.created" in found


def test_send_test_signs_the_payload_and_logs_it(install, receiver):
    client = install["client"]
    folder = new_project(client)
    created = client.post(
        "/webhooks",
        json={"url": receiver.url, "events": ["annotations.saved"], "name": "Test", "project": folder},
    ).json()
    webhook_id, secret = created["id"], created["secret"]
    sent = client.post(f"/webhooks/{webhook_id}/test")
    assert sent.status_code == 200, sent.text
    delivery = sent.json()
    assert delivery["status"] == "success" and delivery["attempts"] == 1
    assert delivery["response_status"] == 200 and delivery["response_excerpt"] == "ok"
    assert delivery["duration_ms"] is not None and delivery["completed_at"] is not None

    assert len(receiver.requests) == 1
    request = receiver.requests[0]
    headers = request["headers"]  # type: ignore[index]
    body = request["body"]  # type: ignore[index]
    assert isinstance(body, bytes)
    assert headers["x-visiofirm-signature"] == signing.sign_payload(secret, body)
    assert headers["x-visiofirm-event"] == "webhook.test"
    assert headers["x-visiofirm-delivery"] == delivery["event_id"]
    assert headers["x-visiofirm-timestamp"].isdigit()
    payload = json.loads(body)
    assert payload["event"] == "webhook.test" and payload["project"] == folder
    assert payload["data"]["message"] == "Test delivery from VisioFirm"

    rows = client.get(f"/webhooks/{webhook_id}/deliveries").json()
    assert [row["id"] for row in rows] == [delivery["id"]]
    assert client.get("/deliveries", params={"webhook_id": webhook_id}).json()[0]["id"] == delivery["id"]
    assert client.get("/webhooks", params={"project": folder}).json()[0]["last_status"] == "200 OK"

    # Redeliver creates a new delivery with the same payload and id, signed again.
    again = client.post(f"/webhooks/{webhook_id}/deliveries/{delivery['id']}/redeliver")
    assert again.status_code == 202, again.text
    new_id = again.json()["id"]
    assert new_id != delivery["id"]
    finished = wait_delivery(client, webhook_id, new_id)
    assert finished["status"] == "success" and finished["event"] == "webhook.test"
    assert finished["event_id"] == delivery["event_id"]
    deadline = time.monotonic() + 5
    while len(receiver.requests) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(receiver.requests) == 2
    assert receiver.requests[1]["body"] == receiver.requests[0]["body"]  # type: ignore[index]
    assert receiver.requests[1]["headers"]["x-visiofirm-signature"] == signing.sign_payload(  # type: ignore[index]
        secret,
        receiver.requests[1]["body"],  # type: ignore[index]
    )


def test_event_dispatch_is_scoped_disabled_quiet_and_delivered_in_background(install, receiver, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    first = new_project(client)
    second = new_project(client)
    first_hook = client.post(
        "/webhooks",
        json={"url": receiver.url, "events": ["annotations.saved"], "project": first},
    ).json()
    second_hook = client.post(
        "/webhooks",
        json={"url": receiver.url, "events": ["annotations.saved"], "project": second},
    ).json()
    disabled = client.post(
        "/webhooks",
        json={"url": receiver.url, "events": ["*"], "project": first, "enabled": False},
    ).json()
    other_events = client.post(
        "/webhooks",
        json={"url": receiver.url, "events": ["images.deleted"], "project": first},
    ).json()

    saved = client.put(
        f"/projects/{first}/images/im0.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [2, 2, 10, 10]}]},
    )
    assert saved.status_code == 200, saved.text
    rows = wait_for_list(client, first_hook["id"], 1)
    assert rows[0]["status"] == "success" and rows[0]["event"] == "annotations.saved"

    deadline = time.monotonic() + 5
    while len(receiver.requests) < 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(receiver.requests) == 1
    payload = json.loads(receiver.requests[0]["body"])  # type: ignore[arg-type]
    assert payload["project"] == first and payload["event"] == "annotations.saved"
    assert payload["target"] is not None
    signature = receiver.requests[0]["headers"]["x-visiofirm-signature"]  # type: ignore[index]
    assert signature == signing.sign_payload(first_hook["secret"], receiver.requests[0]["body"])  # type: ignore[arg-type]

    # The second project's hook, the disabled one and one for other events got nothing.
    assert client.get(f"/webhooks/{second_hook['id']}/deliveries").json() == []
    assert client.get(f"/webhooks/{disabled['id']}/deliveries").json() == []
    assert client.get(f"/webhooks/{other_events['id']}/deliveries").json() == []
    assert len(receiver.requests) == 1


def test_retries_with_backoff_and_permanent_failures(install, receiver, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = new_project(client)
    created = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
    ).json()
    from sqlalchemy import select

    from visiofirm.db.tables import project as project_table

    with connection() as conn:
        project_id = conn.execute(
            select(project_table.c.id).where(project_table.c.folder == folder)
        ).scalar_one()
        org_id = conn.execute(
            select(project_table.c.org_id).where(project_table.c.id == project_id)
        ).scalar_one()
    event = events.Event(action="annotations.saved", project_id=project_id, org_id=org_id, target="1")

    def delivered() -> dict:
        (delivery_id,) = queueing.on_event(event)
        return wait_delivery(client, created["id"], delivery_id)

    # 500, 500, then 200: three attempts, then success.
    receiver.statuses = [500, 500, 200]
    delivery = delivered()
    assert delivery["status"] == "success" and delivery["attempts"] == 3
    assert delivery["response_status"] == 200 and delivery["error"] is None
    assert len(receiver.requests) == 3
    assert len({request["headers"]["x-visiofirm-delivery"] for request in receiver.requests}) == 1  # type: ignore[index]

    # A 4xx is permanent: one attempt, status failed, error kept.
    receiver.statuses = [404]
    delivery = delivered()
    assert delivery["status"] == "failed" and delivery["attempts"] == 1 and delivery["response_status"] == 404
    assert delivery["error"] == "HTTP 404"

    # Excerpts are truncated and latency recorded.
    receiver.bodies = ["x" * 200_000]
    delivery = delivered()
    assert delivery["status"] == "success" and len(delivery["response_excerpt"]) == 1000
    assert delivery["duration_ms"] >= 0

    # A finished delivery is never posted again.
    assert attempting.claim(delivery["id"]) is None

    # A transport error retries to the attempt limit and keeps the error.
    calls: list[str] = []

    def broken(url, **kwargs):
        calls.append(url)
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(attempting, "post", broken)
    delivery = delivered()
    assert delivery["status"] == "failed" and delivery["attempts"] == attempting.MAX_ATTEMPTS
    assert "ConnectError" in delivery["error"] and len(calls) == attempting.MAX_ATTEMPTS


def test_project_lifecycle_events_reach_project_hooks(install, receiver, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = new_project(client)
    hook = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["project.archived"], "project": folder}
    ).json()
    archived = client.post(f"/projects/{folder}/archive")
    assert archived.status_code == 200, archived.text
    rows = wait_for_list(client, hook["id"], 1)
    assert rows[0]["status"] == "success" and rows[0]["event"] == "project.archived"
    deadline = time.monotonic() + 5
    while len(receiver.requests) < 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    payload = json.loads(receiver.requests[0]["body"])  # type: ignore[arg-type]
    assert payload["event"] == "project.archived" and payload["project"] == folder
    assert payload["project_id"] is not None
    assert client.post(f"/projects/{folder}/unarchive").status_code == 200


def test_an_answer_with_a_nul_is_kept_without_it(install, receiver):
    """PostgreSQL keeps none: the answer could not be stored, and the event was sent again and again."""
    client = install["client"]
    hook = new_hook(client, new_project(client), receiver.url)
    receiver.bodies = ["taken\x00 with thanks"]
    sent = client.post(f"/webhooks/{hook['id']}/test")
    assert sent.status_code == 200, sent.text
    assert (sent.json()["status"], sent.json()["response_excerpt"]) == ("success", "taken with thanks")
