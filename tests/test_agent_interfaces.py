"""The agent tools that complete the interfaces: organisations, webhooks, final annotations and
annotation sets, tasks, fields, columns, uploads, scenes, depth batches and the server's own facts.

Each change is tried as a dry run first, then by the people who may not make it.
"""

from __future__ import annotations

import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tests.test_video_interfaces import _clip
from tests.test_webhooks import Receiver
from visiofirm.agent import tools
from visiofirm.errors import ValidationFailed

pytestmark = pytest.mark.slow

PEOPLE = ("ifowner", "ifeditor", "ifviewer", "ifoutsider")
BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def _png(shade: int = 0) -> bytes:
    out = io.BytesIO()
    Image.fromarray(np.full((60, 60, 3), shade, np.uint8)).save(out, "PNG")
    return out.getvalue()


@dataclass
class Person:
    name: str
    client: TestClient

    def answer(self, tool: str, **arguments: object) -> dict:
        return self.client.post(f"/agent/tools/{tool}", json={"arguments": arguments}).json()

    def call(self, tool: str, **arguments: object) -> dict:
        out = self.answer(tool, **arguments)
        assert not out["isError"], (tool, out["content"])
        return out["structuredContent"]

    def refused(self, tool: str, **arguments: object) -> str:
        out = self.answer(tool, **arguments)
        assert out["isError"], (tool, out["structuredContent"])
        return out["content"][0]["text"]


@pytest.fixture(scope="module")
def people() -> dict[str, Person]:
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    app = visiofirm.create_app()
    found = {}
    with TestClient(app, base_url="http://testserver/api/v1"):
        for name in PEOPLE:
            create_user(name.title(), "If", name, f"{name}@if.test", "pw-long-enough", "acme")
            key = generate_api_key(get_user_by_username(name).id)
            client = TestClient(
                app, base_url="http://testserver/api/v1", headers={"Authorization": f"Bearer {key}"}
            )
            found[name.removeprefix("if")] = Person(name, client)
        yield found


@pytest.fixture(scope="module")
def org(people) -> str:
    owner = people["owner"]
    slug = owner.call("create_org", name="Interface Lab")["slug"]
    for role in ("editor", "viewer"):
        arguments = {"org": slug, "member": f"if{role}", "role": role}
        preview = owner.call("set_member", **arguments)
        assert preview["dry_run"] and preview["role"] is None and preview["would_be"] == role
        assert len(owner.call("list_orgs", org=slug)["members"]) == (1 if role == "editor" else 2)
        assert owner.call("set_member", **arguments, confirm=True)["role"] == role
    return slug


def _project(owner: Person, org: str, name: str, setup_type: str = "Bounding Box", images: int = 2) -> str:
    made = owner.call("create_project", name=name, setup_type=setup_type, classes=["car", "bus"], org=org)
    owner.client.post(
        f"/projects/{made['name']}/images",
        files=[("files", (f"i{i}.png", _png(i * 20), "image/png")) for i in range(images)],
    )
    return made["name"]


def _with_token(person: Person, *, projects: list[str] | None = None, scopes: tuple[str, ...] = ()) -> Person:
    """The same person through an access token of theirs, with its limits."""
    from visiofirm import tokens
    from visiofirm.models.user import get_user_by_username

    user_id = get_user_by_username(person.name).id
    raw, _ = tokens.create(user_id, "limited", scopes=list(scopes) or None, projects=projects)
    headers = {"Authorization": f"Bearer {raw}"}
    return Person(
        person.name, TestClient(person.client.app, base_url="http://testserver/api/v1", headers=headers)
    )


@pytest.fixture
def receiver():
    found = Receiver()
    yield found
    found.close()


def test_every_tool_that_changes_something_outward_asks_first() -> None:
    from visiofirm.agent.tools import _every_tool

    found = {tool.name: tool for tool in _every_tool(None)}
    for name in (
        "set_member",
        "remove_member",
        "invite_member",
        "cancel_invitation",
        "create_webhook",
        "update_webhook",
        "delete_webhook",
        "send_webhook",
        "save_annotations",
        "save_annotation_set",
        "delete_annotation_set",
        "delete_task",
        "delete_field",
        "delete_column",
        "delete_template",
        "discard_upload",
    ):
        assert found[name].destructive and found[name].scope == "write", name
        assert "confirm" in found[name].schema()["properties"], name
    # Nothing that makes or shows a credential, or changes the install's settings, is a tool.
    forbidden = ("password", "passkey", "2fa", "two_factor", "api_key", "session_token", "secret", "provider")
    assert not [name for name in found if any(word in name for word in forbidden) or name.endswith("_token")]
    # An earlier name keeps working, without being listed twice.
    assert "export" not in found and tools.find("export").name == "export_dataset"


@pytest.mark.parametrize("said", ["false", "no", "true", 1, 0, None, [], {}])
def test_only_a_true_boolean_confirms(people, org, said) -> None:
    """A model that writes "false" must never delete, whatever Python makes of the text."""
    owner = people["owner"]
    name = owner.client.get("/projects").json()
    if "IfConfirm" not in {p["name"] for p in name}:
        _project(owner, org, "IfConfirm")
    for tool, arguments in (
        ("delete_images", {"project": "IfConfirm", "images": ["i0.png"]}),
        ("bulk_images", {"project": "IfConfirm", "action": "delete", "images": ["i0.png"]}),
        ("remove_member", {"org": org, "member": "ifviewer"}),
        ("set_schema", {"project": "IfConfirm", "document": {"tasks": []}}),
    ):
        assert "confirm must be true or false" in owner.refused(tool, **arguments, confirm=said), tool
    assert len(owner.call("list_images", project="IfConfirm")["images"]) == 2
    assert "ifviewer" in {m["username"] for m in owner.call("list_orgs", org=org)["members"]}


def test_every_boolean_argument_refuses_what_is_not_one(people) -> None:
    """For each tool's each boolean argument; the refusal comes before the tool runs."""
    checked = 0
    for tool in tools._every_tool(None):
        flags = [key for key, found in tool.schema()["properties"].items() if found.get("type") == "boolean"]
        for flag in flags:
            with pytest.raises(ValidationFailed, match=f"{flag} must be true or false"):
                tools.check_flags(tool, {flag: "false"})
            tools.check_flags(tool, {flag: False})
            checked += 1
    assert checked > 60


