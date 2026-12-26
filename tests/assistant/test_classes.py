"""The tools for classes: a hotkey given as null goes, a kind given as null is refused."""

from __future__ import annotations

import pytest

from tests.assistant.people import Person, new_project


@pytest.fixture(scope="module")
def project(people: dict[str, Person], org: str) -> str:
    return new_project(people["owner"], org, "Classes", images=0)


def test_a_hotkey_given_as_null_is_cleared(people, project) -> None:
    owner = people["owner"]
    assert owner.call("set_class_style", project=project, **{"class": "car"}, hotkey="c")["hotkey"] == "c"
    kept = owner.call("set_class_style", project=project, **{"class": "car"}, stroke_width=3)
    assert "hotkey" not in kept  # left out, it stays
    assert owner.call("get_attributes", project=project, class_name="car")["classes"][0]["hotkey"] == "c"
    assert owner.call("set_class_style", project=project, **{"class": "car"}, hotkey=None)["hotkey"] is None
    assert owner.call("get_attributes", project=project, class_name="car")["classes"][0]["hotkey"] is None


@pytest.mark.parametrize("tool", ["delete_annotations", "relabel_annotations"])
def test_a_kind_given_as_null_is_not_all(people, project, tool) -> None:
    more = {"to": "bus"} if tool == "relabel_annotations" else {}
    told = people["owner"].refused(tool, project=project, classes=["car"], kind=None, **more)
    assert told.startswith(f"Bad arguments for {tool}: kind")


@pytest.mark.parametrize("given", [{}, {"meta": None}])
def test_metadata_is_not_cleared_by_leaving_it_out(people, org, given) -> None:
    owner = people["owner"]
    names = {found["name"] for found in owner.client.get("/projects").json()}
    if "Metadata" not in names:
        new_project(owner, org, "Metadata", images=1)
    item = owner.client.get("/projects/Metadata/images").json()[0]["id"]
    owner.call("set_meta", project="Metadata", item_id=item, meta={"site": "A"})
    owner.refused("set_meta", project="Metadata", item_id=item, replace=True, **given)


def test_who_may_write_may_add_a_class(people, org) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "Adding", images=0)
    writer = owner.with_token(scopes=("read", "write"))
    assert "van" in writer.call("add_classes", project=name, classes=["van"])["classes"]
    assert "read-only" in owner.with_token(scopes=("read",)).refused(
        "add_classes", project=name, classes=["x"]
    )
    assert people["viewer"].refused("add_classes", project=name, classes=["x"])
