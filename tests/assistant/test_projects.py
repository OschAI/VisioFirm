"""What a project is made of and what is kept of it: tasks, fields, templates, exports and versions."""

from __future__ import annotations

import pytest

from tests.assistant.people import new_project

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_tasks_fields_and_columns_change_and_go(people, org) -> None:
    owner, viewer = people["owner"], people["viewer"]
    name = new_project(owner, org, "IfSchema", images=1)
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
    name = new_project(owner, org, "IfTemplate", images=0)
    key = owner.call("save_template", name="If template", project=name)["key"]
    assert owner.call("delete_template", key=key)["would_delete"]["name"] == "If template"
    people["outsider"].refused("delete_template", key=key)
    assert owner.call("list_templates", key=key)["template"]["key"] == key
    owner.call("delete_template", key=key, confirm=True)
    owner.refused("list_templates", key=key)


def test_an_ocr_project_takes_its_language(people) -> None:
    owner = people["owner"]
    made = owner.call(
        "create_project", name="IfOcr", setup_type="Text Recognition (OCR)", classes=[], ocr_language="fr"
    )
    task = owner.call("list_tasks", project=made["name"])["tasks"][0]
    assert task["config"]["language"] == "fr"


def test_both_export_names_make_the_same_export(people, org) -> None:
    owner, outsider = people["owner"], people["outsider"]
    name = new_project(owner, org, "IfExport", images=1)
    owner.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    for tool in ("export_dataset", "export"):
        assert owner.call(tool, project=name, format="COCO")["format"] == "COCO"
        assert owner.call(tool, project=name, tasks={"box": "YOLO"})["download_url"]
        assert "format" in owner.refused(tool, project=name)
        outsider.refused(tool, project=name, format="COCO")


def test_versions_are_tagged_and_committed_by_the_same_rules_as_the_api(people, org) -> None:
    from visiofirm.accounts.access import open_project
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.services.versions import refs

    owner, editor = people["owner"], people["editor"]
    name = new_project(owner, org, "IfVersions")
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
    repo = open_project(name, get_user_by_username("walkowner"), write=True)
    refs.set_protected(repo, refs.MAIN, "branch", True)
    body = {"message": "Sneaked in", "allow_empty": True}
    writer = owner.with_token(scopes=("read", "write"))
    assert writer.client.post(f"/projects/{name}/versions/commits", json=body).status_code == 403
    writer.refused("commit", project=name, **body)
    owner.call("commit", project=name, **body)


def test_lists_and_places_are_narrowed(people, org) -> None:
    owner, editor = people["owner"], people["editor"]
    name = new_project(owner, org, "IfPlaces")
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
