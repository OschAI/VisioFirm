"""Webhooks through the SDK (sync and async) against a real uvicorn server."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import uuid

import httpx
import pytest

from tests.test_webhooks import Receiver, _png

pytestmark = pytest.mark.slow


@pytest.fixture
def receiver():
    found = Receiver()
    yield found
    found.close()


# ------------------------------------------------------------------ SDK fixture
@pytest.fixture(scope="module")
def live_server():
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"whsdk{uuid.uuid4().hex[:4]}"
    create_user("Web", "Sdk", username, f"{username}@wh.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    live = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"url": url, "key": key}
    live.should_exit = True
    thread.join(timeout=10)


def test_sdk_sync_and_async_project_webhooks(live_server, receiver, tmp_path, monkeypatch):
    from visiofirm import AsyncClient, Client

    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = tmp_path / "imgs"
    folder.mkdir()
    (folder / "im0.png").write_bytes(_png())
    vf = Client(live_server["url"], api_key=live_server["key"])
    project = vf.create_project(
        f"SdkHook{uuid.uuid4().hex[:6]}", setup_type="Bounding Box", classes=["car"], files=[folder]
    )
    assert "annotations.saved" in project.webhooks.events()

    created = project.webhooks.create(receiver.url, events=["annotations.saved"], name="SDK hook")
    assert created.secret.startswith("whsec_") and created.scope == "project"
    listed = project.webhooks.list()
    assert [item.id for item in listed] == [created.id]
    assert project.webhooks.get(created.id).name == "SDK hook"

    updated = project.webhooks.update(created.id, name="SDK hook 2", enabled=True)
    assert updated.name == "SDK hook 2"
    delivery = project.webhooks.test(created.id)
    assert delivery.status == "success" and delivery.response_status == 200
    rows = project.webhooks.deliveries(created.id)
    assert rows and rows[0].id == delivery.id
    assert project.webhooks.deliveries()[0].webhook_id == created.id

    again = project.webhooks.redeliver(created.id, delivery.id)
    deadline = time.monotonic() + 6
    status = again.status
    while time.monotonic() < deadline:
        found = next((row for row in project.webhooks.deliveries(created.id) if row.id == again.id), None)
        if found is not None and found.status != "pending":
            status = found.status
            break
        time.sleep(0.05)
    assert status == "success"

    # The project's real save event reaches the receiver through the job backend.
    from visiofirm import Box

    project.save_annotations("im0.png", [Box("car", 1, 1, 10, 10)])
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        found = [row for row in project.webhooks.deliveries(created.id) if row.event == "annotations.saved"]
        if found and found[0].status == "success":
            break
        time.sleep(0.05)
    found = [row for row in project.webhooks.deliveries(created.id) if row.event == "annotations.saved"]
    assert found and found[0].status == "success"
    assert any(
        json.loads(request["body"])["event"] == "annotations.saved"  # type: ignore[arg-type]
        for request in receiver.requests
    )

    async def check_async() -> None:
        async with AsyncClient(live_server["url"], api_key=live_server["key"]) as async_vf:
            async_project = await async_vf.project(project.name)
            assert {item.id for item in await async_project.webhooks.list()} == {created.id}
            assert "annotations.saved" in await async_project.webhooks.events()
            second = await async_project.webhooks.create(
                receiver.url, events=["images.added"], name="Async hook"
            )
            assert second.secret.startswith("whsec_")
            assert (await async_project.webhooks.update(second.id, enabled=False)).enabled is False
            assert len(await async_project.webhooks.deliveries()) >= 2
            await async_project.webhooks.delete(second.id)
            assert {item.id for item in await async_project.webhooks.list()} == {created.id}

    asyncio.run(check_async())
    project.webhooks.delete(created.id)
    assert project.webhooks.list() == []


def test_sdk_and_cli_organisation_webhooks(live_server, receiver, capsys, monkeypatch):
    from visiofirm import AsyncClient, Client
    from visiofirm.cli import main

    vf = Client(live_server["url"], api_key=live_server["key"])
    org = vf.request("POST", "/orgs", json={"name": f"Hook Lab {uuid.uuid4().hex[:6]}"})["slug"]
    hooks = vf.org_webhooks(org)
    created = hooks.create(receiver.url, events=["annotations.saved"], name="Everywhere")
    assert created.scope == "org" and created.org == org and created.project is None
    assert [item.id for item in hooks.list()] == [created.id]
    sent = hooks.test(created.id)
    assert sent.status == "success"
    assert [row.id for row in hooks.deliveries()] == [sent.id]

    async def check_async() -> None:
        async with AsyncClient(live_server["url"], api_key=live_server["key"]) as async_vf:
            found = async_vf.org_webhooks(org)
            assert [item.id for item in await found.list()] == [created.id]
            assert [row.id for row in await found.deliveries()] == [sent.id]

    asyncio.run(check_async())

    monkeypatch.setenv("VISIOFIRM_API_KEY", live_server["key"])
    where = ["--server", live_server["url"], "--org", org]
    assert main(["webhooks", *where, "list"]) == 0
    assert "Everywhere" in capsys.readouterr().out
    assert main(["webhooks", *where, "list", "--project", "Any"]) != 0
    assert main(["webhooks", *where, "delete", str(created.id)]) == 0
    assert hooks.list() == []
    vf.close()
