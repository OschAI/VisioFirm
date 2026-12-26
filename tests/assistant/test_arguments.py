"""What a model sends as arguments is read as its type, or refused in words that name the argument."""

from __future__ import annotations

import pytest

from tests.assistant.people import Person, new_project
from visiofirm.agent.tools.arguments import Arguments


@pytest.fixture(scope="module")
def project(people: dict[str, Person], org: str) -> str:
    return new_project(people["owner"], org, "Arguments", "Bounding Box")


@pytest.mark.parametrize("given", ["5", 5, 5.0])
def test_a_number_may_come_as_text(given: object) -> None:
    assert Arguments(limit=given).integer("limit", 50) == 5


def test_one_given_as_null_is_left_out() -> None:
    args = Arguments(limit=None, ref=None, draft=None)
    assert args.integer("limit", 50) == 50 and args.maybe_text("ref") is None and args.flag("draft", True)


def test_a_required_one_is_missed() -> None:
    with pytest.raises(KeyError, match="image"):
        Arguments().text("image")
    with pytest.raises(KeyError, match="video_id"):
        Arguments().integer("video_id")


@pytest.mark.parametrize("given", [["i0.png"], {"name": "i0.png"}, True])
def test_one_of_another_type_is_named(given: object) -> None:
    with pytest.raises(TypeError, match="image"):
        Arguments(image=given).text("image")


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("set_project_visibility", {"visibility": "everyone", "confirm": True}),
        ("delete_annotations", {"images": ["i1.png"], "kind": "everything", "confirm": True}),
        ("view_image", {"image": ["i0.png"]}),
        ("query_items", {"where": ["i0.png"]}),
    ],
)
def test_the_model_is_told_which_argument_is_wrong(
    people: dict[str, Person], project: str, tool: str, arguments: dict[str, object]
) -> None:
    told = people["owner"].refused(tool, project=project, **arguments)
    assert told.startswith(f"Bad arguments for {tool}: ")


def test_the_model_is_told_which_argument_is_missing(people: dict[str, Person], project: str) -> None:
    told = people["owner"].refused("view_image", project=project)
    assert told == "Bad arguments for view_image: image is missing"


def test_what_does_not_fit_is_told_in_one_line(people: dict[str, Person], project: str) -> None:
    told = people["owner"].refused("query_items", project=project, where=["i0.png"])
    assert "\n" not in told and "pydantic" not in told, told