def test_a_dry_run_refuses_what_the_real_call_would(people, org, receiver) -> None:
    """A dry run that promises the impossible has a person approve it first. Every destructive tool is here."""
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services import versioning

    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = _project(owner, org, "IfRefuses")
    flat = {"project": name, "images": ["i0.png"]}
    owner.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    owner.call("commit", project=name, message="first")
    versioning.create_tag(ProjectRepository.open(project_root(name)), "kept", protected=True)
    hook = owner.client.post("/webhooks", json={"project": name, "url": receiver.url}).json()["id"]
    personal = next(o["slug"] for o in owner.call("list_orgs")["orgs"] if o["personal"])
    no_place = {"label": "car"}
    refused: dict[str, list[tuple[Person, dict[str, object]]]] = {
        "delete_annotation": [(owner, {"project": name, "annotation_id": 10**8})],
        "delete_annotations": [(owner, {"project": name}), (viewer, flat)],
        "relabel_annotations": [(owner, {**flat, "to": "no such class"})],
        "accept_predictions": [(viewer, flat)],
        "discard_predictions": [(viewer, flat)],
        "rename_class": [
            (owner, {"project": name, "name": "car", "new_name": "bus"}),
            (owner, {"project": name, "name": "tram", "new_name": "tram 2"}),
        ],
        "merge_classes": [(owner, {"project": name, "sources": ["tram"], "target": "bus"})],
        "delete_class": [
            (owner, {"project": name, "name": "car"}),
            (owner, {"project": name, "name": "tram"}),
        ],
        "archive_project": [(editor, {"project": name})],
        "set_project_visibility": [(editor, {"project": name, "visibility": "private"})],
        "transfer_project": [
            (owner, {"project": name, "org": org}),
            (owner, {"project": name, "org": "no-such-org"}),
            (owner, {"project": name, "user": "nobody"}),
            (editor, {"project": name, "user": "ifeditor"}),
        ],
        "delete_project": [(editor, {"project": name})],
        "undo_my_session": [(owner, {"project": name})],
        "set_frame_annotations": [(owner, {"project": name, "video_id": 1, "frame": 0, "annotations": []})],
        "delete_images": [(viewer, {"project": name, "images": ["i0.png"]})],
        "delete_tag": [
            (owner, {"project": name, "name": "kept"}),
            (owner, {"project": name, "name": "none"}),
        ],
        "delete_task": [(owner, {"project": name, "key": "box"})],
        "delete_field": [(owner, {"project": name, "key": "none"})],
        "delete_column": [(owner, {"project": name, "key": "none"})],
        "delete_template": [(owner, {"key": "driving_scenes"}), (owner, {"key": "none"})],
        "bulk_images": [(viewer, {"project": name, "action": "delete", "images": ["i0.png"]})],
        "create_webhook": [(owner, {"project": name, "url": "ftp://x.test"})],
        "update_webhook": [(owner, {"webhook_id": hook, "events": ["no.such.event"]})],
        "delete_webhook": [(viewer, {"webhook_id": hook})],
        "send_webhook": [(owner, {"webhook_id": hook, "delivery_id": 10**8})],
        "save_annotations": [
            (owner, {"project": name, "annotations": {"i0.png": [no_place]}}),
            (owner, {"project": name, "predictions": {"i0.png": [no_place]}}),
            (owner, {"project": name, "annotations": {"missing.png": [BOX]}}),
        ],
        "save_annotation_set": [(owner, {"project": name, "image": "i0.png", "annotations": [no_place]})],
        "delete_annotation_set": [(owner, {"project": name, "set_id": 10**8})],
        "set_member": [(owner, {"org": personal, "member": "ifviewer", "role": "viewer"})],
        "remove_member": [(owner, {"org": org, "member": "ifoutsider"})],
        "invite_member": [(owner, {"org": org, "email": "ifviewer@if.test"})],
        "cancel_invitation": [(owner, {"org": org, "invitation_id": 10**8})],
        "discard_upload": [(owner, {"upload_id": "0" * 32})],
    }
    destructive = {tool.name for tool in tools._every_tool(None) if tool.destructive and not tool.admin}
    assert destructive == set(refused)
    for tool, calls in refused.items():
        for person, arguments in calls:
            told = [person.refused(tool, **arguments, confirm=confirm) for confirm in (False, True)]
            assert told[0] == told[1], (tool, arguments, told)
    assert not receiver.requests
    assert len(owner.call("get_annotations", project=name, image="i0.png")["annotations"]) == 1


def test_a_dry_run_of_an_administrators_action_is_refused_like_the_action(people) -> None:
    from visiofirm.admin import admins, set_admins
    from visiofirm.models.user import get_user_by_username

    owner, before = people["owner"], admins()
    set_admins([get_user_by_username("ifowner").id])
    try:
        for action in ("disable", "remove_admin"):
            asked = {"username": "ifowner", "action": action}
            told = [owner.refused("admin_user_action", **asked, confirm=c) for c in (False, True)]
            assert told[0] == told[1]
        assert owner.call("admin_user_action", username="ifviewer", action="disable")["would"] == "disable"
        assert people["viewer"].call("list_projects")  # still enabled
    finally:
        set_admins(before)


# -------------------------------------------------- tokens limited to some projects
def test_a_limited_token_is_told_of_its_own_projects_alone(people, org, monkeypatch) -> None:
    """Everything that lists across projects: projects, jobs, conversations, tokens, organisations."""
    monkeypatch.setattr("visiofirm.services.depth.estimate_for_image", lambda repo, path, **how: None)
    owner = people["owner"]
    seen, hidden = (
        _project(owner, org, name, "3D Bounding Box", images=1) for name in ("IfSeen", "IfHidden")
    )
    other = owner.call("create_org", name="Hidden Lab")["slug"]
    owner.call("create_project", name="IfFar", setup_type="Bounding Box", classes=["a"], org=other)
    narrow = _with_token(owner, projects=[seen])
    _with_token(owner, projects=[hidden])  # its project is named in the list of tokens

    jobs = {
        name: owner.call("estimate_depth", project=name, all_images=True)["job_id"] for name in (seen, hidden)
    }
    chats = {
        name: owner.client.post("/agent/sessions", json={"project": name}).json()["id"]
        for name in (seen, hidden, None)
    }
    assert [p["project"] for p in narrow.call("list_projects")["projects"]] == [seen]
    assert [p["name"] for p in narrow.client.get("/projects").json()] == [seen]
    assert narrow.call("wait_job", job_id=jobs[seen], timeout=20)["state"] == "completed"
    assert narrow.client.get(f"/jobs/{jobs[seen]}").status_code == 200
    for tool in ("wait_job", "cancel_job"):
        assert hidden not in narrow.refused(tool, job_id=jobs[hidden])
    for send in (narrow.client.get, narrow.client.delete):
        assert send(f"/jobs/{jobs[hidden]}").status_code == 404
    assert {s["id"] for s in narrow.client.get("/agent/sessions").json()} == {chats[seen]}
    for path in (f"/agent/sessions/{chats[hidden]}", f"/agent/sessions/{chats[hidden]}/messages"):
        assert narrow.client.get(path).status_code == 404
    assert {tuple(t["projects"] or ()) for t in narrow.client.get("/me/tokens").json()} == {(seen,)}

    assert [o["slug"] for o in narrow.call("list_orgs")["orgs"]] == [org]
    assert [o["slug"] for o in narrow.client.get("/orgs").json()] == [org]
    for slug in (org, other):  # people's addresses are not the project's
        assert "@" not in narrow.refused("list_orgs", org=slug)
        assert narrow.client.get(f"/orgs/{slug}/members").status_code in (403, 404)
    assert narrow.client.get(f"/orgs/{other}/logo").json()["detail"] == "Organisation not found"
    # A token without the limit still sees them.
    wide = _with_token(owner)
    assert {seen, hidden, "IfFar"} <= {p["project"] for p in wide.call("list_projects")["projects"]}


