"""Class hotkeys: checked against their editor, carried with the project, and changed at once."""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import keyboard_fixtures
import pytest
from keyboard_fixtures import _video

from tests.test_annotation_sets import BOX, _png
from visiofirm import shortcuts

api = keyboard_fixtures.api

pytestmark = pytest.mark.slow


# ----------------------------------------------------------------------- the API
def test_class_hotkeys_are_checked_against_their_editor(api) -> None:
    client, who = api
    lead = who["keylead"]
    path = "projects/Keyed/classes/{}/schema"

    def put(name: str, hotkey: str | None) -> httpx.Response:
        return client.put(path.format(name), json={"hotkey": hotkey}, headers=lead)

    assert put("car", "C").json()["hotkey"] == "c"
    assert "already picks “car”" in put("dog", "c").json()["detail"]
    assert "Rectangle" in put("dog", "r").json()["detail"]
    for bad in ("ctrl+c", "0", "f5", "é"):
        assert put("dog", bad).status_code == 400, bad
    # A brush is not in a box project's editor, so its key is free here.
    assert put("dog", "b").json()["hotkey"] == "b"
    assert put("bus", "shift+3").json()["hotkey"] == "shift+3"
    # Omitted, it stays; the class keeps it when it is renamed.
    kept = client.put(
        path.format("car"), json={"attributes": [{"key": "occluded", "type": "bool"}]}, headers=lead
    )
    assert kept.json()["hotkey"] == "c"
    client.post("projects/Keyed/classes/car/rename", json={"new_name": "auto"}, headers=lead)
    assert client.get(path.format("auto"), headers=lead).json()["hotkey"] == "c"
    client.post("projects/Keyed/classes/auto/rename", json={"new_name": "car"}, headers=lead)
    assert put("bus", None).json()["hotkey"] is None
    assert client.put(path.format("car"), json={"hotkey": "q"}, headers=who["keyview"]).status_code == 403


def test_the_schema_document_carries_class_hotkeys(api) -> None:
    client, lead = api[0], api[1]["keylead"]
    client.put("projects/Keyed/classes/car/schema", json={"hotkey": "c"}, headers=lead)
    document = client.get("projects/Keyed/schema", headers=lead).json()
    classes = document["tasks"][0]["classes"]
    assert (classes[0]["name"], classes[0]["hotkey"], classes[2]["hotkey"]) == ("car", "c", None)

    def put(**change) -> httpx.Response:
        return client.put("projects/Keyed/schema", json={"document": document, **change}, headers=lead)

    classes[2]["hotkey"] = "Shift+2"
    document["fields"] = [{"key": "night", "type": "bool", "hotkey": "shift+2"}]
    clash = put(dry_run=True)
    assert clash.status_code == 400 and "field “night”" in clash.json()["detail"]
    classes[2]["hotkey"] = "Shift+B"
    assert put().status_code == 200
    again = client.get("projects/Keyed/schema", headers=lead).json()
    assert again["tasks"][0]["classes"][2]["hotkey"] == "shift+b"
    tasks = client.get("projects/Keyed/tasks", headers=lead).json()
    assert tasks[0]["class_schemas"]["bus"]["hotkey"] == "shift+b"


def test_a_class_that_hides_a_persons_key_is_a_warning(api) -> None:
    client, who = api
    me = who["keyann"]
    found = client.patch("me/shortcuts", json={"shortcuts": {"view.grid": ["c"]}}, headers=me).json()
    assert [(w["action"], w["key"], w["project"], w["class_name"]) for w in found["warnings"]] == [
        ("view.grid", "c", "Keyed", "car")
    ]
    # Not where the action is absent: a brush has no place in a box project.
    other = client.put("me/shortcuts", json={"shortcuts": {"tool.brush": ["c"]}}, headers=me).json()
    assert other["warnings"] == []
    client.put("me/shortcuts", json={"shortcuts": {}}, headers=me)


def test_the_class_style_tool_sets_a_hotkey(api) -> None:
    client, who = api
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.agent.tools import ToolContext, call

    args = {"project": "Keyed", "class": "dog", "hotkey": "d"}
    result = call(ToolContext(user=get_user_by_username("keylead")), "set_class_style", args)
    assert not result.is_error, result
    assert result.data["hotkey"] == "d"
    found = client.get("projects/Keyed/classes/dog/schema", headers=who["keylead"]).json()
    assert found["hotkey"] == "d"


def test_a_video_has_every_task_in_hand_at_once(api) -> None:
    client, who = api
    lead = who["keylead"]
    path = _video(client, lead, "KeyFilm")
    box = client.get(f"{path}/tasks", headers=lead).json()[0]["key"]

    def put(task: str, name: str, hotkey: str) -> httpx.Response:
        url = f"{path}/classes/{name}/schema?task={task}"
        return client.put(url, json={"hotkey": hotkey}, headers=lead)

    # M marks an event and I starts a segment, whatever task the class is of.
    assert "Mark an event" in put(box, "car", "m").json()["detail"]
    assert put(box, "car", "i").status_code == 400
    assert put(box, "car", "c").json()["hotkey"] == "c"
    # Only the classes the video editor lists can be picked by a key.
    refused = put("events", "goal", "c")
    assert refused.status_code == 400 and "only those have a key" in refused.json()["detail"]

    document = client.get(f"{path}/schema", headers=lead).json()
    document["tasks"][1]["classes"][0]["hotkey"] = "g"
    assert client.put(f"{path}/schema", json={"document": document}, headers=lead).status_code == 400


