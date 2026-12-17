"""Shortcuts, class hotkeys, the labelling guide's acknowledgement and an image's history."""

from __future__ import annotations

import asyncio
import io
import json
import re
import socket
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_annotation_sets import BOX, _png
from visiofirm import shortcuts
from visiofirm.annotypes import all_types
from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.keys import label, normalize, normalize_class_key
from visiofirm.schemas import AnnotationIn

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.slow


# ------------------------------------------------------------------ the registry
def test_key_combinations_have_one_spelling() -> None:
    same = {
        "Shift+Ctrl+Z": "ctrl+shift+z",
        "cmd+k": "ctrl+k",
        "Escape": "esc",
        "ArrowLeft": "left",
        " ": "space",
        "+": "plus",
        "ctrl++": "ctrl+plus",
        "shift+?": "?",
        "Alt+Up": "alt+up",
    }
    assert {text: normalize(text) for text in same} == same
    assert [label(key) for key in ("ctrl+shift+z", "plus", "shift+3")] == ["Ctrl+Shift+Z", "+", "Shift+3"]
    for bad in ("", "ctrl", "ctrl+", "hyper+x", "xy"):
        with pytest.raises(ValidationFailed):
            normalize(bad)


def test_actions_are_well_formed() -> None:
    kinds = {kind.key for kind in all_types()}
    assert len(shortcuts.BY_ID) == len(shortcuts.ACTIONS)
    for action in shortcuts.ACTIONS:
        assert action.group in shortcuts.GROUPS and {*action.types, *action.not_types} <= kinds, action.id
        assert [normalize(key) for key in action.keys] == list(action.keys), action.id
        assert not (action.gesture and action.keys), action.id


def test_the_only_shared_default_keys_are_the_intended_ones() -> None:
    """Each pair is told apart by what is in hand: a pose being placed, a selected box, a segment task."""
    assert shortcuts.shared_defaults() == {
        frozenset(pair)
        for pair in (
            ("keypoints.occluded", "range.end"),
            ("object.rotate", "tool.rect"),
            ("object.rotate", "tool.text_box"),
            ("timeline.segment", "tool.select"),
        )
    }


def test_a_default_is_never_a_reserved_key() -> None:
    shortcuts.check({a.id: list(a.keys) for a in shortcuts.ACTIONS if not a.gesture}, {})


@pytest.mark.parametrize(
    ("own", "why"),
    [
        ({"tool.polygon": ["r"]}, "already"),
        ({"view.grid": ["s"]}, "already “Mark a segment: hold from start to end” and “Select”"),
        ({"tool.rect": ["ctrl+w"]}, "browser"),
        ({"tool.rect": ["3"]}, "Digits"),
        ({"tool.rect": ["shift+3"]}, "Digits"),
        ({"tool.rect": ["esc"]}, "Esc"),
        ({"tool.rect": ["shift+tab"]}, "Tab"),
        ({"tool.rect": ["a", "b", "c", "d"]}, "at most 3"),
        ({"view.grid": ["x y"]}, "Not a key"),
        ({"nope": ["q"]}, "No such action"),
        ({"view.wheel": ["q"]}, "no key to change"),
        ({"view.grid": ["q"], "view.reset": ["q"]}, "already"),
    ],
)
def test_conflicting_and_reserved_keys_are_refused(own: dict[str, list[str]], why: str) -> None:
    with pytest.raises(ValidationFailed, match=why):
        shortcuts.check(own, {})


def test_keys_may_be_reused_where_two_actions_never_meet() -> None:
    # A brush and a 3D box tool are never in one editor at once; nor are two swapped keys.
    assert shortcuts.check({"tool.brush": ["q"], "tool.box3d": ["Q"]}, {}) == {
        "tool.brush": ["q"],
        "tool.box3d": ["q"],
    }
    assert shortcuts.check({"view.grid": ["space"], "view.reset": ["g"], "video.play": ["q"]}, {})