def test_a_limited_token_lists_only_its_projects_running_jobs(people, org, monkeypatch) -> None:
    gate = threading.Event()
    monkeypatch.setattr(
        "visiofirm.services.depth.estimate_for_image", lambda repo, path, **how: gate.wait(20)
    )
    owner = people["owner"]
    names = [_project(owner, org, name, "3D Bounding Box", images=1) for name in ("IfRunA", "IfRunB")]
    narrow = _with_token(owner, projects=names[:1])
    try:
        jobs = [owner.call("estimate_depth", project=name, all_images=True)["job_id"] for name in names]
        assert set(jobs) <= {j["id"] for j in owner.call("list_jobs")["jobs"]}
        assert [j["id"] for j in narrow.call("list_jobs")["jobs"]] == jobs[:1]
        assert [j["id"] for j in narrow.client.get("/jobs").json()] == jobs[:1]
    finally:
        gate.set()


def test_an_administrators_limited_token_does_not_administer(people, org) -> None:
    from visiofirm.admin import admins, set_admins
    from visiofirm.models.user import get_user_by_username

    owner = people["owner"]
    before = admins()
    set_admins([*before, get_user_by_username("ifowner").id])
    try:
        narrow = _with_token(owner, projects=["IfSeen"])
        for path in ("/admin/projects", "/admin/orgs", "/admin/incidents", "/admin/audit"):
            assert narrow.client.get(path).status_code == 403
            assert _with_token(owner).client.get(path).status_code == 200
        narrow.refused("admin_projects")
        narrow.refused("list_incidents")
    finally:
        set_admins(before)


# ---------------------------------------------------------------- organisations
def test_members_are_managed_by_owners_alone(people, org) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    assert org in {o["slug"] for o in editor.call("list_orgs")["orgs"]}
    assert "invitations" not in viewer.call("list_orgs", org=org)
    assert "not found" in outsider.refused("list_orgs", org=org)
    changes = (
        ("set_member", {"member": "ifviewer", "role": "owner"}),
        ("remove_member", {"member": "ifviewer"}),
        ("invite_member", {"email": "new@if.test"}),
        ("cancel_invitation", {"invitation_id": 1}),
    )
    for tool, arguments in changes:
        for person in (editor, viewer, outsider):
            for confirm in (False, True):
                person.refused(tool, org=org, **arguments, confirm=confirm)
    assert {m["username"]: m["role"] for m in owner.call("list_orgs", org=org)["members"]} == {
        "ifowner": "owner",
        "ifeditor": "editor",
        "ifviewer": "viewer",
    }
    # The last owner cannot step down or be removed: nobody could manage the organisation again.
    # A personal workspace keeps its one member. The dry run says so already.
    personal = next(o["slug"] for o in owner.call("list_orgs")["orgs"] if o["personal"])
    for confirm in (False, True):
        for tool, arguments in (
            ("set_member", {"member": "ifowner", "role": "viewer"}),
            ("remove_member", {"member": "ifowner"}),
        ):
            assert "at least one owner" in owner.refused(tool, org=org, **arguments, confirm=confirm)
        for tool, arguments in (
            ("set_member", {"member": "ifviewer", "role": "viewer"}),
            ("remove_member", {"member": "ifowner"}),
            ("invite_member", {"email": "x@if.test"}),
        ):
            assert "exactly one member" in owner.refused(tool, org=personal, **arguments, confirm=confirm)
    # Someone else's workspace is not told apart from one that does not exist.
    for slug in (personal, "no-such-org"):
        assert people["outsider"].client.delete(f"/orgs/{slug}/members/ifowner").status_code == 404


def test_an_invitation_names_one_address_and_can_be_cancelled(people, org) -> None:
    owner = people["owner"]
    assert "email" in owner.refused("invite_member", org=org, role="viewer", confirm=True)
    preview = owner.call("invite_member", org=org, email="guest@if.test", role="viewer")
    assert preview["dry_run"] and "invitation" in preview["would"]
    assert owner.call("list_orgs", org=org)["invitations"] == []
    made = owner.call("invite_member", org=org, email="guest@if.test", role="viewer", confirm=True)
    assert made["invitation"]["email"] == "guest@if.test"
    # The link is a person's to pass on: no answer carries it, or the token in it.
    assert set(made) == {"invitation", "note"} and "Settings > Organisations" in made["note"]
    assert "/auth/" not in json.dumps(made) and "token" not in json.dumps(made)
    by_hand = owner.client.post(f"/orgs/{org}/invitations", json={"email": "person@if.test"}).json()
    assert "/auth/invite/" in by_hand["link"]
    owner.client.delete(f"/orgs/{org}/invitations/{by_hand['invitation']['id']}")
    pending = owner.call("list_orgs", org=org)["invitations"]
    assert [i["email"] for i in pending] == ["guest@if.test"] and "link" not in json.dumps(pending)
    wanted = {"org": org, "invitation_id": pending[0]["id"]}
    assert owner.call("cancel_invitation", **wanted)["would_cancel"]["email"] == "guest@if.test"
    owner.call("cancel_invitation", **wanted, confirm=True)
    assert owner.call("list_orgs", org=org)["invitations"] == []
    # Someone who has an account is a member at once, and leaves again.
    known = owner.call("invite_member", org=org, email="ifoutsider@if.test", confirm=True)
    assert known["member"]["username"] == "ifoutsider" and "note" not in known
    assert owner.call("remove_member", org=org, member="ifoutsider")["would_remove"]["role"] == "editor"
    owner.call("remove_member", org=org, member="ifoutsider", confirm=True)
    assert "ifoutsider" not in {m["username"] for m in owner.call("list_orgs", org=org)["members"]}


def test_an_invitation_never_changes_a_members_role(people, org) -> None:
    """Inviting an owner as an editor demoted them without a word."""
    owner = people["owner"]
    roles = {m["username"]: m["role"] for m in owner.call("list_orgs", org=org)["members"]}
    for name in ("ifowner", "ifviewer"):
        invited = {"email": f"{name}@if.test", "role": "editor"}
        for confirm in (False, True):
            assert "set_member" in owner.refused("invite_member", org=org, **invited, confirm=confirm)
        answer = owner.client.post(f"/orgs/{org}/invitations", json=invited)
        assert answer.status_code == 409 and "PUT /orgs/{slug}/members" in answer.json()["detail"]
    assert {m["username"]: m["role"] for m in owner.call("list_orgs", org=org)["members"]} == roles


def test_two_owners_cannot_remove_each_other_at_once(people) -> None:
    """Each saw the other as the owner who stays, and the organisation was left without one."""
    from visiofirm.db.accounts import Role, get_account_store
    from visiofirm.errors import Conflict
    from visiofirm.models.user import get_user_by_username

    store = get_account_store()
    first, second = (get_user_by_username(f"if{name}").id for name in ("owner", "editor"))

    def leave(org_id: int, user_id: int, together: threading.Barrier) -> str:
        together.wait()
        try:
            if user_id == first:
                store.remove_member(org_id, user_id)
            else:
                store.add_member(org_id, user_id, Role.VIEWER)
        except Conflict:
            return "refused"
        return "done"

    with ThreadPoolExecutor(2) as pool:
        for attempt in range(12):
            made = store.create_organisation(f"Race {attempt}", owner_id=first)
            store.add_member(made.org_id, second, Role.OWNER)
            together = threading.Barrier(2)
            leaving = [pool.submit(leave, made.org_id, who, together) for who in (first, second)]
            assert sorted(f.result(30) for f in leaving) == ["done", "refused"]
            assert [m.role for m in store.members(made.org_id)].count(Role.OWNER) == 1


