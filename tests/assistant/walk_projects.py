"""The walk through the tools for what a project is: its settings, classes, tasks, schema, members and webhooks."""

from __future__ import annotations

from tests.assistant.people import Person, new_project, png, upload
from tests.assistant.shapes import Recorder
from visiofirm.services import class_policy
from visiofirm.services.class_policy import ClassLock


def projects(do: Recorder, people: dict[str, Person], org: str) -> None:
    owner = people["owner"]
    files = {"a_png": png(9), "b_png": png(90)}
    how = {"setup_type": "Bounding Box", "classes": ["car"], "org": org}
    name = do(owner, "create_project", name="WalkMade", **how, upload_id=upload(owner, **files))["name"]
    do(owner, "import_upload", project=name, upload_id=upload(owner, c_png=png(120)))
    do(owner, "get_project_settings", project=name)
    do(owner, "update_project_settings", project=name, description="Harbour", labeling_guide="Tight boxes")
    do(owner, "set_labeling_guide", project=name, guide="Boxes touch the object.")
    do(owner, "set_class_style", project=name, **{"class": "car"}, stroke_color="#ff0000", hotkey="c")
    do(owner, "set_project_visibility", project=name, visibility="private")
    do(owner, "archive_project", project=name)
    owner.call("archive_project", project=name, archived=False, confirm=True)
    do(owner, "transfer_project", project=name, user=people["owner"].name)
    do(owner, "delete_project", project=name)
    do(owner, "create_sample_project", org=org)


def classes(do: Recorder, people: dict[str, Person], org: str) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "WalkClasses", images=1)
    do(owner, "add_classes", project=name, classes=["van", "tram"])
    do(owner, "rename_class", project=name, name="tram", new_name="train")
    do(owner, "merge_classes", project=name, sources=["van"], target="car")
    do(owner, "reorder_classes", project=name, classes=["train", "bus", "car"])
    do(owner, "delete_class", project=name, name="train", delete_annotations=True)
    note = {"key": "note", "type": "text"}
    do(owner, "set_attributes", project=name, class_name="car", attributes=[note], hotkey="c")
    do(owner, "get_attributes", project=name)
    do(owner, "list_annotation_types")
    lock = ClassLock("The class list is locked.", ask=lambda edit: 1)
    class_policy.LOCKS.append(lambda repo, who: lock if repo.folder == name else None)
    do(owner, "request_class_change", project=name, change={"action": "add", "classes": ["van"]})
    class_policy.LOCKS.pop()
    do(owner, "add_task", project=name, key="weather", type="classification", classes=["sun"])
    do(owner, "update_task", project=name, key="weather", name="Sky")
    do(owner, "list_tasks", project=name)
    do(owner, "delete_task", project=name, key="weather")


def schemas(do: Recorder, people: dict[str, Person], org: str) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "WalkSchema", images=1)
    do(owner, "add_field", project=name, field={"key": "speed", "type": "number"})
    column = {"name": "Speed", "source": {"type": "field", "field": "speed"}}
    key = do(owner, "add_column", project=name, column=column)["column"]["key"]
    until = owner.call("query_items", project=name)["items"][0]["id"]
    do(owner, "write_response", "checked only", project=name, item_id=until, values={}, validate_only=True)
    do(owner, "write_response", project=name, item_id=until, values={"speed": 12})
    do(owner, "get_response", project=name, item_id=until)
    do(owner, "set_meta", project=name, item_id=until, meta={"site": "Rotterdam"})
    do(owner, "set_meta", "of many", project=name, items={"i0.png": {"site": "Ghent"}})
    schema = do(owner, "get_schema", project=name)["schema"]
    do(owner, "set_schema", project=name, document=schema, dry_run=True)
    do(owner, "set_schema", "to be confirmed", project=name, document={**schema, "fields": []})
    do(owner, "update_column", project=name, key=key, name="km/h")
    do(owner, "delete_column", project=name, key=key)
    do(owner, "delete_field", project=name, key="speed")
    template = do(owner, "save_template", name="Walk template", project=name)["key"]
    do(owner, "list_templates")
    do(owner, "list_templates", "one", key=template)
    do(owner, "create_project_from_template", template=template, name="WalkFromTemplate", org=org)
    do(owner, "delete_template", key=template)


def organisations(do: Recorder, people: dict[str, Person], url: str) -> None:
    owner = people["owner"]
    slug = do(owner, "create_org", name="Walk Lab")["slug"]
    do(owner, "set_member", org=slug, member=people["viewer"].name, role="viewer")
    do(owner, "remove_member", org=slug, member=people["viewer"].name)
    do(owner, "invite_member", org=slug, email="walker@walk.test")
    do(owner, "list_orgs")
    invited = do(owner, "list_orgs", "one", org=slug)["invitations"][0]["id"]
    do(owner, "cancel_invitation", org=slug, invitation_id=invited)
    hook = do(owner, "create_webhook", org=slug, url=url)["id"]
    do(owner, "update_webhook", webhook_id=hook, name="Mine")
    do(owner, "send_webhook", webhook_id=hook)
    do(owner, "list_webhooks", org=slug)
    do(owner, "list_webhook_deliveries", webhook_id=hook)
    do(owner, "delete_webhook", webhook_id=hook)


def own_things(do: Recorder, people: dict[str, Person]) -> None:
    owner = people["owner"]
    do(owner, "get_preferences")
    do(owner, "set_preferences", reset=True)
    do(owner, "get_server_info")
    waiting = upload(owner, a_png=png())
    do(owner, "inspect_upload", upload_id=waiting, classes=["car"])
    do(owner, "discard_upload", upload_id=waiting)


def administration(do: Recorder, people: dict[str, Person], org: str) -> None:
    from visiofirm.observability.incidents import places, recording

    admin = people["admin"]
    wall = RuntimeError("walked into")
    incident = recording.record_exception("agent", wall, culprit="walk", where=places.Where())
    do(admin, "admin_overview", org=org)
    do(admin, "admin_users", search=people["owner"].name)
    do(admin, "admin_orgs")
    do(admin, "admin_projects")
    do(admin, "admin_storage")
    do(admin, "admin_audit", limit=1)
    do(admin, "admin_set_signup", mode="open")
    do(admin, "admin_user_action", username=people["outsider"].name, action="sign_out_everywhere")
    do(admin, "list_incidents", limit=1)
    do(admin, "get_incident", incident=incident, events=1)
    do(admin, "set_incident_status", incident=incident, status="resolved")