def test_a_stored_key_survives_a_default_added_later() -> None:
    own = {"view.grid": ["s"]}  # As if Select had been given S in a later release.
    keys = {action.id: action.keys for action in shortcuts.resolve(own)}
    assert keys["view.grid"] == ["s"] and keys["tool.select"] == []
    assert shortcuts.check({**own, "view.reset": ["q"]}, own) == {**own, "view.reset": ["q"]}
    assert shortcuts.stored({"gone.action": ["q"], "view.wheel": ["q"], "view.grid": ["q"]}) == {
        "view.grid": ["q"]
    }


def test_the_documented_table_matches_the_registry() -> None:
    text = (ROOT / "docs" / "guides" / "annotating.md").read_text(encoding="utf-8")
    for action in shortcuts.ACTIONS:
        keys = action.gesture or ", ".join(f"`{label(key)}`" for key in action.keys) or "none"
        keys = f"`{keys}`" if action.gesture else keys
        assert f"| {action.label} | {keys} |" in text, f"{action.id} is missing from annotating.md"


EDITOR_PAGES = ("image_annotation.html", "video_annotation.html", "_keyboard_tools.html")


def _page(name: str) -> str:
    return (ROOT / "visiofirm" / "templates" / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("page", EDITOR_PAGES)
def test_every_action_an_editor_names_is_in_the_registry(page: str) -> None:
    named = set(re.findall(r'data-action="([^"]+)"', _page(page)))
    assert named and named <= {action.id for action in shortcuts.ACTIONS}


@pytest.mark.parametrize("page", EDITOR_PAGES)
def test_an_editor_closes_every_block_it_opens(page: str) -> None:
    """One closing tag too many and the browser still shows a page, with its canvas 0 pixels wide."""
    html = _page(page)
    assert len(re.findall(r"<div\b", html)) == html.count("</div>")


# ----------------------------------------------------------------------- the API
@pytest.fixture(scope="module")
def api(cache_dir: Path) -> Iterator[tuple[TestClient, dict[str, dict[str, str]]]]:
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    headers = {}
    for name in ("keylead", "keyann", "keymate", "keyview"):
        create_user(name.title(), "Keys", name, f"{name}@keys.local", "pw", "acme")
        headers[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        lead = headers["keylead"]
        org = client.post("orgs", json={"name": "Key Lab"}, headers=lead).json()["slug"]
        body = {"name": "Keyed", "setup_type": "Bounding Box", "classes": ["car", "dog", "bus"], "org": org}
        assert client.post("projects", json=body, headers=lead).status_code == 201
        files = [("files", (f"img{i}.png", _png(i), "image/png")) for i in range(3)]
        client.post("projects/Keyed/images", files=files, headers=lead)
        for name, role in (("keyann", "editor"), ("keymate", "editor"), ("keyview", "viewer")):
            client.put(f"orgs/{org}/members", json={"username": name, "role": role}, headers=lead)
        yield client, headers


def _keys(found: dict, action: str) -> list[str]:
    return next(a["keys"] for a in found["actions"] if a["id"] == action)


def test_shortcuts_are_read_changed_and_reset(api) -> None:
    client, who = api
    me = who["keyann"]
    start = client.get("me/shortcuts", headers=me).json()
    assert (start["custom"], start["warnings"], _keys(start, "tool.rect")) == ({}, [], ["r"])

    changed = client.patch("me/shortcuts", json={"shortcuts": {"tool.rect": ["X"]}}, headers=me)
    assert changed.status_code == 200, changed.text
    assert changed.json()["custom"] == {"tool.rect": ["x"]}
    more = client.patch("me/shortcuts", json={"shortcuts": {"view.grid": []}}, headers=me).json()
    assert (_keys(more, "tool.rect"), _keys(more, "view.grid")) == (["x"], [])
    # Another account keeps its own.
    assert client.get("me/shortcuts", headers=who["keymate"]).json()["custom"] == {}

    refused = client.patch("me/shortcuts", json={"shortcuts": {"tool.select": ["x"]}}, headers=me)
    assert refused.status_code == 400
    assert refused.json()["context"]["conflicts"][0] == "tool.rect"
    assert client.get("me/shortcuts", headers=me).json()["custom"] == more["custom"]

    # An action whose default someone else now has cannot go back to it unnoticed.
    moved = {"view.grid": ["q"], "view.reset": ["g"]}
    client.patch("me/shortcuts", json={"shortcuts": moved}, headers=me)
    back = client.patch("me/shortcuts", json={"shortcuts": {"view.grid": None}}, headers=me)
    assert back.status_code == 400 and back.json()["context"]["conflicts"] == ["view.reset"]
    client.patch("me/shortcuts", json={"shortcuts": {"view.grid": [], "view.reset": None}}, headers=me)

    one = client.patch("me/shortcuts", json={"shortcuts": {"tool.rect": None}}, headers=me).json()
    assert one["custom"] == {"view.grid": []}
    assert client.put("me/shortcuts", json={"shortcuts": {}}, headers=me).json()["custom"] == {}


def test_shortcuts_are_a_preference_like_any_other(api) -> None:
    client, who = api
    me = who["keymate"]
    client.patch("me/preferences", json={"crosshair": True, "shortcuts": {"view.grid": ["Q"]}}, headers=me)
    stored = client.get("me/preferences", headers=me).json()
    assert (stored["crosshair"], stored["shortcuts"]) == (True, {"view.grid": ["q"]})
    bad = client.patch("me/preferences", json={"shortcuts": {"view.grid": ["ctrl+t"]}}, headers=me)
    assert bad.status_code == 400
    # "Back to defaults" on the display page is not about the keys, which have their own.
    reset = client.delete("me/preferences", headers=me).json()
    assert (reset["crosshair"], reset["shortcuts"]) == (False, {"view.grid": ["q"]})
    assert client.put("me/shortcuts", json={"shortcuts": {}}, headers=me).json()["custom"] == {}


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
    client, who = api
    lead = who["keylead"]
    document = client.get("projects/Keyed/schema", headers=lead).json()
    classes = document["tasks"][0]["classes"]
    assert {c["name"]: c["hotkey"] for c in classes} == {"car": "c", "dog": "b", "bus": None}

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
    from visiofirm.agent.tools import ToolContext, call
    from visiofirm.models.user import get_user_by_username

    args = {"project": "Keyed", "class": "dog", "hotkey": "d"}
    result = call(ToolContext(user=get_user_by_username("keylead")), "set_class_style", args)
    assert not result.is_error, result
    assert result.data["hotkey"] == "d"
    found = client.get("projects/Keyed/classes/dog/schema", headers=who["keylead"]).json()
    assert found["hotkey"] == "d"


def _video(client: TestClient, lead: dict[str, str], name: str) -> str:
    """A video project with a box task (``box``: car, dog), events (goal) and segments (walk)."""
    body = {"name": name, "setup_type": "Video Detection", "classes": ["car", "dog"]}
    made = client.post("projects", json=body, headers=lead)
    assert made.status_code == 201, made.text
    path = f"projects/{name}"
    for key, kind, label_ in (("events", "event", "goal"), ("phases", "segment", "walk")):
        task = {"key": key, "type": kind, "name": key.title(), "classes": [label_]}
        assert client.post(f"{path}/tasks", json=task, headers=lead).status_code == 201, key
    return path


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
    from visiofirm.models.user import get_user_by_username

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


# --------------------------------------------------------------------- the guide
def test_a_guide_is_versioned_and_acknowledged(api) -> None:
    client, who = api
    lead, ann, view = who["keylead"], who["keyann"], who["keyview"]
    path = "projects/Keyed/guide"
    empty = client.get(path, headers=ann).json()
    assert (empty["guide"], empty["version"], empty["acknowledged"]) == ("", None, False)
    assert client.post(f"{path}/ack", json={}, headers=ann).status_code == 400

    written = client.put(path, json={"guide": "Cars: four wheels."}, headers=lead).json()
    assert (written["version"], written["acknowledged"], written["updated_by"]) == (1, True, "Keylead Keys")
    assert client.get(path, headers=ann).json()["acknowledged"] is False
    acked = client.post(f"{path}/ack", json={"version": 1}, headers=ann).json()
    assert acked["acknowledged"] and acked["acknowledged_at"]
    assert client.post(f"{path}/ack", json={"version": 1}, headers=ann).status_code == 200
    # A viewer cannot change the guide, and can say they read it.
    assert client.post(f"{path}/ack", json={}, headers=view).json()["acknowledged"]

    same = client.put(path, json={"guide": "Cars: four wheels."}, headers=lead).json()
    assert same["version"] == 1
    client.patch("projects/Keyed/settings", json={"labeling_guide": "Cars: any motor."}, headers=lead)
    changed = client.get(path, headers=ann).json()
    assert (changed["version"], changed["acknowledged"], changed["acknowledged_version"]) == (2, False, 1)
    stale = client.post(f"{path}/ack", json={"version": 1}, headers=ann)
    assert stale.status_code == 409 and stale.json()["context"]["current"] == 2


# ------------------------------------------------------------------- the history
def test_history_lists_every_save_under_the_blind_rule(api) -> None:
    client, who = api
    ann, mate, lead = who["keyann"], who["keymate"], who["keylead"]
    image = "projects/Keyed/images/img0.png"
    for person in (ann, mate):
        made = client.post(f"{image}/sets", json={}, headers=person).json()
        body = {"annotations": [{"label": "car", **BOX}], "submit": person is mate}
        client.put(f"projects/Keyed/sets/{made['id']}/annotations", json=body, headers=person)
    body = {"annotations": [{"label": "car", **BOX}, {"label": "dog", **BOX}]}
    client.put(f"{image}/annotations", json={**body, "draft": True}, headers=lead)
    client.put(f"{image}/annotations", json=body, headers=lead)

    seen = client.get(f"{image}/history", headers=ann).json()["saves"]
    assert [(s["action"], s["owner"], s["objects"], s["hidden"], s["mine"]) for s in seen] == [
        ("approved", None, 2, False, False),
        ("draft", None, 2, False, False),
        ("submitted", "Keymate Keys", 1, True, False),
        ("started", "Keymate Keys", 0, True, False),
        ("draft", "Keyann Keys", 1, False, True),
        ("started", "Keyann Keys", 0, False, True),
    ]
    assert all(s["user"] and s["initials"] and not s["agent"] for s in seen)
    led = client.get(f"{image}/history?limit=3", headers=lead).json()["saves"]
    assert len(led) == 3 and not any(s["hidden"] for s in led)
    # A discarded pass takes its saves with it.
    own = next(s["set_id"] for s in seen if s["mine"])
    client.delete(f"projects/Keyed/sets/{own}", headers=ann)
    left = client.get(f"{image}/history", headers=ann).json()["saves"]
    assert [s["action"] for s in left] == ["approved", "draft", "submitted", "started"]


def test_a_returned_image_says_so(api) -> None:
    client, who = api
    image = "projects/Keyed/images/img1.png"
    client.patch("projects/Keyed/settings", json={"workflow": {"review": "all"}}, headers=who["keylead"])
    client.put(f"{image}/annotations", json={"annotations": [{"label": "car", **BOX}]}, headers=who["keyann"])
    client.post(f"{image}/review", json={"decision": "reject", "comment": "Loose"}, headers=who["keylead"])
    saves = client.get(f"{image}/history", headers=who["keylead"]).json()["saves"]
    assert [(s["action"], s["user"]) for s in saves] == [
        ("returned", "Keylead Keys"),
        ("submitted", "Keyann Keys"),
    ]


def _open(name: str) -> ProjectRepository:
    return ProjectRepository.open(get_settings().projects_dir / name)


def _image_id(repo: ProjectRepository, name: str) -> int:
    return repo.image_ids_named([name])[name]


def _saves(
    client: TestClient, headers: dict[str, str], image: str, project: str = "Logged"
) -> list[tuple[str, int]]:
    found = client.get(f"projects/{project}/images/{image}/history", headers=headers).json()["saves"]
    return [(save["action"], save["objects"]) for save in reversed(found)]


def test_history_has_what_the_bulk_writes_did(api) -> None:
    """Everything that changes an image's annotation is in its history, whoever or whatever wrote it."""
    from visiofirm.models.user import get_user_by_username
    from visiofirm.services import annotating

    client, who = api
    lead = who["keylead"]
    body = {"name": "Logged", "setup_type": "Bounding Box", "classes": ["car", "dog", "bus"]}
    assert client.post("projects", json=body, headers=lead).status_code == 201
    names = [f"log{i}.png" for i in range(4)]
    files = [("files", (name, _png(i), "image/png")) for i, name in enumerate(names)]
    client.post("projects/Logged/images", files=files, headers=lead)

    def predict(image: str, *labels: str) -> None:
        found = [{"label": name, "confidence": 0.9, **BOX} for name in labels]
        url = f"projects/Logged/images/{image}/predictions"
        assert client.put(url, json={"predictions": found}, headers=lead).status_code == 200

    # Predictions alone are no one's annotation; accepting them in bulk is.
    predict(names[0], "car", "dog")
    predict(names[1], "car")
    assert _saves(client, lead, names[0]) == []
    accepted = client.post("projects/Logged/predictions/accept", json={"min_confidence": 0.5}, headers=lead)
    assert accepted.json()["accepted"] == 3
    assert _saves(client, lead, names[0]) == [("accepted", 2)]
    assert _saves(client, lead, names[1]) == [("accepted", 1)]
    assert _saves(client, lead, names[2]) == []

    # Discarding says nothing; trusting a confidence logs each image with a proposal.
    predict(names[2], "bus")
    predict(names[3], "bus")
    repo = _open("Logged")
    annotating.discard(repo, image_ids=[_image_id(repo, names[3])])
    user = get_user_by_username("keylead").id
    assert annotating.trust(repo, user_id=user, min_confidence=0.5) == 1
    assert _saves(client, lead, names[2]) == [("accepted", 1)]
    assert _saves(client, lead, names[3]) == []

    # One object changed, one deleted, and a proposal accepted or dropped on its own.
    first, second = client.get(f"projects/Logged/images/{names[0]}/annotations", headers=lead).json()[
        "annotations"
    ]
    client.patch(f"projects/Logged/annotations/{first['id']}", json={"label": "bus"}, headers=lead)
    client.delete(f"projects/Logged/annotations/{second['id']}", headers=lead)
    assert _saves(client, lead, names[0]) == [("accepted", 2), ("edited", 2), ("edited", 1)]
    predict(names[3], "car", "car")
    one, *_ = client.get(f"projects/Logged/images/{names[3]}/annotations", headers=lead).json()["predictions"]
    client.delete(f"projects/Logged/annotations/{one['id']}", headers=lead)
    assert _saves(client, lead, names[3]) == []

    # A relabel of many, a class folded into another and one deleted: the sets they change too.
    made = client.post(f"projects/Logged/images/{names[1]}/sets", json={}, headers=lead).json()
    mine = {"annotations": [{"label": "dog", **BOX}]}
    client.put(f"projects/Logged/sets/{made['id']}/annotations", json=mine, headers=lead)
    annotating.relabel_many(repo, "bus", image_ids=[_image_id(repo, names[1])], labels=["car"])
    merge = {"sources": ["dog"], "target": "bus"}
    assert client.post("projects/Logged/classes/merge", json=merge, headers=lead).status_code == 200
    gone = client.delete("projects/Logged/classes/bus?delete_annotations=true", headers=lead)
    assert gone.status_code == 200
    assert _saves(client, lead, names[1]) == [
        ("accepted", 1),
        ("started", 0),
        ("draft", 1),
        ("edited", 1),  # the relabel
        ("edited", 1),  # "dog" became "bus" in the set
        ("edited", 0),  # "bus" was deleted from the final annotation
        ("edited", 0),  # and from the set
    ]

    # Every annotation of an image, and not of one that had none.
    client.put(
        f"projects/Logged/images/{names[2]}/annotations",
        json={"annotations": [{"label": "car", **BOX}]},
        headers=lead,
    )
    client.delete("projects/Logged/annotations", headers=lead)
    assert _saves(client, lead, names[2])[-1] == ("edited", 0)
    assert _saves(client, lead, names[3]) == []


def test_history_has_imports_merges_and_undone_agents(api, tmp_path: Path) -> None:
    from visiofirm.actor import Actor, acting_as
    from visiofirm.models.user import get_user_by_username
    from visiofirm.services import annotating, importing, versioning

    client, who = api
    lead = who["keylead"]
    user = get_user_by_username("keylead").id
    repo = _open("Logged")
    name = "log3.png"
    image = f"projects/Logged/images/{name}"
    client.post("projects/Logged/classes", json={"classes": ["car"]}, headers=lead)
    (tmp_path / "classes.txt").write_text("car\n")
    (tmp_path / "log3.txt").write_text("0 0.5 0.5 0.4 0.4\n")
    with acting_as(Actor(user_id=user)):
        assert importing.import_annotations(repo, tmp_path) == 1
    assert _saves(client, lead, name) == [("imported", 1)]

    with acting_as(Actor(user_id=user)):
        versioning.commit(repo, "one box")
        versioning.create_branch(repo, "more")
        boxes = annotating.parse(repo, [AnnotationIn(label="car", **BOX)])
        versioning.write_branch(repo, "more", _image_id(repo, name), boxes)
        versioning.commit(repo, "another box", branch="more")
        versioning.merge(repo, "more")
    assert _saves(client, lead, name) == [("imported", 1), ("merged", 1)]
    assert client.get(f"{image}/history", headers=lead).json()["saves"][0]["user"] == "Keylead Keys"

    # An agent's accept is logged as its own, and undoing the session says so; undoing proposals does not.
    for accepts in (True, False):
        before = _saves(client, lead, name)
        session = client.post(
            "agent/sessions", json={"project": "Logged", "channel": "mcp"}, headers=lead
        ).json()["id"]
        agent = {**lead, "X-VisioFirm-Agent-Session": session}

        def tool(called: str, **arguments: object) -> None:
            body = {"arguments": {"project": "Logged", **arguments}}
            assert not client.post(f"agent/tools/{called}", json=body, headers=agent).json().get("isError")  # noqa: B023

        tool("write_predictions", image=name, predictions=[{"label": "car", "confidence": 0.7, **BOX}])
        if accepts:
            tool("accept_predictions", images=[name], confirm=True)
            latest = client.get(f"{image}/history", headers=lead).json()["saves"][0]
            assert (latest["action"], latest["agent"], latest["objects"]) == ("accepted", True, 2)
        undone = client.post(f"projects/Logged/agent-sessions/{session}/undo", json={}, headers=lead).json()
        assert undone["restored"]
        added = [("accepted", 2), ("restored", 1)] if accepts else []
        assert _saves(client, lead, name) == [*before, *added]


# ----------------------------------------------------------------------- the SDK
@pytest.fixture(scope="module")
def server(cache_dir: Path) -> Iterator[dict[str, str]]:
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Key", "Sdk", "keysdk", "keysdk@keys.local", "pw-long-enough", "acme")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    live = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not live.started and time.monotonic() < deadline:
        time.sleep(0.05)
    yield {
        "url": f"http://127.0.0.1:{port}",
        "key": generate_api_key(get_user_by_username("keysdk").id),
    }
    live.should_exit = True
    thread.join(timeout=10)


def test_sdk_keys_guide_and_history(server, tmp_path: Path, capsys, monkeypatch) -> None:
    from visiofirm import Client
    from visiofirm.cli import main

    (tmp_path / "a.png").write_bytes(_png(1))
    with Client(server["url"], api_key=server["key"]) as vf:
        assert vf.me().username == "keysdk"
        found = vf.me.shortcuts.set({"tool.rect": "x", "image.next": ["right", "q"]})
        assert found.custom == {"tool.rect": ["x"], "image.next": ["right", "q"]}
        with pytest.raises(ValidationFailed):
            vf.me.shortcuts.set({"tool.select": "q"})
        assert vf.me.shortcuts.reset("tool.rect").custom == {"image.next": ["right", "q"]}
        assert vf.me.shortcuts.reset().custom == {}

        project = vf.create_project(
            "KeySdk", setup_type="Bounding Box", classes=["car"], files=[tmp_path / "a.png"]
        )
        assert project.class_schema("car", hotkey="c").hotkey == "c"
        assert project.class_schema("car", []).hotkey == "c"
        assert project.class_schema("car", hotkey=None).hotkey is None
        project.set_guide("Every car.")
        assert project.guide_status().acknowledged
        assert project.acknowledge_guide(1).version == 1
        with pytest.raises(Conflict):
            project.acknowledge_guide(7)
        project.save_annotations("a.png", [{"label": "car", "bbox": [1, 2, 10, 10]}])
        assert [(s.action, s.objects) for s in project.history("a.png")] == [("approved", 1)]

    capsys.readouterr()
    monkeypatch.setenv("VISIOFIRM_URL", server["url"])
    monkeypatch.setenv("VISIOFIRM_API_KEY", server["key"])
    assert main(["prefs", "shortcuts", "tool.rect=x"]) == 0
    assert "tool.rect" in capsys.readouterr().out
    assert main(["prefs", "shortcuts", "tool.rect="]) == 0


def test_async_sdk_keys_and_guide(server) -> None:
    from visiofirm import AsyncClient

    async def run() -> None:
        async with AsyncClient(server["url"], api_key=server["key"]) as vf:
            assert (await vf.me()).username == "keysdk"
            assert (await vf.me.shortcuts.set({"view.grid": "q"})).custom == {"view.grid": ["q"]}
            assert (await vf.me.shortcuts.reset("view.grid")).custom == {}
            assert (await vf.me.shortcuts.reset()).custom == {}
            assert len((await vf.me.shortcuts.get()).actions) == len(shortcuts.ACTIONS)
            project = await vf.project("KeySdk")
            assert (await project.class_schema("car", hotkey="b")).hotkey == "b"
            assert (await project.guide_status()).version == 1
            assert (await project.acknowledge_guide()).acknowledged
            assert [s.action for s in await project.history("a.png")] == ["approved"]

    asyncio.run(run())


def test_class_key_spelling() -> None:
    assert [normalize_class_key(k) for k in ("C", "Shift+3", "shift+a")] == ["c", "shift+3", "shift+a"]


def test_history_counts_the_objects_of_every_task(api) -> None:
    """A change made through one task is logged with what the whole image holds."""
    client, who = api
    lead = who["keylead"]
    tasks = [
        {"key": "box", "name": "Boxes", "type": "box", "classes": ["car", "van"]},
        {"key": "area", "name": "Areas", "type": "polygon", "classes": ["road", "grass"]},
    ]
    body = {"name": "CountedTasks", "setup_type": "Multi-task", "tasks": tasks}
    assert client.post("projects", json=body, headers=lead).status_code == 201
    client.post(
        "projects/CountedTasks/images", files=[("files", ("a.png", _png(0), "image/png"))], headers=lead
    )
    image = "projects/CountedTasks/images/a.png"
    road = {"label": "road", "task": "area", "segmentation": [10, 10, 60, 10, 60, 60]}
    boxes = [{"label": "car", "task": "box", **BOX}, {"label": "van", "task": "box", **BOX}]
    draft = {"draft": True, "annotations": [*boxes, road]}
    assert client.put(f"{image}/annotations", json=draft, headers=lead).status_code == 200
    one = {"draft": True, "annotations": [{"label": "van", **BOX}]}
    assert client.put(f"{image}/annotations?task=box", json=one, headers=lead).status_code == 200
    merge = {"sources": ["van"], "target": "car"}
    assert (
        client.post("projects/CountedTasks/classes/merge?task=box", json=merge, headers=lead).status_code
        == 200
    )
    gone = client.delete("projects/CountedTasks/classes/car?task=box&delete_annotations=true", headers=lead)
    assert gone.status_code == 200
    assert _saves(client, lead, "a.png", "CountedTasks") == [
        ("draft", 3),
        ("draft", 2),
        ("edited", 2),
        ("edited", 1),
    ]