def test_a_token_of_some_projects_cannot_manage_their_organisation(people, org) -> None:
    """Such a token with the admin scope could otherwise let in someone who sees every project."""
    owner = people["owner"]
    name = _project(owner, org, "IfNarrow", images=0)
    narrow = _with_token(owner, scopes=("read", "write", "admin"), projects=[name])
    client = narrow.client
    assert narrow.call("get_project", project=name)["classes"] == ["car", "bus"]
    assert client.put(f"/orgs/{org}/members", json={"username": "ifoutsider"}).status_code == 403
    assert client.post("/orgs", json={"name": "Escape"}).status_code == 403
    assert "limited to some projects" in narrow.refused("create_org", name="Escape")
    for tool, arguments in (
        ("set_member", {"member": "ifoutsider", "role": "owner"}),
        ("invite_member", {"email": "x@if.test"}),
        ("create_webhook", {"url": "http://127.0.0.1:9/x"}),
    ):
        narrow.refused(tool, org=org, **arguments, confirm=True)


# --------------------------------------------------------------------- webhooks
def test_webhooks_are_managed_without_their_secret(people, org, receiver) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    name = _project(owner, org, "IfHooks", images=0)
    wanted = {"project": name, "url": receiver.url, "events": ["annotations.*"], "name": "Hook"}
    assert editor.call("create_webhook", **wanted)["would_create"]["url"] == receiver.url
    assert editor.call("list_webhooks", project=name)["webhooks"] == []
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
    assert editor.call("list_webhooks", project=name)["webhooks"] == []
    # An organisation's webhook is its owners' to make.
    editor.refused("create_webhook", org=org, url=receiver.url, confirm=True)
    wide = owner.call("create_webhook", org=org, url=receiver.url, confirm=True)
    assert wide["scope"] == "org"
    owner.call("delete_webhook", webhook_id=wide["id"], confirm=True)


def test_a_webhook_id_tells_nothing_of_what_one_may_not_see(people, org) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    hidden, seen = (_project(owner, org, name, images=0) for name in ("IfSecretive", "IfOpen"))
    owner.call("set_project_visibility", project=hidden, visibility="private", confirm=True)
    target = "http://127.0.0.1:9/hook"
    of_hidden = owner.client.post("/webhooks", json={"project": hidden, "url": target}).json()["id"]
    of_org = owner.client.post("/webhooks", json={"org": org, "url": target}).json()["id"]
    missing = of_org + 1000
    narrow = _with_token(owner, projects=[seen])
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
    name = _project(owner, org, "IfTokenInUrl", images=0)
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
    assert addresses(_with_token(owner, scopes=("read",))) == {hook: masked, wide: masked}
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
    from visiofirm.services.webhooks import sign_payload

    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = _project(owner, org, "IfSecret", images=0)
    made = editor.client.post("/webhooks", json={"project": name, "url": receiver.url}).json()
    assert viewer.client.post(f"/webhooks/{made['id']}/secret").status_code == 403
    assert people["outsider"].client.post(f"/webhooks/{made['id']}/secret").status_code == 404
    fresh = editor.client.post(f"/webhooks/{made['id']}/secret").json()["secret"]
    assert fresh.startswith("whsec_") and fresh != made["secret"]
    editor.client.post(f"/webhooks/{made['id']}/test")
    request = receiver.requests[-1]
    assert request["headers"]["x-visiofirm-signature"] == sign_payload(fresh, request["body"])


# ------------------------------------------------------- final annotations, sets
def test_final_annotations_replace_after_a_dry_run(people, org) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    name = _project(owner, org, "IfFinal")
    given = {
        "project": name,
        "annotations": {"i0.png": [BOX], "i1.png": [BOX, {"label": "car", "bbox": [30, 30, 9, 9]}]},
    }
    for person in (viewer, outsider):
        for confirm in (False, True):
            person.refused("save_annotations", **given, confirm=confirm)
    preview = editor.call("save_annotations", **given)
    assert preview["images"]["i1.png"]["annotations"] == {
        "would_replace": {},
        "would_drop_predictions": 0,
        "with": {"car": 2},
    }
    assert editor.call("get_annotations", project=name, image="i1.png")["annotations"] == []
    assert editor.call("save_annotations", **given, confirm=True) == {
        "images": 2,
        "annotations": 3,
        "predictions": 0,
    }
    assert editor.call("get_annotations", project=name, image="i1.png")["reviewed"] is True
    # All or nothing, and unknown images are named.
    bad = {"i0.png": [], "missing.png": [BOX]}
    assert "missing.png" in editor.refused("save_annotations", project=name, annotations=bad, confirm=True)
    assert len(editor.call("get_annotations", project=name, image="i0.png")["annotations"]) == 1
    proposed = {"project": name, "predictions": {"i0.png": [{**BOX, "confidence": 0.5}]}}
    assert editor.call("save_annotations", **proposed)["would_mark_reviewed"] is False
    assert editor.call("save_annotations", **proposed, confirm=True)["predictions"] == 1


def test_final_annotations_an_agent_wrote_are_undone_with_its_session(people, org) -> None:
    editor = people["editor"]
    name = _project(people["owner"], org, "IfUndo")
    editor.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    session = editor.client.post("/agent/sessions", json={"channel": "mcp", "project": name}).json()["id"]
    editor.client.headers["X-VisioFirm-Agent-Session"] = session
    try:
        bus = {**BOX, "label": "bus"}
        editor.call(
            "save_annotations", project=name, annotations={"i0.png": [bus], "i1.png": [bus]}, confirm=True
        )
        assert len(editor.call("undo_my_session", project=name, confirm=True)["restored"]) == 2
    finally:
        del editor.client.headers["X-VisioFirm-Agent-Session"]
    left = {
        i: editor.call("get_annotations", project=name, image=i)["annotations"] for i in ("i0.png", "i1.png")
    }
    assert [a["label"] for a in left["i0.png"]] == ["car"] and left["i1.png"] == []


def test_a_label_map_is_saved_as_final(people, org) -> None:
    owner = people["owner"]
    name = _project(owner, org, "IfMap", "Semantic Segmentation", images=1)
    mask = {"size": [60, 60], "counts": [0, 600, 3000]}
    given = {"i0.png": [{"label": "car", "mask": mask}]}
    owner.call("save_annotations", project=name, annotations=given, confirm=True)
    assert owner.call("get_annotations", project=name, image="i0.png")["annotations"][0]["pixels"] == 600


