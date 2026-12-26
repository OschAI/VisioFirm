"""Who sees and who changes a webhook: roles, private projects, limited tokens and agents."""

from __future__ import annotations

import json
import uuid

import pytest

from tests import webhooking
from tests.webhooking import (
    new_project,
)

pytestmark = pytest.mark.slow
install, receiver, names = webhooking.install, webhooking.receiver, webhooking.names


def test_the_hooks_of_an_archived_project_stay_as_they_are(install, receiver):
    client = install["client"]
    folder = new_project(client)
    body = {"url": receiver.url, "events": ["*"], "project": folder}
    hook = client.post("/webhooks", json=body).json()["id"]
    assert client.post(f"/projects/{folder}/archive").status_code == 200

    def tool(name: str, **arguments: object) -> str:
        answer = client.post(f"/agent/tools/{name}", json={"arguments": {**arguments, "confirm": True}})
        assert answer.json()["isError"], answer.text
        return answer.text

    refused = [
        client.post("/webhooks", json=body),
        client.patch(f"/webhooks/{hook}", json={"enabled": False}),
        client.post(f"/webhooks/{hook}/test"),
        client.delete(f"/webhooks/{hook}"),
    ]
    assert [one.status_code for one in refused] == [409] * 4
    assert "archived" in tool("create_webhook", **body) and "archived" in tool(
        "delete_webhook", webhook_id=hook
    )
    # Whoever manages it still reads its whole address.
    assert client.get("/webhooks", params={"project": folder}).json()[0]["url"] == receiver.url
    assert client.post(f"/projects/{folder}/unarchive").status_code == 200
    assert client.delete(f"/webhooks/{hook}").status_code == 204


def test_org_scope_and_authorization(install, receiver):
    client = install["client"]
    accounts_user = install["owner"]
    made_org = client.post("/orgs", json={"name": f"Webhook Lab {uuid.uuid4().hex[:6]}"})
    assert made_org.status_code == 201, made_org.text
    org_slug = made_org.json()["slug"]
    folder = new_project(client, org=org_slug)
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.db.organisations import Role, get_organisation_store

    store = get_organisation_store()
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
        from visiofirm.accounts.user import create_user, generate_api_key

        create_user("Web", "Viewer", viewer, f"{viewer}@wh.test", "pw-long-enough", "acme")
        store.add_member(org.org_id, get_user_by_username(viewer).id, Role.VIEWER)
        viewer_key = generate_api_key(get_user_by_username(viewer).id)
        client.headers["Authorization"] = owner_auth
        project_hook = client.post(
            "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
        ).json()
        client.headers["Authorization"] = f"Bearer {viewer_key}"
        listed = client.get("/webhooks", params={"project": folder}).json()
        assert [item["id"] for item in listed] == [project_hook["id"], org_hook["id"]]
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
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    client = install["client"]
    folder = new_project(client)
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
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username
    from visiofirm.db.organisations import Role, get_organisation_store

    client = install["client"]
    owner_auth = client.headers["Authorization"]
    org_slug = client.post("/orgs", json={"name": f"Private Lab {uuid.uuid4().hex[:6]}"}).json()["slug"]
    folder = new_project(client, org=org_slug)
    assert client.put(f"/projects/{folder}/visibility", json={"visibility": "private"}).status_code == 200
    hook = client.post(
        "/webhooks", json={"url": receiver.url, "events": ["annotations.saved"], "project": folder}
    ).json()
    assert client.post(f"/webhooks/{hook['id']}/test").json()["status"] == "success"

    member = f"whmember{uuid.uuid4().hex[:4]}"
    create_user("Web", "Member", member, f"{member}@wh.test", "pw-long-enough", "acme")
    store = get_organisation_store()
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
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    client = install["client"]
    owner_auth = client.headers["Authorization"]
    first = new_project(client)
    second = new_project(client)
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


def test_agent_tools_list_webhooks_without_their_secrets(install, receiver):
    from visiofirm.accounts.user import User, get_user_by_username
    from visiofirm.agent import tools

    client = install["client"]
    folder = new_project(client)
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
    from visiofirm.accounts.user import User, get_user_by_username
    from visiofirm.agent import tools
    from visiofirm.db import settings as settings_store
    from visiofirm.db.organisations import get_organisation_store

    client = install["client"]
    org = client.post("/orgs", json={"name": f"Agent Lab {uuid.uuid4().hex[:6]}"}).json()["slug"]
    folder = new_project(client, org=org)
    hook = client.post("/webhooks", json={"url": receiver.url, "events": ["*"], "org": org}).json()
    client.post(f"/webhooks/{hook['id']}/test")

    ctx = tools.ToolContext(user=User.of(get_user_by_username(install["owner"])))
    listed = tools.call(ctx, "list_webhooks", {"org": org}).data["webhooks"]
    assert [item["id"] for item in listed] == [hook["id"]]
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
    org_id = get_organisation_store().organisation_by_slug(org).org_id
    settings_store.put("org", org_id, "agents_enabled", False)
    refused = tools.call(outsider, "list_webhooks", {"org": org})
    assert refused.is_error and "not found" in refused.text
    for tool, arguments in (
        ("list_webhooks", {"org": org}),
        ("list_webhook_deliveries", {"webhook_id": hook["id"]}),
    ):
        inside = tools.call(ctx, tool, arguments)
        assert inside.is_error and "turned off" in inside.text


def test_a_project_names_the_organisations_subscriptions_that_hear_it(install, receiver):
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    client = install["client"]
    org = client.post("/orgs", json={"name": f"Heard {uuid.uuid4().hex[:6]}"}).json()["slug"]
    elsewhere = client.post("/orgs", json={"name": f"Unheard {uuid.uuid4().hex[:6]}"}).json()["slug"]
    folder, beside = new_project(client, org=org), new_project(client, org=org)

    def add(**where: str) -> int:
        asked = {"url": f"{receiver.url}?token=hidden", "events": ["annotations.saved"], **where}
        return client.post("/webhooks", json=asked).json()["id"]

    own, theirs = add(project=folder), add(org=org)
    add(project=beside), add(org=elsewhere)
    listed = client.get("/webhooks", params={"project": folder}).json()
    assert [(item["id"], item["scope"]) for item in listed] == [(theirs, "org"), (own, "project")]
    assert not any("secret" in item for item in listed)

    # A token for this project alone learns that there is one, not where it sends to.
    owner_id = get_user_by_username(install["owner"]).id
    raw, _ = tokens.create(owner_id, "one project", scopes=["read", "write"], projects=[folder])
    limited = {"Authorization": f"Bearer {raw}"}
    seen = client.get("/webhooks", params={"project": folder}, headers=limited).json()
    assert ["hidden" in item["url"] for item in seen] == [False, True]
    assert client.patch(f"/webhooks/{theirs}", json={"enabled": False}, headers=limited).status_code in (
        403,
        404,
    )
