"""Webhooks: subscriptions, HMAC signing, retries with backoff, the delivery log,
test sends and redeliveries, scoping, secrets at rest, the API, SDK and agent tools."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import numpy as np
import pytest
from PIL import Image

from visiofirm import events, secretbox
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import webhook as webhook_table
from visiofirm.errors import ValidationFailed
from visiofirm.services import webhooks

pytestmark = pytest.mark.slow


# ------------------------------------------------------------------ receiver
class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        receiver: Receiver = self.server.receiver  # type: ignore[attr-defined]
        receiver.requests.append(
            {
                "path": self.path,
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "body": body,
            }
        )
        receiver.answering.wait(timeout=30)
        status = receiver.next_status()
        payload = f"{self.path}\n{self.headers}" if receiver.echo else receiver.next_body()
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(payload.encode())

    def log_message(self, *args: object) -> None:  # noqa: D102
        return


class Receiver:
    """A local HTTP receiver that records deliveries and answers with chosen statuses."""

    def __init__(self) -> None:
        self.requests: list[dict[str, object]] = []
        self.statuses: list[int] = []
        self.bodies: list[str] = []
        self.default_status = 200
        self.default_body = "ok"
        self.answering = threading.Event()  # cleared, the receiver hangs
        self.answering.set()
        self.echo = False  # answer with the request's own path and headers
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.receiver = self  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"

    def next_status(self) -> int:
        return self.statuses.pop(0) if self.statuses else self.default_status

    def next_body(self) -> str:
        return self.bodies.pop(0) if self.bodies else self.default_body

    def close(self) -> None:
        self.answering.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def receiver() -> Receiver:
    found = Receiver()
    yield found
    found.close()


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.zeros((32, 32, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


# ------------------------------------------------------------------ unit service
def test_url_validation_allows_local_and_refuses_dangerous_targets(names):
    assert webhooks.validate_url("http://127.0.0.1:9000/hook") == "http://127.0.0.1:9000/hook"
    assert webhooks.validate_url("https://example.com/cb") == "https://example.com/cb"
    assert webhooks.validate_url("http://192.168.1.10:8080/x") == "http://192.168.1.10:8080/x"
    for bad in (
        "ftp://example.com/x",
        "file:///etc/passwd",
        "https://user:pass@example.com/x",
        "http://[::1]:99999/x",
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/computeMetadata/v1",
        "http://0.0.0.0/x",
        "http://example.com/a b",
        "",
    ):
        with pytest.raises(ValidationFailed):
            webhooks.validate_url(bad)


# Every way to write 169.254.169.254 that a resolver takes, and the clouds' other metadata addresses.
METADATA = (
    "169.254.169.254",
    "169.254.169.254.",
    "2852039166",
    "0xa9fea9fe",
    "0xA9.0xFE.0xA9.0xFE",
    "0251.0376.0251.0376",
    "169.254.43518",
    "\uff11\uff16\uff19.254.169.254",
    "169\u3002254\u3002169\u3002254",
    "[::ffff:169.254.169.254]",
    "[::ffff:a9fe:a9fe]",
    "[2002:a9fe:a9fe::1]",
    "[64:ff9b::a9fe:a9fe]",
    "[fe80::1]",
    "[fd00:ec2::254]",
    "[FD00:0EC2:0:0:0:0:0:254]",
    "[fd20:ce::254]",
    "100.100.100.200",
    "metadata.google.internal",
    "metadata.google.internal.",
    "METADATA.google.internal",
)


@pytest.fixture
def names(monkeypatch) -> dict[str, str]:
    """A resolver that knows only these names; nothing here looks one up, or connects to a refused address."""
    known = {"inside.test": "10.0.0.7", "rebound.test": "169.254.169.254", "six.test": "fd00:ec2::254"}

    def resolve(host, port, *args, **kwargs):
        if host not in known:
            raise OSError("no such name")
        return [(None, None, None, "", (known[host], port or 0))]

    monkeypatch.setattr("visiofirm.netguard.socket.getaddrinfo", resolve)
    return known


@pytest.mark.parametrize("host", [*METADATA, "rebound.test", "six.test", "0.0.0.0", "0", "224.0.0.1"])
def test_metadata_addresses_are_refused_however_they_are_spelled(names, host):
    with pytest.raises(ValidationFailed):
        webhooks.validate_url(f"http://{host}/latest/meta-data")


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "[::1]", "192.168.1.10", "inside.test", "new.test"]
)
def test_local_and_unknown_receivers_stay_allowed(names, host):
    names["localhost"] = "::1"
    assert webhooks.validate_url(f"http://{host}:9000/hook") == f"http://{host}:9000/hook"


def test_metadata_addresses_are_refused_at_create_update_and_send(install, names, monkeypatch):
    sent: list[str] = []

    async def record(self, request):
        sent.append(str(request.url))
        raise httpx.ConnectError("no request leaves this test")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", record)
    client = install["client"]
    folder = _project(client)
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
        delivery = webhooks.send_test(hook["id"])
        assert delivery.status == "failed" and "disallowed" in (delivery.error or "")
    assert sent == []


def test_event_catalogue_validation_and_matching():
    assert "annotations.saved" in webhooks.EVENTS
    assert {"track.created", "response.updated", "schema.updated", "ocr.completed"} <= set(webhooks.EVENTS)
    assert webhooks.validate_events(["annotations.*", "*"]) == ["annotations.*", "*"]
    with pytest.raises(ValidationFailed):
        webhooks.validate_events([])
    with pytest.raises(ValidationFailed):
        webhooks.validate_events(["not.an.event"])
    with pytest.raises(ValidationFailed):
        webhooks.validate_events(["bad event"])
    assert webhooks.event_matches("annotations.saved", ["annotations.*"])
    assert webhooks.event_matches("annotations.saved", ["*"])
    assert not webhooks.event_matches("agent.tool_called", ["*"])
    assert not webhooks.event_matches("images.added", ["annotations.*"])


def test_signature_is_hmac_sha256_over_the_raw_body():
    body = b'{"event": "annotations.saved"}'
    expected = hmac.new(b"whsec_test", body, hashlib.sha256).hexdigest()
    assert webhooks.sign_payload("whsec_test", body) == f"sha256={expected}"


# ------------------------------------------------------------------ API fixture
@pytest.fixture(scope="module")
def install():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    names = [f"whowner{uuid.uuid4().hex[:4]}", f"whother{uuid.uuid4().hex[:4]}"]
    keys = {}
    for name in names:
        create_user("Web", "Hook", name, f"{name}@wh.test", "pw-long-enough", "acme")
        keys[name] = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app()) as client:
        client.headers["Authorization"] = f"Bearer {keys[names[0]]}"
        client.base_url = str(client.base_url) + "/api/v1"
        yield {"client": client, "owner": names[0], "other": names[1], "other_key": keys[names[1]]}


def _project(client, prefix: str = "WH", *, org: str | None = None) -> str:
    name = f"{prefix}{uuid.uuid4().hex[:8]}"
    body: dict[str, object] = {"name": name, "setup_type": "Bounding Box", "classes": ["car"]}
    if org is not None:
        body["org"] = org
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    uploaded = client.post(f"/projects/{folder}/images", files=[("files", ("im0.png", _png(), "image/png"))])
    assert uploaded.status_code == 201 and uploaded.json()["added"] == 1, uploaded.text
    return folder


def _wait_delivery(client, webhook_id: int, delivery_id: int, *, timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = client.get(f"/webhooks/{webhook_id}/deliveries").json()
        found = next((row for row in rows if row["id"] == delivery_id), None)
        if found is not None and found["status"] != "pending":
            return found
        time.sleep(0.05)
    raise AssertionError(f"delivery {delivery_id} did not finish")


def _wait_for_list(client, webhook_id: int, count: int, *, timeout: float = 8.0) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = client.get(f"/webhooks/{webhook_id}/deliveries").json()
        if len(rows) >= count and all(row["status"] != "pending" for row in rows[:count]):
            return rows
        time.sleep(0.05)
    raise AssertionError(f"expected {count} finished deliveries")


def test_crud_secret_once_and_validation(install, names, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = _project(client)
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
    folder = _project(client)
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
    assert headers["x-visiofirm-signature"] == webhooks.sign_payload(secret, body)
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
    finished = _wait_delivery(client, webhook_id, new_id)
    assert finished["status"] == "success" and finished["event"] == "webhook.test"
    assert finished["event_id"] == delivery["event_id"]
    deadline = time.monotonic() + 5
    while len(receiver.requests) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(receiver.requests) == 2
    assert receiver.requests[1]["body"] == receiver.requests[0]["body"]  # type: ignore[index]
    assert receiver.requests[1]["headers"]["x-visiofirm-signature"] == webhooks.sign_payload(  # type: ignore[index]
        secret,
        receiver.requests[1]["body"],  # type: ignore[index]
    )


def test_event_dispatch_is_scoped_disabled_quiet_and_delivered_in_background(install, receiver, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    first = _project(client)
    second = _project(client)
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
    rows = _wait_for_list(client, first_hook["id"], 1)
    assert rows[0]["status"] == "success" and rows[0]["event"] == "annotations.saved"

    deadline = time.monotonic() + 5
    while len(receiver.requests) < 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(receiver.requests) == 1
    payload = json.loads(receiver.requests[0]["body"])  # type: ignore[arg-type]
    assert payload["project"] == first and payload["event"] == "annotations.saved"
    assert payload["target"] is not None
    signature = receiver.requests[0]["headers"]["x-visiofirm-signature"]  # type: ignore[index]
    assert signature == webhooks.sign_payload(first_hook["secret"], receiver.requests[0]["body"])  # type: ignore[arg-type]

    # The second project's hook, the disabled one and one for other events got nothing.
    time.sleep(0.3)
    assert client.get(f"/webhooks/{second_hook['id']}/deliveries").json() == []
    assert client.get(f"/webhooks/{disabled['id']}/deliveries").json() == []
    assert client.get(f"/webhooks/{other_events['id']}/deliveries").json() == []
    assert len(receiver.requests) == 1


def test_retries_with_backoff_and_permanent_failures(install, receiver, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = _project(client)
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
        (delivery_id,) = webhooks.handle_event(event)
        return _wait_delivery(client, created["id"], delivery_id)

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
    assert webhooks._claim(delivery["id"]) is None

    # A transport error retries to the attempt limit and keeps the error.
    calls: list[str] = []

    def broken(url, **kwargs):
        calls.append(url)
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(webhooks, "_post", broken)
    delivery = delivered()
    assert delivery["status"] == "failed" and delivery["attempts"] == webhooks.MAX_ATTEMPTS
    assert "ConnectError" in delivery["error"] and len(calls) == webhooks.MAX_ATTEMPTS


def test_delivery_refuses_a_link_local_target_before_posting(install, names):
    from sqlalchemy import update

    from visiofirm.db.tables import webhook as webhook_table

    client = install["client"]
    folder = _project(client)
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
    delivery = webhooks.send_test(hook["id"])
    assert delivery.status == "failed" and "disallowed" in (delivery.error or "")
    assert delivery.response_status is None


def test_org_scope_and_authorization(install, receiver):
    client = install["client"]
    accounts_user = install["owner"]
    made_org = client.post("/orgs", json={"name": f"Webhook Lab {uuid.uuid4().hex[:6]}"})
    assert made_org.status_code == 201, made_org.text
    org_slug = made_org.json()["slug"]
    folder = _project(client, org=org_slug)
    from visiofirm.db.accounts import Role, get_account_store
    from visiofirm.models.user import get_user_by_username

    store = get_account_store()
    record = store.project_record(folder)
    assert record is not None
    org = store.organisation(record.org_id)
    assert org.slug == org_slug

    # Org-scoped subscription requires an owner (the owner here is the creator).
    made = client.post("/webhooks", json={"url": receiver.url, "events": ["*"], "org": org.slug})
    assert made.status_code == 201, made.text
    org_hook = made.json()
    assert org_hook["scope"] == "org" and org_hook["project"] is None

    # An outsider sees nothing of this project or organisation.
    owner_auth = client.headers["Authorization"]
    try:
        client.headers["Authorization"] = f"Bearer {install['other_key']}"
        assert client.get("/webhooks", params={"project": folder}).status_code == 404
        assert client.post("/webhooks", json={"url": receiver.url, "project": folder}).status_code == 404
        assert client.get(f"/webhooks/{org_hook['id']}").status_code == 404
        assert client.post("/webhooks", json={"url": receiver.url, "org": org.slug}).status_code == 404

        # A viewer in the organisation can read the project's hooks but not change them.
        viewer = f"whviewer{uuid.uuid4().hex[:4]}"
        from visiofirm.models.user import create_user, generate_api_key

        create_user("Web", "Viewer", viewer, f"{viewer}@wh.test", "pw-long-enough", "acme")
        store.add_member(org.org_id, get_user_by_username(viewer).id, Role.VIEWER)
        viewer_key = generate_api_key(get_user_by_username(viewer).id)
        client.headers["Authorization"] = owner_auth
        project_hook = client.post(
            "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
        ).json()
        client.headers["Authorization"] = f"Bearer {viewer_key}"
        assert len(client.get("/webhooks", params={"project": folder}).json()) == 1
        refused = client.post(
            "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
        )
        assert refused.status_code == 403
        assert client.post(f"/webhooks/{project_hook['id']}/test").status_code == 403
        # A viewer is not an owner: no organisation-wide subscriptions.
        assert client.post("/webhooks", json={"url": receiver.url, "org": org.slug}).status_code == 403
    finally:
        client.headers["Authorization"] = owner_auth
    # The account name was only a fixture label.
    assert accounts_user != viewer


def test_read_only_token_cannot_change_webhooks(install, receiver):
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    client = install["client"]
    folder = _project(client)
    hook = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
    ).json()
    owner_id = get_user_by_username(install["owner"]).id
    raw, _ = tokens.create(owner_id, "read-only webhooks", scopes=["read"])
    auth = client.headers["Authorization"]
    try:
        client.headers["Authorization"] = f"Bearer {raw}"
        assert client.get("/webhooks", params={"project": folder}).status_code == 200
        assert client.get(f"/webhooks/{hook['id']}/deliveries").status_code == 200
        assert client.post(f"/webhooks/{hook['id']}/test").status_code == 403
        assert client.patch(f"/webhooks/{hook['id']}", json={"enabled": False}).status_code == 403
        assert client.delete(f"/webhooks/{hook['id']}").status_code == 403
        assert client.post(f"/webhooks/{hook['id']}/deliveries/1/redeliver").status_code == 403
    finally:
        client.headers["Authorization"] = auth


def test_private_project_hooks_stay_hidden_from_members(install, receiver):
    from visiofirm.db.accounts import Role, get_account_store
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username

    client = install["client"]
    owner_auth = client.headers["Authorization"]
    org_slug = client.post("/orgs", json={"name": f"Private Lab {uuid.uuid4().hex[:6]}"}).json()["slug"]
    folder = _project(client, org=org_slug)
    assert client.put(f"/projects/{folder}/visibility", json={"visibility": "private"}).status_code == 200
    hook = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
    ).json()
    assert client.post(f"/webhooks/{hook['id']}/test").json()["status"] == "success"

    member = f"whmember{uuid.uuid4().hex[:4]}"
    create_user("Web", "Member", member, f"{member}@wh.test", "pw-long-enough", "acme")
    store = get_account_store()
    org = store.organisation_by_slug(org_slug)
    store.add_member(org.org_id, get_user_by_username(member).id, Role.EDITOR)
    key = generate_api_key(get_user_by_username(member).id)
    try:
        client.headers["Authorization"] = f"Bearer {key}"
        assert client.get("/webhooks", params={"org": org_slug}).json() == []
        assert client.get("/webhooks").json() == []
        assert client.get("/deliveries", params={"org": org_slug}).json() == []
        assert client.get(f"/webhooks/{hook['id']}").status_code == 404
    finally:
        client.headers["Authorization"] = owner_auth


def test_project_limited_token_uses_only_its_projects(install, receiver, monkeypatch):
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    client = install["client"]
    owner_auth = client.headers["Authorization"]
    first = _project(client)
    second = _project(client)
    hook = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": second}
    ).json()
    owner_id = get_user_by_username(install["owner"]).id
    raw, _ = tokens.create(owner_id, "one project", scopes=["read", "write"], projects=[first])
    try:
        client.headers["Authorization"] = f"Bearer {raw}"
        assert client.get("/webhooks", params={"project": first}).status_code == 200
        assert client.get("/webhooks", params={"project": second}).status_code == 404
        assert client.get(f"/webhooks/{hook['id']}").status_code == 404
        assert client.get("/webhooks").status_code == 403
        assert client.get("/deliveries").status_code == 403
    finally:
        client.headers["Authorization"] = owner_auth


def test_project_lifecycle_events_reach_project_hooks(install, receiver, monkeypatch):
    client = install["client"]
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = _project(client)
    hook = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["project.archived"], "project": folder}
    ).json()
    archived = client.post(f"/projects/{folder}/archive")
    assert archived.status_code == 200, archived.text
    rows = _wait_for_list(client, hook["id"], 1)
    assert rows[0]["status"] == "success" and rows[0]["event"] == "project.archived"
    deadline = time.monotonic() + 5
    while len(receiver.requests) < 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    payload = json.loads(receiver.requests[0]["body"])  # type: ignore[arg-type]
    assert payload["event"] == "project.archived" and payload["project"] == folder
    assert payload["project_id"] is not None
    assert client.post(f"/projects/{folder}/unarchive").status_code == 200


def test_agent_tools_list_webhooks_without_their_secrets(install, receiver):
    from visiofirm.agent import tools
    from visiofirm.models.user import User, get_user_by_username

    client = install["client"]
    folder = _project(client)
    created = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
    ).json()
    client.post(f"/webhooks/{created['id']}/test")

    names = {tool.name for tool in tools.catalogue(None)}
    assert {"list_webhooks", "list_webhook_deliveries"} <= names
    assert tools.find("list_webhooks").scope == "read"
    assert tools.find("list_webhook_deliveries").scope == "read"

    ctx = tools.ToolContext(user=User.of(get_user_by_username(install["owner"])))
    listed = tools.call(ctx, "list_webhooks", {"project": folder})
    assert not listed.is_error
    data = listed.data
    assert isinstance(data, dict)
    assert data["webhooks"][0]["id"] == created["id"]
    assert "annotations.saved" in data["events"]
    assert "secret" not in json.dumps(data)

    deliveries = tools.call(ctx, "list_webhook_deliveries", {"project": folder, "webhook_id": created["id"]})
    assert not deliveries.is_error
    rows = deliveries.data["deliveries"]  # type: ignore[index]
    assert rows and rows[0]["event"] == "webhook.test" and "payload" not in rows[0]

    bad = tools.call(ctx, "list_webhook_deliveries", {"project": folder, "status": "nope"})
    assert bad.is_error


def test_agent_tools_list_an_organisations_webhooks(install, receiver):
    from visiofirm import settings_store
    from visiofirm.agent import tools
    from visiofirm.db.accounts import get_account_store
    from visiofirm.models.user import User, get_user_by_username

    client = install["client"]
    org = client.post("/orgs", json={"name": f"Agent Lab {uuid.uuid4().hex[:6]}"}).json()["slug"]
    folder = _project(client, org=org)
    hook = client.post("/webhooks", json={"url": receiver.url, "events": ["*"], "org": org}).json()
    client.post(f"/webhooks/{hook['id']}/test")

    ctx = tools.ToolContext(user=User.of(get_user_by_username(install["owner"])))
    assert [item["id"] for item in tools.call(ctx, "list_webhooks", {"org": org}).data["webhooks"]] == [
        hook["id"]
    ]
    sent = tools.call(ctx, "list_webhook_deliveries", {"org": org, "webhook_id": hook["id"]})
    assert [row["event"] for row in sent.data["deliveries"]] == ["webhook.test"]
    # Its id is enough, whatever project the conversation is about.
    about = tools.ToolContext(user=ctx.user, default_project=folder)
    alone = tools.call(about, "list_webhook_deliveries", {"webhook_id": hook["id"]})
    assert alone.data == sent.data
    # One place at a time, and a hook only where it lives.
    assert tools.call(ctx, "list_webhooks", {"org": org, "project": folder}).is_error
    assert tools.call(ctx, "list_webhook_deliveries", {"project": folder, "webhook_id": hook["id"]}).is_error
    # Someone outside the organisation learns nothing of it, not even whether agents are let in.
    outsider = tools.ToolContext(user=User.of(get_user_by_username(install["other"])))
    settings_store.put("org", get_account_store().organisation_by_slug(org).org_id, "agents_enabled", False)
    refused = tools.call(outsider, "list_webhooks", {"org": org})
    assert refused.is_error and "not found" in refused.text
    for tool, arguments in (
        ("list_webhooks", {"org": org}),
        ("list_webhook_deliveries", {"webhook_id": hook["id"]}),
    ):
        inside = tools.call(ctx, tool, arguments)
        assert inside.is_error and "turned off" in inside.text