def test_annotation_sets_and_runs_are_compared(people, org) -> None:
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = _project(owner, org, "IfSets", images=1)
    where = {"project": name, "image": "i0.png"}
    viewer.refused("save_annotation_set", **where, annotations=[BOX], confirm=True)
    assert editor.call("save_annotation_set", **where, annotations=[BOX])["would_start"] is True
    assert editor.call("list_annotation_sets", **where)["sets"] == []
    started = editor.call("save_annotation_set", **where, start="blank", confirm=True)
    assert started["status"] == "draft" and started["objects"] == 0
    editor.refused("save_annotation_set", **where, start="blank", confirm=True)
    editor.refused("save_annotation_set", **where, submit=True, confirm=True)
    done = editor.call("save_annotation_set", **where, annotations=[BOX], submit=True, confirm=True)
    assert (done["id"], done["status"], done["objects"]) == (started["id"], "submitted", 1)

    for label in ("car", "bus"):
        owner.call("write_predictions", **where, predictions=[{**BOX, "label": label, "confidence": 0.8}])
    runs = owner.call("list_runs", project=name)["runs"]
    latest = {run["id"]: owner.call("compare_annotations", **where, run_id=run["id"]) for run in runs}
    assert sorted(c["agreement_incl_ai"] for c in latest.values()) == [0.0, 1.0]
    # One run's proposals are accepted, the other's discarded.
    by_score = sorted(latest, key=lambda run: latest[run]["agreement_incl_ai"])
    wrong, right = by_score
    assert owner.call("discard_predictions", project=name, run_id=wrong)["would_delete"] == 1
    owner.call("discard_predictions", project=name, run_id=wrong, confirm=True)
    assert owner.call("accept_predictions", project=name, images=[], confirm=True)["accepted"] == 0
    assert owner.call("accept_predictions", project=name, run_id=right, confirm=True)["accepted"] == 1
    assert [a["label"] for a in owner.call("get_annotations", **where)["annotations"]] == ["car"]

    viewer.refused("delete_annotation_set", project=name, set_id=done["id"], confirm=True)
    assert (
        owner.call("delete_annotation_set", project=name, set_id=done["id"])["would_delete"]["objects"] == 1
    )
    editor.call("delete_annotation_set", project=name, set_id=done["id"], confirm=True)
    assert editor.call("list_annotation_sets", **where)["sets"] == []


# ------------------------------------------------------- tasks, fields, columns
def test_tasks_fields_and_columns_change_and_go(people, org) -> None:
    owner, viewer = people["owner"], people["viewer"]
    name = _project(owner, org, "IfSchema", images=1)
    owner.call("add_task", project=name, key="weather", type="classification", classes=["sun"])
    renamed = owner.call("update_task", project=name, key="weather", name="Sky", position=0)
    assert renamed["name"] == "Sky"
    assert [t["key"] for t in owner.call("list_tasks", project=name)["tasks"]][0] == "weather"
    owner.refused("update_task", project=name, key="weather")
    owner.refused("update_task", project=name, key="weather", archived=True)
    owner.client.put(
        f"/projects/{name}/images/i0.png/annotations", json={"annotations": [{**BOX, "task": "box"}]}
    )
    assert "archive=true" in owner.refused("delete_task", project=name, key="box")
    assert owner.call("delete_task", project=name, key="box", archive=True)["would"] == "archive"
    assert owner.call("delete_task", project=name, key="box", archive=True, confirm=True)["archived_task"]
    owner.call("update_task", project=name, key="box", archived=False)
    assert owner.call("delete_task", project=name, key="weather")["would"] == "delete"
    owner.call("delete_task", project=name, key="weather", confirm=True)
    assert [t["key"] for t in owner.call("list_tasks", project=name)["tasks"]] == ["box"]

    owner.call("set_attributes", project=name, class_name="car", attributes=[{"key": "note", "type": "text"}])
    read = viewer.call("get_attributes", project=name)["classes"]
    assert {c["name"]: [a["key"] for a in c["attributes"]] for c in read} == {"car": ["note"], "bus": []}
    assert len(viewer.call("get_attributes", project=name, class_name="bus")["classes"]) == 1

    owner.call("add_field", project=name, field={"key": "speed", "type": "number"})
    owner.call(
        "add_column", project=name, column={"name": "Speed", "source": {"type": "field", "field": "speed"}}
    )
    column = owner.call("get_schema", project=name)["schema"]["columns"][0]["key"]
    changed = owner.call("update_column", project=name, key=column, name="km/h", show_in_grid=False)
    assert changed["column"]["name"] == "km/h" and changed["recompute_job_id"] is None
    assert owner.call("update_column", project=name, key=column, format="text")["recompute_job_id"]
    owner.refused("update_column", project=name, key=column)
    for tool, key in (("delete_column", column), ("delete_field", "speed"), ("delete_task", "box")):
        viewer.refused(tool, project=name, key=key, confirm=True)
        people["outsider"].refused(tool, project=name, key=key)
    viewer.refused("update_column", project=name, key=column, name="x")
    viewer.refused("update_task", project=name, key="box", name="x")
    owner.refused("delete_column", project=name, key="nope")
    assert owner.call("delete_column", project=name, key=column)["would_delete"]["name"] == "km/h"
    owner.call("delete_column", project=name, key=column, confirm=True)
    item = owner.call("query_items", project=name)["items"][0]["id"]
    owner.call("write_response", project=name, item_id=item, values={"speed": 12})
    preview = owner.call("delete_field", project=name, key="speed")
    assert preview["dry_run"] and preview["impact"][0]["kind"] == "field_removed"
    assert owner.call("get_schema", project=name)["schema"]["fields"]
    owner.call("delete_field", project=name, key="speed", confirm=True)
    assert not owner.call("get_schema", project=name)["schema"].get("fields")
    owner.refused("delete_field", project=name, key="speed")


def test_a_template_goes_only_once_confirmed(people, org) -> None:
    owner = people["owner"]
    name = _project(owner, org, "IfTemplate", images=0)
    key = owner.call("save_template", name="If template", project=name)["key"]
    assert owner.call("delete_template", key=key)["would_delete"]["name"] == "If template"
    people["outsider"].refused("delete_template", key=key)
    assert owner.call("list_templates", key=key)["template"]["key"] == key
    owner.call("delete_template", key=key, confirm=True)
    owner.refused("list_templates", key=key)


# --------------------------------------------- server, uploads, jobs, the rest
def test_server_info_names_no_secret(people, monkeypatch) -> None:
    monkeypatch.setenv("YOLO_OFFLINE", "true")  # ultralytics, imported for its models, looks for the internet
    found = people["viewer"].call("get_server_info")
    assert found["account"] == {
        "id": found["account"]["id"],
        "username": "ifviewer",
        "email": "ifviewer@if.test",
    }
    assert found["version"] and found["depth_models"] and "detectors" in found["models"]
    assert "api_key" not in json.dumps(found)


