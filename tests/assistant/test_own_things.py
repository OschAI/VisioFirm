"""The server's description, uploads and preferences of the caller."""

from __future__ import annotations

import json

import pytest

from tests.assistant.people import png

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_server_info_names_no_secret(people, monkeypatch) -> None:
    monkeypatch.setenv("YOLO_OFFLINE", "true")  # ultralytics, imported for its models, looks for the internet
    found = people["viewer"].call("get_server_info")
    assert found["account"] == {
        "id": found["account"]["id"],
        "username": "walkviewer",
        "email": "walkviewer@walk.test",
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
    files = [("files", ("a.png", png(), "image/png")), ("files", ("coco.json", json.dumps(coco).encode()))]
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
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.config import get_settings

    editor, viewer, owner = people["editor"], people["viewer"], people["owner"]
    upload = editor.client.post("/uploads").json()["upload_id"]
    editor.client.post(f"/uploads/{upload}/batch", files=[("files", ("a.png", png(), "image/png"))])
    (get_settings().uploads_dir / upload / ".owner").unlink()
    before = admins()
    set_admins([*before, get_user_by_username("walkowner").id])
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
    default = viewer.call("set_preferences", reset=True)  # another file may have set some
    viewer.call("set_preferences", crosshair=not default["crosshair"])
    viewer.refused("set_preferences", reset=True, crosshair="no such value")
    assert viewer.call("get_preferences")["crosshair"] != default["crosshair"]
    assert viewer.call("set_preferences", reset=True) == default
