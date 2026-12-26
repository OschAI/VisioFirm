"""A receiver of webhooks on this machine, and the calls that have something sent to it."""

from __future__ import annotations

import io
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from visiofirm import events
from visiofirm.db.engine import connection
from visiofirm.db.tables import project


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        receiver: Receiver = self.server.receiver  # type: ignore[attr-defined]
        receiver.requests.append(
            {
                "at": time.monotonic(),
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
        if receiver.location:
            self.send_header("Location", receiver.location)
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
        self.location = ""  # where a redirect points to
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


def png() -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.zeros((32, 32, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def install():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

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


def new_project(client, prefix: str = "WH", *, org: str | None = None) -> str:
    name = f"{prefix}{uuid.uuid4().hex[:8]}"
    body: dict[str, object] = {"name": name, "setup_type": "Bounding Box", "classes": ["car"]}
    if org is not None:
        body["org"] = org
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    uploaded = client.post(f"/projects/{folder}/images", files=[("files", ("im0.png", png(), "image/png"))])
    assert uploaded.status_code == 201 and uploaded.json()["added"] == 1, uploaded.text
    return folder


def wait_delivery(client, webhook_id: int, delivery_id: int, *, timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = client.get(f"/webhooks/{webhook_id}/deliveries").json()
        found = next((row for row in rows if row["id"] == delivery_id), None)
        if found is not None and found["status"] != "pending":
            return found
        time.sleep(0.05)
    raise AssertionError(f"delivery {delivery_id} did not finish")


def wait_for_list(client, webhook_id: int, count: int, *, timeout: float = 8.0) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = client.get(f"/webhooks/{webhook_id}/deliveries").json()
        if len(rows) >= count and all(row["status"] != "pending" for row in rows[:count]):
            return rows
        time.sleep(0.05)
    raise AssertionError(f"expected {count} finished deliveries")


def new_hook(client, folder: str, url: str) -> dict:
    made = client.post("/webhooks", json={"url": url, "events": ["annotations.saved"], "project": folder})
    assert made.status_code == 201, made.text
    return made.json()


def save(client, folder: str) -> None:
    body = {"annotations": [{"label": "car", "bbox": [2, 2, 10, 10]}]}
    assert client.put(f"/projects/{folder}/images/im0.png/annotations", json=body).status_code == 200


def event_of(folder: str) -> events.Event:
    with connection() as conn:
        found = conn.execute(select(project.c.id, project.c.org_id).where(project.c.folder == folder)).one()
    return events.Event(action="annotations.saved", project_id=found.id, org_id=found.org_id, target="1")


def until(found, *, timeout: float = 8.0):
    """The first true answer of ``found``, asked again and again."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = found()
        if answer:
            return answer
        time.sleep(0.02)
    raise AssertionError("it never came")


def last_delivery(client, webhook_id: int) -> dict:
    return client.get(f"/webhooks/{webhook_id}/deliveries").json()[0]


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

    monkeypatch.setattr("visiofirm.core.netguard.socket.getaddrinfo", resolve)
    return known
