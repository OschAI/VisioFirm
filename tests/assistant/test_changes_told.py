"""A tool's result says whether the call changed what is stored: the page reads it again by that, not by the name."""

from __future__ import annotations

import pytest

from tests.assistant.chatting import messages, say, wait_idle
from visiofirm.agent import tools

WRITTEN = {"image": "c0.png", "predictions": [{"label": "car", "bbox": [5, 5, 40, 30], "confidence": 0.7}]}


def _told(said: list[dict]) -> list[tuple[str, bool]]:
    return [(m["content"]["name"], m["content"]["changes"]) for m in said if m["role"] == "tool"]


def test_only_a_call_that_stored_something_says_that_it_changed_something(client, project, llm, provider_id):
    calls = [
        ("list_images", {"project": project}),
        ("write_predictions", {"project": project, **WRITTEN}),
        ("write_predictions", {"project": project, **WRITTEN, "image": "nope.png"}),
        ("discard_predictions", {"project": project, "confirm": False}),
    ]
    _, said = say(
        client, llm, provider_id, project, *({"tools": [call]} for call in calls), {"text": "Done."}
    )
    assert _told(said) == [
        ("list_images", False),
        ("write_predictions", True),
        ("write_predictions", False),
        ("discard_predictions", False),
    ]


def test_a_call_that_a_person_approved_says_so(client, project, llm, provider_id):
    call = ("discard_predictions", {"project": project, "images": ["c0.png"]})
    session_id, said = say(client, llm, provider_id, project, {"tools": [call]})
    llm.script[:] = [{"text": "Done."}]
    asked = said[-1]["content"]["tool_call_id"]
    answer = {"tool_call_id": asked, "approve": True, "provider_id": provider_id}
    assert client.post(f"/agent/sessions/{session_id}/approvals", json=answer).is_success
    wait_idle(client, session_id)
    assert _told(messages(client, session_id)) == [("discard_predictions", True)]


@pytest.mark.parametrize(
    ("name", "arguments", "stores"),
    [
        ("lift_box3d", {}, False),
        ("lift_box3d", {"save_as_prediction": "car"}, True),
        ("scene_box", {"save_as_prediction": "car"}, True),
        ("fit_scene_box", {"save_as_prediction": "car"}, True),
        ("segment", {"save_as_prediction": "car"}, True),
        ("detect", {"save_as_predictions": False}, False),
        ("detect", {"save_as_predictions": True}, True),
        ("run_preannotation", {}, True),
        ("wait_job", {}, False),
        ("set_schema", {"dry_run": True}, False),
        ("delete_class", {}, False),
        ("delete_class", {"confirm": True}, True),
    ],
)
def test_a_tool_knows_which_of_its_calls_store_something(name: str, arguments: dict, stores: bool) -> None:
    assert tools.find(name).stores(arguments) is stores


def test_every_argument_that_stores_what_was_found_is_named() -> None:
    """A tool that only looks unless it is told to keep something says with which argument."""
    keeping = {tool.name: tool.keeps_with for tool in tools.every_tool(None) if tool.scope == "read"}
    asked = {
        tool.name: next((name for name in tool.properties() if name.startswith("save_as")), None)
        for tool in tools.every_tool(None)
        if tool.scope == "read"
    }
    assert keeping == asked
