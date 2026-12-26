"""Shortcuts and the labelling guide's acknowledgement."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import keyboard_fixtures
import pytest
from live_server import serving

from tests.test_annotation_sets import _png
from visiofirm import shortcuts
from visiofirm.annotypes import all_types
from visiofirm.core.keys import label, normalize, normalize_class_key
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.services import shortcuts as chosen_keys

api = keyboard_fixtures.api

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]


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
        assert action.group in chosen_keys.GROUPS and {*action.types, *action.not_types} <= kinds, action.id
        assert [normalize(key) for key in action.keys] == list(action.keys), action.id
        assert not (action.gesture and action.keys), action.id


def test_the_only_shared_default_keys_are_the_intended_ones() -> None:
    """Each pair is told apart by what is in hand: a pose being placed, a selected box, a segment task."""
    pairs = (
        ("keypoints.occluded", "range.end"),
        ("keypoints.skip", "suggestion.reject"),
        ("object.rotate", "tool.rect"),
        ("object.rotate", "tool.text_box"),
        ("timeline.segment", "tool.select"),
    )
    assert chosen_keys.shared_defaults() == {frozenset(pair) for pair in pairs}


def test_a_default_is_never_a_reserved_key() -> None:
    chosen_keys.check({a.id: list(a.keys) for a in shortcuts.ACTIONS if not a.gesture}, {})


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
        chosen_keys.check(own, {})


def test_keys_may_be_reused_where_two_actions_never_meet() -> None:
    # A brush and a 3D box tool are never in one editor at once; nor are two swapped keys.
    assert chosen_keys.check({"tool.brush": ["q"], "tool.box3d": ["Q"]}, {}) == {
        "tool.brush": ["q"],
        "tool.box3d": ["q"],
    }
    assert chosen_keys.check({"view.grid": ["space"], "view.reset": ["g"], "video.play": ["q"]}, {})


def test_a_stored_key_survives_a_default_added_later() -> None:
    own = {"view.grid": ["s"]}  # As if Select had been given S in a later release.
    keys = {action.id: action.keys for action in chosen_keys.resolve(own)}
    assert keys["view.grid"] == ["s"] and keys["tool.select"] == []
    assert chosen_keys.check({**own, "view.reset": ["q"]}, own) == {**own, "view.reset": ["q"]}
    kept = chosen_keys.stored({"gone.action": ["q"], "view.wheel": ["q"], "view.grid": ["q"]})
    assert kept == {"view.grid": ["q"]}


def test_the_documented_table_matches_the_registry() -> None:
    text = (ROOT / "docs" / "guides" / "annotating.md").read_text(encoding="utf-8")
    for action in shortcuts.ACTIONS:
        keys = action.gesture or ", ".join(f"`{label(key)}`" for key in action.keys) or "none"
        keys = f"`{keys}`" if action.gesture else keys
        assert f"| {action.label} | {keys} |" in text, f"{action.id} is missing from annotating.md"


# ----------------------------------------------------------------------- the API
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


# ----------------------------------------------------------------------- the SDK
@pytest.fixture(scope="module")
def server(cache_dir: Path) -> Iterator[dict[str, str]]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Key", "Sdk", "keysdk", "keysdk@keys.local", "pw-long-enough", "acme")
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "key": generate_api_key(get_user_by_username("keysdk").id)}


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
