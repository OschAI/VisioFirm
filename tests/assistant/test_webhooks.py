"""Webhooks, managed by the assistant: their secret and their address are shown to nobody who may not have them."""

from __future__ import annotations

import json

import pytest

from tests.assistant.people import Person, new_project

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def _own(person: Person, project: str) -> list[object]:
    """The project's own, without its organisation's."""
    return [
        one for one in person.call("list_webhooks", project=project)["webhooks"] if one["scope"] == "project"
    ]


def test_webhooks_are_managed_without_their_secret(people, org, receiver) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    name = new_project(owner, org, "IfHooks", images=0)
    wanted = {"project": name, "url": receiver.url, "events": ["annotations.*"], "name": "Hook"}
    assert editor.call("create_webhook", **wanted)["would_create"]["url"] == receiver.url
    assert _own(editor, name) == []
    for person in (viewer, outsider):
        for confirm in (False, True):
            person.refused("create_webhook", **wanted, confirm=confirm)
    # The same addresses are refused as through the API, in the dry run already.
    for bad in ("http://169.254.169.254/latest", "ftp://x.test/", "http://u:p@x.test/"):
        for confirm in (False, True):
            editor.refused("create_webhook", project=name, url=bad, confirm=confirm)
    made = editor.call("create_webhook", **wanted, confirm=True)
    hook = made["id"]
    assert "secret" not in made and "whsec_" not in json.dumps(made) and "webhooks secret" in made["note"]

    to = editor.call("send_webhook", webhook_id=hook)["to"]
    assert to == receiver.url.removesuffix("/hook") and not receiver.requests
    for confirm in (False, True):
        refused = editor.refused("send_webhook", webhook_id=hook, delivery_id=10**6, confirm=confirm)
        assert "Delivery not found" in refused
    sent = editor.call("send_webhook", webhook_id=hook, confirm=True)
    assert sent["status"] == "success" and len(receiver.requests) == 1
    again = editor.call("send_webhook", webhook_id=hook, delivery_id=sent["id"], confirm=True)
    assert again["event_id"] == sent["event_id"] and again["id"] != sent["id"]
    assert editor.call("update_webhook", webhook_id=hook, enabled=False)["would_change"] == {"enabled": False}
    editor.refused("update_webhook", webhook_id=hook, url="http://169.254.169.254/", confirm=True)
    editor.refused("update_webhook", webhook_id=hook, confirm=True)
    for person in (viewer, outsider):
        person.refused("update_webhook", webhook_id=hook, url="http://elsewhere.test/", confirm=True)
        person.refused("send_webhook", webhook_id=hook, confirm=True)
        person.refused("delete_webhook", webhook_id=hook, confirm=True)
    changed = editor.call("update_webhook", webhook_id=hook, enabled=False, confirm=True)
    assert changed["enabled"] is False and "secret" not in changed
    assert editor.call("delete_webhook", webhook_id=hook)["would_delete"]["id"] == hook
    editor.call("delete_webhook", webhook_id=hook, confirm=True)
    assert _own(editor, name) == []
    # An organisation's webhook is its owners' to make.
    editor.refused("create_webhook", org=org, url=receiver.url, confirm=True)
    wide = owner.call("create_webhook", org=org, url=receiver.url, confirm=True)
    assert wide["scope"] == "org"
    owner.call("delete_webhook", webhook_id=wide["id"], confirm=True)


def test_a_webhook_id_tells_nothing_of_what_one_may_not_see(people, org) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    hidden, seen = (new_project(owner, org, name, images=0) for name in ("IfSecretive", "IfOpen"))
    owner.call("set_project_visibility", project=hidden, visibility="private", confirm=True)
    target = "http://127.0.0.1:9/hook"
    of_hidden = owner.client.post("/webhooks", json={"project": hidden, "url": target}).json()["id"]
    of_org = owner.client.post("/webhooks", json={"org": org, "url": target}).json()["id"]
    missing = of_org + 1000
    narrow = owner.with_token(projects=[seen])
    requests = (
        ("get", "/webhooks/{}", None),
        ("patch", "/webhooks/{}", {"name": "x"}),
        ("delete", "/webhooks/{}", None),
        ("post", "/webhooks/{}/secret", None),
        ("post", "/webhooks/{}/test", None),
        ("get", "/webhooks/{}/deliveries", None),
        ("post", "/webhooks/{}/deliveries/1/redeliver", None),
        ("get", "/deliveries?webhook_id={}", None),
    )
    for person, hooks in (
        (editor, [of_hidden]),
        (viewer, [of_hidden]),
        (outsider, [of_hidden, of_org]),
        (narrow, [of_hidden, of_org]),
    ):
        for hook in (*hooks, missing):
            for method, path, body in requests:
                kwargs = {} if body is None else {"json": body}
                answer = getattr(person.client, method)(path.format(hook), **kwargs)
                assert answer.status_code == 404, (person.name, method, path)
                said = answer.json()
                assert (said["detail"], said["context"]) == ("Webhook not found", {"webhook_id": hook})
            for tool, arguments in (
                ("update_webhook", {"name": "x"}),
                ("delete_webhook", {}),
                ("send_webhook", {}),
            ):
                told = person.refused(tool, webhook_id=hook, **arguments)
                assert told == f'Webhook not found {{"webhook_id": {hook}}}'
            if person is not outsider:
                told = person.refused("list_webhook_deliveries", project=seen, webhook_id=hook)
                assert told == f'Webhook not found {{"webhook_id": {hook}}}'
    # Who may see it but not change it is told so.
    assert viewer.client.patch(f"/webhooks/{of_org}", json={"name": "x"}).status_code == 403


