"""An image with very many objects is answered with the first of them, and with how many there are."""

from __future__ import annotations

import pytest

from tests.assistant.people import Person, new_project
from visiofirm.agent.tools import answers

PREDICTED = [{"label": "car", "bbox": [i, 1, 5, 5], "confidence": 0.5} for i in range(5)]
DRAWN = [{"label": "bus", "bbox": [i, 20, 5, 5]} for i in range(4)]


@pytest.fixture(scope="module")
def where(people: dict[str, Person], org: str) -> dict[str, object]:
    owner = people["owner"]
    image = {"project": new_project(owner, org, "Crowded", images=1), "image": "i0.png"}
    owner.call("save_annotations", project=image["project"], annotations={"i0.png": DRAWN}, confirm=True)
    owner.call("write_predictions", **image, predictions=PREDICTED)
    return image


def test_the_annotations_of_an_image_are_limited(people, where) -> None:
    owner = people["owner"]
    some = owner.call("get_annotations", **where, limit=3)
    assert len(some["annotations"]) == len(some["predictions"]) == 3
    assert some["total"] == {"annotations": 4, "predictions": 5}
    every = owner.call("get_annotations", **where)
    assert (len(every["annotations"]), len(every["predictions"])) == (4, 5)
    assert every["total"] == some["total"] and every["etag"] == some["etag"]


def test_so_are_those_beside_a_picture(people, where) -> None:
    out = people["owner"].answer("view_image", **where, limit=2)
    told = out["structuredContent"]
    assert len(told["annotations"]) == 2 and told["total"] == 9
    assert "2 of 9" in out["content"][0]["text"]


def test_so_are_those_of_a_version(people, where) -> None:
    owner = people["owner"]
    ref = owner.call("commit", project=where["project"], message="Four")["sha"]
    held = owner.call("get_annotations", **where, ref=ref, limit=1)
    assert len(held["annotations"]) == 1 and held["total"] == {"annotations": 4}


def test_without_a_limit_there_is_one(people, where, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(answers, "LISTED", 2)
    assert len(people["owner"].call("get_annotations", **where)["predictions"]) == 2


@pytest.mark.parametrize("tool", ["get_annotations", "view_image"])
def test_a_limit_is_at_least_one(people, where, tool: str) -> None:
    assert people["owner"].refused(tool, **where, limit=0).startswith(f"Bad arguments for {tool}: limit")