def test_uploads_are_inspected_and_discarded(people) -> None:
    editor = people["editor"]
    upload = editor.client.post("/uploads").json()["upload_id"]
    coco = {
        "images": [{"id": 1, "file_name": "a.png", "width": 60, "height": 60}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 3, "bbox": [1, 1, 5, 5]}],
        "categories": [{"id": 3, "name": "Car"}],
    }
    files = [("files", ("a.png", _png(), "image/png")), ("files", ("coco.json", json.dumps(coco).encode()))]
    assert editor.client.post(f"/uploads/{upload}/batch", files=files).status_code == 200
    found = editor.call("inspect_upload", upload_id=upload, classes=["car"])
    assert (found["images"], found["annotation_files"], found["unfinished_files"]) == (1, 1, 0)
    assert found["annotations"]["class_mapping"] == {"Car": "car"}
    assert editor.call("discard_upload", upload_id=upload)["would_discard"]["files"] == 2
    editor.call("inspect_upload", upload_id=upload)
    # Its id gets nobody else in: not another editor, nor the organisation's owner.
    for person in (people["owner"], people["viewer"]):
        project = person.call(
            "create_project", name=f"Own {person.name}", setup_type="Bounding Box", classes=["car"]
        )["name"]
        for tool in ("inspect_upload", "discard_upload"):
            assert "Upload not found" in person.refused(tool, upload_id=upload)
        assert "Upload not found" in person.refused("import_upload", project=project, upload_id=upload)
        assert "Upload not found" in person.refused(
            "create_project", name="Taken", setup_type="Bounding Box", classes=["car"], upload_id=upload
        )
        statuses = {
            person.client.get(f"/uploads/{upload}").status_code,
            person.client.get(f"/uploads/{upload}/annotations").status_code,
            person.client.delete(f"/uploads/{upload}").status_code,
            person.client.post(f"/uploads/{upload}/batch", files=files).status_code,
            person.client.post(f"/projects/{project}/imports", json={"upload_id": upload}).status_code,
            person.client.put(
                f"/uploads/{upload}/chunks", data={"file_id": "a", "chunk_index": 0}, files={"chunk": b"x"}
            ).status_code,
            person.client.post(
                f"/uploads/{upload}/files", data={"file_id": "a", "filename": "a.png", "total_chunks": 1}
            ).status_code,
        }
        assert statuses == {404}
    editor.call("discard_upload", upload_id=upload, confirm=True)
    assert "not found" in editor.refused("inspect_upload", upload_id=upload)
    editor.refused("inspect_upload", upload_id="../../etc")


def test_an_upload_staged_before_they_had_owners_is_its_first_users(people) -> None:
    """Version 1.6 recorded no owner. Whoever staged it goes on; an administrator may look without taking it."""
    from visiofirm.admin import admins, set_admins
    from visiofirm.config import get_settings
    from visiofirm.models.user import get_user_by_username

    editor, viewer, owner = people["editor"], people["viewer"], people["owner"]
    upload = editor.client.post("/uploads").json()["upload_id"]
    editor.client.post(f"/uploads/{upload}/batch", files=[("files", ("a.png", _png(), "image/png"))])
    (get_settings().uploads_dir / upload / ".owner").unlink()
    before = admins()
    set_admins([*before, get_user_by_username("ifowner").id])
    try:
        assert owner.call("inspect_upload", upload_id=upload)["images"] == 1
    finally:
        set_admins(before)
    name = editor.call("create_project", name="IfStaged", setup_type="Bounding Box", classes=["car"])["name"]
    assert editor.call("inspect_upload", upload_id=upload)["images"] == 1
    assert viewer.client.get(f"/uploads/{upload}").status_code == 404
    imported = editor.call("import_upload", project=name, upload_id=upload)
    assert imported["new_images"] == 1 and imported["rejected"] == []


def test_preferences_go_back_to_their_defaults(people) -> None:
    viewer = people["viewer"]
    default = viewer.call("get_preferences")
    viewer.call("set_preferences", crosshair=not default["crosshair"])
    viewer.refused("set_preferences", reset=True, crosshair="no such value")
    assert viewer.call("get_preferences")["crosshair"] != default["crosshair"]
    assert viewer.call("set_preferences", reset=True) == default


def test_an_ocr_project_takes_its_language(people) -> None:
    owner = people["owner"]
    made = owner.call(
        "create_project", name="IfOcr", setup_type="Text Recognition (OCR)", classes=[], ocr_language="fr"
    )
    task = owner.call("list_tasks", project=made["name"])["tasks"][0]
    assert task["config"]["language"] == "fr"


def test_both_export_names_make_the_same_export(people, org) -> None:
    owner, outsider = people["owner"], people["outsider"]
    name = _project(owner, org, "IfExport", images=1)
    owner.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    for tool in ("export_dataset", "export"):
        assert owner.call(tool, project=name, format="COCO")["format"] == "COCO"
        assert owner.call(tool, project=name, tasks={"box": "YOLO"})["download_url"]
        assert "format" in owner.refused(tool, project=name)
        outsider.refused(tool, project=name, format="COCO")


def test_a_depth_batch_runs_as_a_job_its_owner_alone_can_follow(people, org, monkeypatch) -> None:
    estimated = []
    monkeypatch.setattr(
        "visiofirm.services.depth.estimate_for_image",
        lambda repo, path, **how: estimated.append((Path(path).name, how["model"])),
    )
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = _project(owner, org, "IfDepth", "3D Bounding Box")
    editor.refused("estimate_depth", project=name)
    editor.refused("estimate_depth", project=name, image="i0.png", all_images=True)
    viewer.refused("estimate_depth", project=name, all_images=True)
    missing = editor.refused("estimate_depth", project=name, image="missing.png")
    assert (
        missing == 'Image not found in project {"project": "IfDepth", "image": "missing.png"}'
    )  # no folders
    job = editor.call("estimate_depth", project=name, all_images=True, model="moge-2-vits")["job_id"]
    assert "not found" in owner.refused("wait_job", job_id=job)
    assert "not found" in owner.refused("cancel_job", job_id=job)
    done = editor.call("wait_job", job_id=job, timeout=20)
    assert done["state"] == "completed" and done["result"] == {"estimated": 2, "failed": 0}
    assert sorted(estimated) == [("i0.png", "moge-2-vits"), ("i1.png", "moge-2-vits")]


def test_a_scene_is_converted_again_and_levelled(people, org) -> None:
    from scene_fixtures import ply_bytes, room

    from visiofirm.services import scenes

    if scenes.missing_modules():
        pytest.skip("the scenes extra is not installed")
    owner, viewer = people["owner"], people["viewer"]
    points, colours = room(4000)
    upload = owner.client.post("/uploads").json()["upload_id"]
    scan = ("files", ("room.ply", ply_bytes(points, colours), "application/octet-stream"))
    owner.client.post(f"/uploads/{upload}/batch", files=[scan])
    made = owner.call(
        "create_project", name="IfScene", setup_type="3D Scene", classes=["crate"], org=org, upload_id=upload
    )
    name = made["name"]
    where = {"project": name, "image": "room.ply"}
    viewer.refused("convert_scene", **where)
    deadline = time.time() + 30  # the import converts it first, and one job at a time may
    while not owner.client.get(f"/projects/{name}/scenes/room.ply").json()["ready"]:
        assert time.time() < deadline
        time.sleep(0.05)
    job = owner.call("convert_scene", **where, up_axis="+z")["job_id"]
    assert owner.call("wait_job", job_id=job, timeout=60)["state"] == "completed"
    viewer.refused("set_scene_up", **where, up="flip")
    assert owner.call("set_scene_up", **where, up="+y")["up_axis"] == "+y"