def test_an_address_is_whole_only_for_who_may_change_the_webhook(people, org, receiver) -> None:
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = new_project(owner, org, "IfTokenInUrl", images=0)
    token = "T0s3cretB0s3cret"  # in the path, as chat services have it, and in the query
    url = f"{receiver.url}/{token}?token=s3cret"
    hook = editor.client.post("/webhooks", json={"project": name, "url": url}).json()["id"]
    wide = owner.client.post("/webhooks", json={"org": org, "url": url}).json()["id"]
    masked = receiver.url.removesuffix("/hook")

    def addresses(person: Person) -> dict[int, str]:
        listed = person.client.get("/webhooks", params={"org": org}).json()
        return {h["id"]: h["url"] for h in listed if h["id"] in (hook, wide)}

    assert addresses(viewer) == {hook: masked, wide: masked}
    assert addresses(editor) == {hook: url, wide: masked}
    assert addresses(owner) == {hook: url, wide: url}
    assert addresses(owner.with_token(scopes=("read",))) == {hook: masked, wide: masked}
    assert viewer.client.get(f"/webhooks/{hook}").json()["url"] == masked
    assert editor.client.get(f"/webhooks/{hook}").json()["url"] == url
    # No tool shows it, not even to an owner's agent.
    for tool, arguments in (
        ("list_webhooks", {"project": name}),
        ("update_webhook", {"webhook_id": hook, "name": "n"}),
        ("update_webhook", {"webhook_id": hook, "name": "n", "confirm": True}),
        ("send_webhook", {"webhook_id": hook}),
        ("delete_webhook", {"webhook_id": hook}),
    ):
        assert "s3cret" not in json.dumps(owner.call(tool, **arguments)), tool
    # A receiver that repeats the request back does not put the signature in the log.
    receiver.echo = True
    sent = owner.client.post(f"/webhooks/{hook}/test").json()
    signature = receiver.requests[-1]["headers"]["x-visiofirm-signature"]
    assert sent["status"] == "success" and "x-visiofirm-event" in sent["response_excerpt"].lower()
    assert signature.partition("=")[2] not in sent["response_excerpt"]
    assert "s3cret" not in sent["response_excerpt"]
    # A receiver may tell its address in words of its own: only who may know it reads the answer.
    log = f"/webhooks/{hook}/deliveries"
    assert editor.client.get(log).json()[0]["response_excerpt"] == sent["response_excerpt"]
    for seen in (viewer.client.get(log), viewer.client.get("/deliveries", params={"webhook_id": hook})):
        assert seen.json()[0]["status"] == "success" and seen.json()[0]["response_excerpt"] is None
    # A test names the webhook, and one without a name by its address.
    owner.client.post(f"/webhooks/{wide}/test")
    assert b"s3cret" not in receiver.requests[-1]["body"]


def test_a_replaced_secret_signs_from_then_on(people, org, receiver) -> None:
    from visiofirm.services.webhooks.signing import sign_payload

    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = new_project(owner, org, "IfSecret", images=0)
    made = editor.client.post("/webhooks", json={"project": name, "url": receiver.url}).json()
    assert viewer.client.post(f"/webhooks/{made['id']}/secret").status_code == 403
    assert people["outsider"].client.post(f"/webhooks/{made['id']}/secret").status_code == 404
    fresh = editor.client.post(f"/webhooks/{made['id']}/secret").json()["secret"]
    assert fresh.startswith("whsec_") and fresh != made["secret"]
    editor.client.post(f"/webhooks/{made['id']}/test")
    request = receiver.requests[-1]
    assert request["headers"]["x-visiofirm-signature"] == sign_payload(fresh, request["body"])