def test_a_task_that_brings_its_keys_to_a_video_is_refused(api) -> None:
    client, who = api
    lead = who["keylead"]
    body = {"name": "KeyClip", "setup_type": "Video Detection", "classes": ["car"]}
    client.post("projects", json=body, headers=lead)
    path = "projects/KeyClip"
    key = client.put(f"{path}/classes/car/schema", json={"hotkey": "m"}, headers=lead)
    assert key.json()["hotkey"] == "m"  # no event task yet: M does nothing else here
    events = {"key": "events", "type": "event", "name": "Events", "classes": ["goal"]}
    refused = client.post(f"{path}/tasks", json=events, headers=lead)
    assert refused.status_code == 400 and "Mark an event" in refused.json()["detail"]

    client.put(f"{path}/classes/car/schema", json={"hotkey": None}, headers=lead)
    assert client.post(f"{path}/tasks", json=events, headers=lead).status_code == 201
    assert client.patch(f"{path}/tasks/events", json={"archived": True}, headers=lead).status_code == 200
    client.put(f"{path}/classes/car/schema", json={"hotkey": "m"}, headers=lead)
    back = client.patch(f"{path}/tasks/events", json={"archived": False}, headers=lead)
    assert back.status_code == 400 and "Mark an event" in back.json()["detail"]


def test_a_digit_on_a_field_is_alt_with_it(api) -> None:
    """Alt+3 chooses the field in both editors, so 3 is free for a class and Alt+3 is not."""
    client, who = api
    lead = who["keylead"]
    body = {"name": "KeyDigit", "setup_type": "Bounding Box", "classes": ["car", "dog"]}
    client.post("projects", json=body, headers=lead)
    document = client.get("projects/KeyDigit/schema", headers=lead).json()
    document["fields"] = [{"key": "night", "type": "bool", "hotkey": "3"}]
    assert (
        client.put("projects/KeyDigit/schema", json={"document": document}, headers=lead).status_code == 200
    )
    path = "projects/KeyDigit/classes/car/schema"
    assert client.put(path, json={"hotkey": "3"}, headers=lead).json()["hotkey"] == "3"


def test_a_class_key_warning_knows_every_task_of_a_video(api) -> None:
    client, who = api
    lead = who["keylead"]
    body = {"name": "KeyReel", "setup_type": "Video Detection", "classes": ["car"]}
    client.post("projects", json=body, headers=lead)
    client.put("projects/KeyReel/classes/car/schema", json={"hotkey": "j"}, headers=lead)
    mine = {"shortcuts": {"timeline.event": ["j"]}}
    assert client.put("me/shortcuts", json=mine, headers=lead).json()["warnings"] == []
    events = {"key": "events", "type": "event", "name": "Events", "classes": ["goal"]}
    assert client.post("projects/KeyReel/tasks", json=events, headers=lead).status_code == 201
    found = client.get("me/shortcuts", headers=lead).json()["warnings"]
    assert [(w["action"], w["project"], w["class_name"]) for w in found] == [
        ("timeline.event", "KeyReel", "car")
    ]
    client.put("me/shortcuts", json={"shortcuts": {}}, headers=lead)


def test_class_keys_travel_in_project_json(api) -> None:
    """The project.json of an export gives its keys to a template, and to a project that takes it."""
    client, who = api
    lead = who["keylead"]
    for name in ("KeySource", "KeyTarget"):
        body = {"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog"]}
        client.post("projects", json=body, headers=lead)
    client.post("projects/KeySource/images", files=[("files", ("a.png", _png(1), "image/png"))], headers=lead)
    keys = {"car": "c", "dog": "shift+2"}
    for name, key in keys.items():
        client.put(f"projects/KeySource/classes/{name}/schema", json={"hotkey": key}, headers=lead)
    body = {"annotations": [{"label": "car", **BOX}]}
    client.put("projects/KeySource/images/a.png/annotations", json=body, headers=lead)
    exported = client.post("projects/KeySource/exports", json={"format": "VISIOFIRM_JSONL"}, headers=lead)
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        document = json.loads(archive.read("project.json"))

    def keys_of(project: str) -> dict[str, str | None]:
        found = client.get(f"projects/{project}/schema", headers=lead).json()
        return {cls["name"]: cls["hotkey"] for cls in found["tasks"][0]["classes"]}

    template = client.post("templates", json={"name": "Keyed boxes", "document": document}, headers=lead)
    assert template.status_code == 201, template.text
    made = client.post("projects", json={"name": "KeyCopy", "template": template.json()["key"]}, headers=lead)
    assert made.status_code == 201, made.text
    assert keys_of("KeyCopy") == keys
    put = client.put("projects/KeyTarget/schema", json={"document": document}, headers=lead)
    assert put.status_code == 200, put.text
    assert keys_of("KeyTarget") == keys

    document["tasks"][0]["classes"][1]["hotkey"] = "c"
    twice = client.post("templates", json={"name": "Twice", "document": document}, headers=lead)
    assert twice.status_code == 400 and "already picks" in twice.json()["detail"]


def test_preferences_changed_at_once_are_all_kept(api) -> None:
    """Two tabs, or a tab and the SDK: each changes its own setting, and none is lost."""
    from visiofirm import preferences
    from visiofirm.accounts.user import get_user_by_username

    me = get_user_by_username("keyview").id
    actions = [action for action in shortcuts.ACTIONS if not action.gesture][:24]
    changes = [lambda: preferences.update_preferences(me, {"crosshair": True})]
    changes += [lambda a=action: preferences.change_shortcuts(me, {a.id: []}) for action in actions]
    ready = threading.Barrier(len(changes))

    def run(change: Callable[[], object]) -> None:
        ready.wait()
        change()

    with ThreadPoolExecutor(len(changes)) as pool:
        list(pool.map(run, changes))
    kept = preferences.load(me)
    assert kept.crosshair and set(kept.shortcuts) == {action.id for action in actions if action.keys}
    preferences.set_shortcuts(me, {})
    preferences.reset(me)
