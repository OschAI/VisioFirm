"""What reaches outside or cannot be taken back is asked about first, and a dry run refuses what the call would."""

from __future__ import annotations

import pytest

from tests.assistant.people import Person, new_project
from visiofirm.agent import tools
from visiofirm.agent.tools.confirming import check_flags
from visiofirm.errors import ValidationFailed

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_every_tool_that_changes_something_outward_asks_first() -> None:
    found = {tool.name: tool for tool in tools.every_tool(None)}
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
        new_project(owner, org, "IfConfirm")
    for tool, arguments in (
        ("delete_images", {"project": "IfConfirm", "images": ["i0.png"]}),
        ("bulk_images", {"project": "IfConfirm", "action": "delete", "images": ["i0.png"]}),
        ("remove_member", {"org": org, "member": "walkviewer"}),
        ("set_schema", {"project": "IfConfirm", "document": {"tasks": []}}),
    ):
        assert "confirm must be true or false" in owner.refused(tool, **arguments, confirm=said), tool
    assert len(owner.call("list_images", project="IfConfirm")["images"]) == 2
    assert "walkviewer" in {m["username"] for m in owner.call("list_orgs", org=org)["members"]}


def test_every_boolean_argument_refuses_what_is_not_one(people) -> None:
    """For each tool's each boolean argument; the refusal comes before the tool runs."""
    checked = 0
    for tool in tools.every_tool(None):
        flags = [key for key, found in tool.schema()["properties"].items() if found.get("type") == "boolean"]
        for flag in flags:
            with pytest.raises(ValidationFailed, match=f"{flag} must be true or false"):
                check_flags(tool, {flag: "false"})
            check_flags(tool, {flag: False})
            checked += 1
    assert checked > 60


def test_a_dry_run_refuses_what_the_real_call_would(people, org, receiver) -> None:
    """A dry run that promises the impossible has a person approve it first. Every destructive tool is here."""
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.versions import refs

    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = new_project(owner, org, "IfRefuses")
    flat = {"project": name, "images": ["i0.png"]}
    owner.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    owner.call("commit", project=name, message="first")
    refs.create_tag(ProjectRepository.open(project_root(name)), "kept", protected=True)
    hook = owner.client.post("/webhooks", json={"project": name, "url": receiver.url}).json()["id"]
    personal = next(o["slug"] for o in owner.call("list_orgs")["orgs"] if o["personal"])
    no_place = {"label": "car"}
    refused: dict[str, list[tuple[Person, dict[str, object]]]] = {
        "delete_annotation": [(owner, {"project": name, "annotation_id": 10**8})],
        "delete_annotations": [(owner, {"project": name}), (viewer, flat)],
        "relabel_annotations": [(owner, {**flat, "to": "no such class"})],
        "accept_predictions": [(viewer, flat)],
        "discard_predictions": [(viewer, flat)],
        "delete_track": [
            (owner, {"project": name, "track_id": 10**8}),
            (viewer, {"project": name, "track_id": 1}),
        ],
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
            (editor, {"project": name, "user": "walkeditor"}),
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
        "set_member": [(owner, {"org": personal, "member": "walkviewer", "role": "viewer"})],
        "remove_member": [(owner, {"org": org, "member": "walkoutsider"})],
        "invite_member": [(owner, {"org": org, "email": "walkviewer@walk.test"})],
        "cancel_invitation": [(owner, {"org": org, "invitation_id": 10**8})],
        "discard_upload": [(owner, {"upload_id": "0" * 32})],
    }
    destructive = {tool.name for tool in tools.every_tool(None) if tool.destructive and not tool.admin}
    assert destructive == set(refused)
    for tool, calls in refused.items():
        for person, arguments in calls:
            told = [person.refused(tool, **arguments, confirm=confirm) for confirm in (False, True)]
            assert told[0] == told[1], (tool, arguments, told)
    assert not receiver.requests
    assert len(owner.call("get_annotations", project=name, image="i0.png")["annotations"]) == 1


def test_a_dry_run_of_an_administrators_action_is_refused_like_the_action(people) -> None:
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import get_user_by_username

    owner, before = people["owner"], admins()
    set_admins([get_user_by_username("walkowner").id])
    try:
        for action in ("disable", "remove_admin"):
            asked = {"username": "walkowner", "action": action}
            told = [owner.refused("admin_user_action", **asked, confirm=c) for c in (False, True)]
            assert told[0] == told[1]
        assert owner.call("admin_user_action", username="walkviewer", action="disable")["would"] == "disable"
        assert people["viewer"].call("list_projects")  # still enabled
    finally:
        set_admins(before)
