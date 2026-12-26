"""What the assistant does unasked only adds, or an undo of the conversation brings it back; it asks about the rest."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from tests.assistant.chatting import say
from tests.assistant.people import Person, new_project, upload
from tests.assistant.routes_of_tools import CASES
from tests.assistant.stubs import stub_models
from tests.assistant.writes import everything
from tests.fake_models import detect_with, seen
from tests.scene_fixtures import ply_bytes, room
from tests.test_video_interfaces import _clip
from visiofirm.agent import tools
from visiofirm.services.scenes import support

EVERY = {tool.name: tool for tool in tools.every_tool(None)}
ARGUMENTS = {case.tool: case.arguments for case in reversed(CASES)}
UNDONE = {
    "write_predictions",
    "update_annotation",
    "classify_images",
    "detect",
    "segment",
    "lift_box3d",
    "scene_box",
    "fit_scene_box",
    "split_track",
}
ADDS = {
    "next_task",
    "claim_image",
    "skip_image",
    "flag_for_review",
    "add_comment",
    "log_time",
    "evaluate_run",
    "build_similarity_index",
    "estimate_depth",
    "run_preannotation",
    "request_class_change",
    "create_project",
    "create_project_from_template",
    "create_sample_project",
    "save_template",
    "commit",
    "create_tag",
    "create_track",
    "create_org",
}
UNASKED = UNDONE | ADDS
BOX = {"label": "car", "bbox": [4, 4, 20, 20]}
SURE = {**BOX, "confidence": 0.8}
FIRST = {"image": "i0.png"}


def test_every_tool_that_writes_says_whether_it_runs_unasked() -> None:
    silent = {
        name
        for name, tool in EVERY.items()
        if tool.scope == "write" and not tool.destructive and tool.unasked is None
    }
    assert not silent
    assert {name for name, tool in EVERY.items() if tool.unasked} == UNASKED


def test_a_plugins_tool_that_writes_and_says_nothing_is_asked_about() -> None:
    def tool(**how) -> tools.Tool:
        return tools.Tool("theirs", "", {"type": "object"}, lambda ctx, args: tools.ToolResult(), **how)

    assert tool(scope="write").needs_a_person({}) and tool(scope="write").describe()["asks_first"]
    assert not tool().needs_a_person({})


# ------------------------------------------------------------------ each one unasked, undone


@pytest.fixture(scope="module")
def prefix() -> str:
    return "undoing"


@pytest.fixture
def stubbed(monkeypatch) -> None:
    stub_models(monkeypatch)


@pytest.fixture(scope="module")
def boxes(people: dict[str, Person], org: str) -> str:
    """Suggestions of somebody else on the first image, an accepted object on the second."""
    owner = people["owner"]
    name = new_project(owner, org, "UndoBoxes")
    for origin in ("model:other", "model:third"):
        owner.call("write_predictions", project=name, **FIRST, predictions=[SURE], origin=origin)
    owner.call("save_annotations", project=name, annotations={"i1.png": [BOX]}, confirm=True)
    return name


def _undone_whole(owner: Person, project: str, tool: str, arguments: dict[str, object]) -> bool:
    """Whether all is as it was after the call and an undo; the call itself has to change something."""
    session = owner.client.post("/agent/sessions", json={"project": project}).json()["id"]
    agent = owner.in_session(session)
    before = everything()
    agent.call(tool, project=project, **arguments)
    for job in agent.call("list_jobs")["jobs"]:
        agent.call("wait_job", job_id=job["id"], timeout=60)
    assert everything() != before
    agent.call("undo_my_session", project=project, confirm=True)
    return everything() == before


def _object(owner: Person, project: str, image: str, kind: str) -> int:
    return owner.call("get_annotations", project=project, image=image)[kind][0]["id"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"predictions": [SURE]},
        {"predictions": [{**SURE, "label": "a class it does not have"}]},
        {"predictions": [{**SURE, "bbox": [9, 9, 9, 9]}], "replace": True},
        {"predictions": [], "replace": True},
    ],
    ids=["added", "another class", "replaced", "dropped"],
)
def test_suggestions_and_those_they_replace_come_back(people, boxes, arguments) -> None:
    assert _undone_whole(people["owner"], boxes, "write_predictions", {**FIRST, **arguments})


@pytest.mark.parametrize(("image", "kind"), [("i0.png", "predictions"), ("i1.png", "annotations")])
@pytest.mark.parametrize("change", [{"label": "bus"}, {"bbox": [1, 1, 5, 5]}])
def test_a_changed_object_comes_back(people, boxes, image, kind, change) -> None:
    owner = people["owner"]
    changed = {"annotation_id": _object(owner, boxes, image, kind), **change}
    assert _undone_whole(owner, boxes, "update_annotation", changed)


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("detect", {"prompt": "red car", "save_as_predictions": True}),
        ("segment", {"points": [[25, 20]], "save_as_prediction": "car"}),
    ],
)
def test_what_a_model_found_and_was_kept_goes_again(people, boxes, stubbed, tool, arguments) -> None:
    assert _undone_whole(people["owner"], boxes, tool, {**FIRST, **arguments})


def test_classes_of_images_go_again(people, org) -> None:
    name = new_project(people["owner"], org, "UndoLabels", "Classification")
    assert _undone_whole(people["owner"], name, "classify_images", {"labels": {"i0.png": "car"}})


def test_a_box_stood_in_a_photograph_goes_again(people, org, stubbed) -> None:
    name = new_project(people["owner"], org, "UndoDepth", "3D Bounding Box", images=1)
    box = {"bbox": [10, 10, 30, 30], "save_as_prediction": "car"}
    assert _undone_whole(people["owner"], name, "lift_box3d", {**FIRST, **box})


@pytest.mark.slow
@pytest.mark.skipif(bool(support.missing_modules()), reason="the scenes extra is not installed")
def test_a_box_in_a_scene_goes_again(people, org) -> None:
    owner = people["owner"]
    held = upload(owner, room_ply=ply_bytes(*room(160_000)))
    name = new_project(owner, org, "UndoScene", "3D Scene", images=0, classes=["crate"], upload_id=held)
    deadline = time.time() + 30  # the import converts it first
    while not owner.client.get(f"/projects/{name}/scenes/room.ply").json()["ready"]:
        assert time.time() < deadline
        time.sleep(0.05)
    where = {"image": "room.ply", "save_as_prediction": "crate"}
    assert _undone_whole(owner, name, "scene_box", {**where, "point": [0.8, -1.2]})
    box = owner.call("scene_box", project=name, image="room.ply", point=[0.8, -1.2])["box3d"]
    assert _undone_whole(owner, name, "fit_scene_box", {**where, "box3d": box})


# ------------------------------------------------------------------ and what an undo leaves
@pytest.fixture(scope="module")
def fields(people: dict[str, Person], org: str) -> str:
    owner = people["owner"]
    name = new_project(owner, org, "UndoFields", images=1)
    owner.call("add_field", project=name, field={"key": "speed", "type": "number"})
    return name


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("write_response", {"values": {"speed": 12}}),
        ("set_meta", {"meta": {"site": "Ghent"}}),
        ("set_attributes", {"class_name": "car", "attributes": [{"key": "lit", "type": "text"}]}),
        ("set_labeling_guide", {"guide": "Tight boxes."}),
        ("update_project_settings", {"description": "Harbour"}),
        ("assign_images", {"images": ["i0.png"], "to": ["undoingeditor"]}),
    ],
)
def test_an_undo_leaves_it_so_it_is_asked_about(people, fields, tool, arguments) -> None:
    owner = people["owner"]
    if tool in ("write_response", "set_meta"):
        arguments = {"item_id": owner.call("query_items", project=fields)["items"][0]["id"], **arguments}
    assert not _undone_whole(owner, fields, tool, arguments)
    assert EVERY[tool].needs_a_person(arguments)


def _proposed(owner: Person, project: str, image: str) -> set[str]:
    found = owner.call("get_annotations", project=project, image=image)["predictions"]
    return {suggestion["origin"] for suggestion in found}


def test_a_batch_run_asks_where_it_replaces_what_other_models_suggested(people, org, monkeypatch) -> None:
    detect_with(monkeypatch, seen("car", 0.8))
    owner = people["owner"]
    name = new_project(owner, org, "UndoBatch", images=3)
    owner.call("write_predictions", project=name, **FIRST, predictions=[SURE], origin="model:other")
    owner.call("save_annotations", project=name, annotations={"i1.png": [BOX]}, confirm=True)
    run = EVERY["run_preannotation"]

    before = everything()["annotation"]
    assert not _undone_whole(owner, name, "run_preannotation", {"images": []})
    assert not set(before) - set(everything()["annotation"])  # those without any alone: it only adds
    assert _proposed(owner, name, "i2.png") and not run.needs_a_person({}) | run.needs_a_person(
        {"images": []}
    )

    named = {"images": ["i0.png"]}
    assert not _undone_whole(owner, name, "run_preannotation", named)
    assert "model:other" not in _proposed(owner, name, "i0.png") and run.needs_a_person(named)


def test_tracks_and_their_values_are_left(people, org, tmp_path: Path) -> None:
    owner = people["owner"]
    _clip(tmp_path / "road.mp4")
    held = upload(owner, road_mp4=(tmp_path / "road.mp4").read_bytes())
    name = new_project(owner, org, "UndoVideo", "Video Detection", images=0, upload_id=held)
    where = {"video_id": owner.call("list_videos", project=name)["videos"][0]["video_id"]}
    for frame, left in ((0, 10), (4, 30)):
        drawn = [{"label": "car", "bbox": [left, 40, 30, 30]}]
        owner.call(
            "set_frame_annotations", project=name, **where, frame=frame, annotations=drawn, confirm=True
        )
    owner.call(
        "set_frame_annotations",
        project=name,
        **where,
        frame=2,
        annotations=[SURE],
        draft=True,
        confirm=True,
    )
    (other,) = owner.call("get_frame_annotations", project=name, **where, frame=2)["predictions"]
    assert not other["origin"].startswith("tracker:")
    span = {**where, "start_frame": 0, "end_frame": 4, "method": "interpolate"}
    assert not _undone_whole(owner, name, "track_video", span)
    held = owner.call("get_frame_annotations", project=name, **where, frame=2)["predictions"]
    assert {suggestion["origin"] for suggestion in held} == {"tracker:interpolate"}  # and not the other's
    track = owner.call("list_tracks", project=name, **where)["tracks"][0]["id"]
    assert _undone_whole(owner, name, "split_track", {"track_id": track, "at_frame": 4})
    # The class comes back with its objects; values, which are on no object, do not.
    assert _undone_whole(owner, name, "update_track", {"track_id": track, "label": "bus"})
    plate = {"attributes": [{"key": "plate", "type": "text", "scope": "track"}]}
    owner.client.put(f"/projects/{name}/classes/car/schema", json=plate)
    owner.call("update_track", project=name, track_id=track, attributes={"plate": "A"})
    assert not _undone_whole(owner, name, "update_track", {"track_id": track, "attributes": {"plate": "B"}})
    for asks in ("track_video", "update_track", "merge_tracks", "delete_track"):
        assert EVERY[asks].needs_a_person({})


# ------------------------------------------------------------------ in the chat
@pytest.fixture
def ran(monkeypatch) -> Iterator[list[str]]:
    """The names of the calls that were made; none is carried out."""
    from visiofirm.agent.chat import turn

    made: list[str] = []

    def note(ctx, name, args, *, approved=False) -> tools.ToolResult:
        made.append(name)
        return tools.ToolResult(text="noted")

    monkeypatch.setattr(turn.tools, "call", note)
    return made


CHANGES = sorted(name for name, tool in EVERY.items() if tool.needs_a_person({}))


@pytest.mark.parametrize("name", CHANGES)
def test_the_chat_waits_before_it(client, project, llm, provider_id, ran, name) -> None:
    given = {key: value for key, value in ARGUMENTS[name].items() if key != EVERY[name].only_looks}
    call = (name, {**given, "project": project})
    _, said = say(client, llm, provider_id, project, {"tools": [call]})
    assert said[-1]["content"]["type"] == "approval_required" and not ran


@pytest.mark.parametrize("name", sorted(UNASKED))
def test_what_only_adds_or_is_undone_runs_unasked(client, project, llm, provider_id, ran, name) -> None:
    call = (name, {**ARGUMENTS[name], "project": project, "replace": True})
    say(client, llm, provider_id, project, {"tools": [call]}, {"text": "Done."})
    assert ran == [name]


@pytest.mark.parametrize(
    ("name", "more"),
    [
        ("run_preannotation", {"images": ["c0.png"]}),
        ("estimate_depth", {"image": "c0.png", "refresh": True}),
        ("estimate_depth", {"all_images": True, "refresh": True}),
    ],
)
def test_the_chat_waits_where_an_argument_has_it_overwrite(
    client, project, llm, provider_id, ran, name, more
) -> None:
    call = (name, {"project": project, **more})
    _, said = say(client, llm, provider_id, project, {"tools": [call]})
    assert said[-1]["content"]["type"] == "approval_required" and not ran


@pytest.mark.parametrize(
    ("name", "only_looks"),
    [("set_schema", "dry_run"), ("write_response", "validate_only")],
)
def test_a_call_that_only_looks_runs_unasked(
    client, project, llm, provider_id, ran, name, only_looks
) -> None:
    call = (name, {**ARGUMENTS[name], "project": project, only_looks: True})
    say(client, llm, provider_id, project, {"tools": [call]}, {"text": "Done."})
    assert ran == [name]


def test_an_organisations_allow_skips_the_question(
    client, project, llm, provider_id, ran, monkeypatch
) -> None:
    from visiofirm.plugins import registry

    rule: Callable[..., str] = lambda ctx, name: "allow"
    monkeypatch.setattr(registry, "tool_policies", [rule])
    call = ("set_labeling_guide", {"project": project, "guide": "Tight boxes."})
    say(client, llm, provider_id, project, {"tools": [call]}, {"text": "Done."})
    assert ran == ["set_labeling_guide"]


@pytest.mark.parametrize("rules", [[], [lambda ctx, name: "approve"]])
def test_the_question_says_whether_a_rule_asks(
    client, project, llm, provider_id, ran, monkeypatch, rules
) -> None:
    from visiofirm.plugins import registry

    monkeypatch.setattr(registry, "tool_policies", rules)
    call = ("set_labeling_guide", {"project": project, "guide": "Tight boxes."})
    _, said = say(client, llm, provider_id, project, {"tools": [call]})
    assert said[-1]["content"]["by_rule"] is bool(rules) and not ran


def test_a_client_is_told_what_the_chat_always_asks_about(client) -> None:
    """MCP clients go by it: ``destructive`` says which calls have a dry run, ``asks_first`` includes them."""
    listed = {tool["name"]: tool for tool in client.get("/agent/tools").json()}
    for name, tool in listed.items():
        assert tool["asks_first"] is EVERY[name].needs_a_person({}), name
        assert tool["asks_first"] or not tool["destructive"], name
    assert listed["set_labeling_guide"]["asks_first"] and not listed["set_labeling_guide"]["destructive"]
    assert not listed["add_comment"]["asks_first"] and not listed["get_project"]["asks_first"]