# ------------------------------------------------------------ the options the API has
def _etag(person: Person, project: str, image: str = "i0.png") -> str:
    return person.call("get_annotations", project=project, image=image)["etag"]


def test_final_annotations_take_a_draft_an_etag_and_an_origin(people, org) -> None:
    owner, editor = people["owner"], people["editor"]
    name = _project(owner, org, "IfOptions")
    proposed = {"project": name, "predictions": {"i0.png": [{**BOX, "confidence": 0.5}]}}
    assert editor.call("save_annotations", **proposed, origin="model:mine", confirm=True)["predictions"] == 1
    seen = editor.call("get_annotations", project=name, image="i0.png")
    assert seen["predictions"][0]["origin"] == "model:mine"

    draft = {"project": name, "annotations": {"i0.png": [BOX]}, "draft": True}
    assert editor.call("save_annotations", **draft)["would_mark_reviewed"] is False
    editor.call("save_annotations", **draft, confirm=True)
    after = editor.call("get_annotations", project=name, image="i0.png")
    assert after["reviewed"] is False and len(after["annotations"]) == 1

    # One image changed since it was read: neither is written, and the dry run says so already.
    stale = {"i0.png": _etag(editor, name, "i0.png"), "i1.png": _etag(editor, name, "i1.png")}
    editor.call("save_annotations", project=name, annotations={"i1.png": [BOX]}, confirm=True)
    both = {"project": name, "annotations": {"i0.png": [], "i1.png": []}, "if_match": stale}
    for confirm in (False, True):
        assert "changed since" in editor.refused("save_annotations", **both, confirm=confirm)
    assert len(editor.call("get_annotations", project=name, image="i0.png")["annotations"]) == 1
    unknown = {"project": name, "annotations": {"i0.png": []}, "if_match": {"i1.png": "x"}}
    assert "if_match" in editor.refused("save_annotations", **unknown, confirm=True)
    # A branch is refused where the API refuses it, by the same check.
    elsewhere = {"project": name, "annotations": {"i0.png": []}, "ref": "experiment"}
    for confirm in (False, True):
        editor.refused("save_annotations", **elsewhere, confirm=confirm)
    body = {"annotations": {"i0.png": []}, "ref": "experiment"}
    assert editor.client.post(f"/projects/{name}/annotations/batch", json=body).status_code in (402, 403, 404)


def test_predictions_join_a_run_and_one_annotation_goes_by_its_etag(people, org) -> None:
    owner, editor = people["owner"], people["editor"]
    name = _project(owner, org, "IfRuns")
    where = {"project": name, "image": "i0.png"}
    editor.call("write_predictions", **where, predictions=[{**BOX, "confidence": 0.4}], origin="model:a")
    run = editor.call("list_runs", project=name)["runs"][0]
    editor.call(
        "write_predictions",
        project=name,
        image="i1.png",
        predictions=[BOX],
        run_id=run["id"],
        origin="model:a",
    )
    assert len(editor.call("list_runs", project=name)["runs"]) == 1
    seen = editor.call("get_annotations", **where)
    one = {"project": name, "annotation_id": seen["predictions"][0]["id"]}
    moved = editor.call("update_annotation", **one, confidence=0.9, if_match=seen["etag"])["updated"]
    assert moved["confidence"] == 0.9
    for confirm in (False, True):
        assert "changed since" in editor.refused(
            "delete_annotation", **one, if_match=seen["etag"], confirm=confirm
        )
    assert "extra" in editor.refused("update_annotation", **one, text_meta={"nonsense": 1}).lower()
    editor.call("delete_annotation", **one, if_match=_etag(editor, name), confirm=True)


def test_a_video_is_saved_tracked_and_cleared_by_frame(people, org, tmp_path) -> None:
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    _clip(tmp_path / "road.mp4")
    upload = owner.client.post("/uploads").json()["upload_id"]
    clip = ("files", ("road.mp4", (tmp_path / "road.mp4").read_bytes(), "video/mp4"))
    owner.client.post(f"/uploads/{upload}/batch", files=[clip])
    made = owner.call(
        "create_project",
        name="IfVideo",
        setup_type="Video Detection",
        classes=["car", "bus"],
        org=org,
        upload_id=upload,
    )
    name = made["name"]
    video = owner.call("list_videos", project=name)["videos"][0]["video_id"]
    where = {"project": name, "video_id": video}
    first = {**where, "frame": 0, "annotations": [{"label": "car", "bbox": [10, 40, 30, 30]}]}
    viewer.refused("set_frame_annotations", **first, confirm=True)

    def frame(number: int) -> dict:
        return editor.call("get_frame_annotations", **where, frame=number)

    preview = editor.call("set_frame_annotations", **first)
    assert preview["dry_run"] and frame(0)["annotations"] == []
    editor.call("set_frame_annotations", **first, confirm=True)
    last = {**where, "frame": 4, "annotations": [{"label": "car", "bbox": [30, 40, 30, 30]}]}
    editor.call("set_frame_annotations", **last, confirm=True)
    for number in (-1, 10_000):
        for confirm in (False, True):
            editor.refused("set_frame_annotations", **{**first, "frame": number}, confirm=confirm)

    tracking = {**where, "start_frame": 0, "end_frame": 4, "method": "interpolate"}
    job = editor.call("track_video", **tracking, bbox_padding_px=5, output_type="bbox")["job_id"]
    assert editor.call("wait_job", job_id=job, timeout=60)["state"] == "completed"
    followed = frame(2)["predictions"][0]
    assert followed["bbox"] == pytest.approx([15, 35, 40, 40], abs=0.6)
    (span,) = editor.call("get_video_tracks", **where)["tracked"]
    assert span["label"] == "car" and span["origin"] == "tracker:interpolate"

    tracked = {key: followed[key] for key in ("label", "bbox", "confidence", "track_id") if key in followed}
    # A draft keeps the predictions it is given as such; a save settles them.
    work = {**where, "frame": 2, "annotations": [{"label": "car", "bbox": [1, 1, 9, 9]}, tracked]}
    kept = editor.call("set_frame_annotations", **work, draft=True, confirm=True)
    assert kept["saved"] == 2 and len(frame(2)["predictions"]) == 1
    editor.call("set_frame_annotations", **work, confirm=True)
    assert frame(2)["predictions"] == []

    span = {**where, "start_frame": 1, "end_frame": 3}
    counted = editor.call("delete_annotations", **span)
    assert counted["would_delete"] == 4 and len(frame(1)["predictions"]) == 1
    assert editor.call("delete_annotations", **span, confirm=True)["deleted"] == 4
    assert [len(frame(n)["annotations"]) for n in (0, 2, 4)] == [1, 0, 1]
    assert editor.call("delete_annotations", **span, confirm=True)["deleted"] == 0


