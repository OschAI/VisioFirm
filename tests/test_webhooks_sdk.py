"""Webhooks through the SDK (sync and async) against a real uvicorn server."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from live_server import serving

from tests import webhooking
from tests.webhooking import png, until
from visiofirm import AsyncClient, Box, Client

pytestmark = pytest.mark.slow


receiver = webhooking.receiver


# ------------------------------------------------------------------ SDK fixture
@pytest.fixture(scope="module")
def live_server():
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"whsdk{uuid.uuid4().hex[:4]}"
    create_user("Web", "Sdk", username, f"{username}@wh.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "key": key}


@pytest.fixture
def project(live_server, tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    folder = tmp_path / "imgs"
    folder.mkdir()
    (folder / "im0.png").write_bytes(png())
    vf = Client(live_server["url"], api_key=live_server["key"])
    name = f"SdkHook{uuid.uuid4().hex[:6]}"
    return vf.create_project(name, setup_type="Bounding Box", classes=["car"], files=[folder])


def test_sdk_manages_a_projects_webhooks(project, receiver):
    assert "annotations.saved" in project.webhooks.events()
    created = project.webhooks.create(receiver.url, events=["annotations.saved"], name="SDK hook")
    assert created.secret.startswith("whsec_") and created.scope == "project"
    assert [item.id for item in project.webhooks.list()] == [created.id]
    assert project.webhooks.get(created.id).name == "SDK hook"
    assert project.webhooks.update(created.id, name="SDK hook 2", enabled=True).name == "SDK hook 2"
    project.webhooks.delete(created.id)
    assert project.webhooks.list() == []


def test_sdk_tests_and_redelivers_and_a_save_is_delivered(project, receiver):
    hook = project.webhooks.create(receiver.url, events=["annotations.saved"], name="SDK hook")
    delivery = project.webhooks.test(hook.id)
    assert delivery.status == "success" and delivery.response_status == 200
    assert [row.id for row in project.webhooks.deliveries(hook.id)] == [delivery.id]
    assert project.webhooks.deliveries()[0].webhook_id == hook.id

    def succeeded(event: str) -> list[int]:
        rows = project.webhooks.deliveries(hook.id)
        return [row.id for row in rows if row.event == event and row.status == "success"]

    again = project.webhooks.redeliver(hook.id, delivery.id)
    until(lambda: again.id in succeeded("webhook.test"))
    project.save_annotations("im0.png", [Box("car", 1, 1, 10, 10)])
    until(lambda: succeeded("annotations.saved"))
    assert "annotations.saved" in {json.loads(request["body"])["event"] for request in receiver.requests}


def test_the_async_sdk_manages_a_projects_webhooks(live_server, project, receiver):
    first = project.webhooks.create(receiver.url, events=["annotations.saved"])

    async def check() -> None:
        async with AsyncClient(live_server["url"], api_key=live_server["key"]) as vf:
            hooks = (await vf.project(project.name)).webhooks
            assert {item.id for item in await hooks.list()} == {first.id}
            assert "annotations.saved" in await hooks.events()
            second = await hooks.create(receiver.url, events=["images.added"], name="Async hook")
            assert second.secret.startswith("whsec_")
            assert (await hooks.update(second.id, enabled=False)).enabled is False
            assert (await hooks.test(first.id)).status == "success"
            assert len(await hooks.deliveries()) == 1
            await hooks.delete(second.id)
            assert {item.id for item in await hooks.list()} == {first.id}

    asyncio.run(check())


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