def test_the_models_are_told_every_option(people, org, monkeypatch) -> None:
    from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D
    from visiofirm.services import click_segment, depth, detect, preannotate

    told: dict[str, dict] = {}

    def answering(key: str, answer):
        def stub(*args, **how):
            told[key] = {**how, "args": args}
            return answer

        return stub

    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9), confidence=0.8)
    mask = np.zeros((60, 60), dtype=bool)
    mask[10:30, 20:50] = True
    clicked = click_segment.ClickResult(mask=mask, score=0.9, backend="stub")
    lifted = Box3D(cx=0.1, cy=0.2, cz=3.0, length=1.0, width=0.8, height=0.5, yaw=0.3)
    monkeypatch.setattr(detect, "detect", answering("detect", [box]))
    monkeypatch.setattr(preannotate, "run_preannotation", answering("run", {"processed": 0}))
    monkeypatch.setattr(click_segment.SEGMENTER, "click", answering("click", clicked))
    for lift in ("lift_object", "lift_mask", "lift_rect"):
        monkeypatch.setattr(depth, lift, answering(lift, lifted))
    owner = people["owner"]
    name = _project(owner, org, "IfModels", "3D Bounding Box")
    where = {"project": name, "image": "i0.png"}

    owner.call("detect", **where, mode="custom-model", model="mine.pt", device="cpu", box_threshold=0.4)
    assert {k: told["detect"][k] for k in ("mode", "model", "device", "box_threshold")} == {
        "mode": "custom-model",
        "model": "mine.pt",
        "device": "cpu",
        "box_threshold": 0.4,
    }
    owner.refused("detect", **where, device="toaster")
    job = owner.call("run_preannotation", project=name, device="cpu", segmenter="sam2.1-base")["job_id"]
    assert owner.call("wait_job", job_id=job, timeout=20)["state"] == "completed"
    request = told["run"]["args"][1]
    assert (request.device, request.segmenter, request.box_threshold) == ("cpu", "sam2.1-base", 0.25)

    point = {"points": [[25, 20]]}
    found = owner.call(
        "segment", **where, **point, mask=True, box3d=True, model="moge-2-vits", whole_object=False
    )
    assert told["click"]["whole_object"] is False and told["lift_object"]["model"] == "moge-2-vits"
    assert found["box3d"]["cz"] == 3.0 and found["mask"]["size"] == [60, 60]
    assert sum(found["mask"]["counts"][1::2]) == 600 and found["bbox"][:2] == [20, 10]
    owner.call("segment", **where, **point)
    assert told["click"]["whole_object"] is True
    assert "one label per point" in owner.refused("segment", **where, **point, labels=[1, 0])

    outline = [[10, 10], [40, 10], [40, 40]]
    rectangle = {**where, "bbox": [10, 10, 30, 30]}
    owner.call("lift_box3d", **rectangle, polygon=outline, model="moge-2-vits", device="cpu")
    assert told["lift_mask"]["args"][2] == [(10.0, 10.0), (40.0, 10.0), (40.0, 40.0)]
    assert told["lift_mask"]["device"] == "cpu" and told["lift_mask"]["model"] == "moge-2-vits"
    owner.call("lift_box3d", **rectangle, fit_to_object=False, device="cpu")
    assert told["lift_rect"]["device"] == "cpu"
    kept = owner.call("lift_box3d", **rectangle, polygon=outline, save_as_prediction="car", confidence=0.5)
    assert kept["saved_as_prediction"] == 1
    stored = owner.call("get_annotations", **where)["predictions"][0]
    assert stored["box3d"]["yaw"] == 0.3 and stored["confidence"] == 0.5


def test_a_depth_map_is_shown_and_its_camera_follows_the_lens(people, org, monkeypatch) -> None:
    from visiofirm.inference import depth

    asked = []

    def estimate(image, *, model, device=None):
        asked.append((model, device))
        return depth.DepthMap(np.linspace(1, 9, 3600, dtype=np.float32).reshape(60, 60), model)

    owner, viewer = people["owner"], people["viewer"]
    name = _project(owner, org, "IfLens", "3D Bounding Box", images=1)
    monkeypatch.setattr(depth, "estimate", estimate)
    where = {"project": name, "image": "i0.png"}
    out = viewer.answer("estimate_depth", **where, device="cpu", hfov=90, preview=True, model="moge-2-vits")
    assert not out["isError"], out["content"]
    assert asked == [("moge-2-vits", "cpu")]
    camera = out["structuredContent"]["camera"]
    assert camera["fx"] == pytest.approx(30) and camera["cx"] == pytest.approx(30, abs=1)
    picture = next(part for part in out["content"] if part["type"] == "image")
    assert picture["mimeType"] == "image/png"
    wide = viewer.call("estimate_depth", **where, hfov=120, model="moge-2-vits")["camera"]
    assert wide["fx"] < camera["fx"] and len(asked) == 1  # the same map, from the cache


def test_versions_are_tagged_and_committed_by_the_same_rules_as_the_api(people, org) -> None:
    from visiofirm.api.deps import open_project
    from visiofirm.models.user import get_user_by_username
    from visiofirm.services import versioning

    owner, editor = people["owner"], people["editor"]
    name = _project(owner, org, "IfVersions")
    editor.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    assert editor.call("list_commits", project=name)["uncommitted_images"] > 0
    made = editor.call("commit", project=name, message="One")
    history = editor.call("list_commits", project=name)
    assert history["uncommitted_images"] == 0 and history["commits"][0]["sha"] == made["sha"]
    editor.refused("commit", project=name, message="Nothing new")
    assert editor.call("commit", project=name, message="Again", allow_empty=True)["sha"] != made["sha"]
    assert editor.call("list_commits", project=name, ref=made["sha"])["uncommitted_images"] is None
    body = {"name": "v1", "protected": True}
    assert editor.client.post(f"/projects/{name}/versions/tags", json=body).status_code >= 400
    editor.refused("create_tag", project=name, **body)
    assert editor.call("create_tag", project=name, name="v1")["name"] == "v1"

    # A protected main asks for the right to administer the project; the tool asked for none.
    repo = open_project(name, get_user_by_username("ifowner"), write=True)
    versioning._set_ref(repo, versioning.MAIN, "branch", versioning.head(repo), protected=True)
    body = {"message": "Sneaked in", "allow_empty": True}
    writer = _with_token(owner, scopes=("read", "write"))
    assert writer.client.post(f"/projects/{name}/versions/commits", json=body).status_code == 403
    writer.refused("commit", project=name, **body)
    owner.call("commit", project=name, **body)


def test_lists_and_places_are_narrowed(people, org) -> None:
    owner, editor = people["owner"], people["editor"]
    name = _project(owner, org, "IfPlaces")
    for image in ("i0.png", "i1.png"):
        editor.call("flag_for_review", project=name, image=image, reason=f"See {image}")
    flags = editor.call("list_flags", project=name, image="i1.png")["flags"]
    assert [flag["reason"] for flag in flags] == ["See i1.png"]
    for key, position in (("second", None), ("first", 0)):
        place = {} if position is None else {"position": position}
        owner.call("add_field", project=name, field={"key": key, "type": "text"}, **place)
    assert [f["key"] for f in owner.call("get_schema", project=name)["schema"]["fields"]] == [
        "first",
        "second",
    ]
