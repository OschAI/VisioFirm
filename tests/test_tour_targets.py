"""The names the guided tours find their controls by, on the editor of every kind of project."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

# Tools that change or pick what is there, or need a model: no tour asks to draw with them.
NOT_FOR_DRAWING = {"select", "eraser", "fill", "order", "magic"}
BUTTON = re.compile(r"<button\b[^>]*\bid=\"(\w+)-mode\"[^>]*>")
CANVAS = re.compile(r"<canvas\b[^>]*\bid=\"(?:labeling|video)-canvas\"[^>]*>")


@pytest.fixture(scope="module")
def people():
    """A client of an owner, and one of a viewer of the workspace "tour-names"."""
    import visiofirm
    from visiofirm.accounts.user import create_user, init_db

    init_db()
    app = visiofirm.create_app()
    with TestClient(app):
        clients = {}
        for name in ("tnowner", "tnviewer"):
            create_user("Tour", "Names", name, f"{name}@tour.test", "pw-long-enough", "")
            clients[name] = TestClient(app)
            clients[name].post("/auth/login", data={"identifier": name, "password": "pw-long-enough"})
        owner = clients["tnowner"]
        assert owner.post("/api/v1/orgs", json={"name": "Tour names"}).status_code == 201
        body = {"username": "tnviewer", "role": "viewer"}
        assert owner.put("/api/v1/orgs/tour-names/members", json=body).status_code == 200
        yield owner, clients["tnviewer"]


def _page(client: TestClient, project: str) -> str:
    answer = client.get(f"/annotation/{project}")
    assert answer.status_code == 200
    return answer.text


def _tasks(*kinds: str) -> dict:
    return {
        "setup_type": "Multi-task",
        "tasks": [{"key": kind, "type": kind, "name": kind, "classes": ["thing"]} for kind in kinds],
    }


def _preset(name: str) -> dict:
    return {"setup_type": name, "classes": ["thing"]}


@pytest.mark.parametrize(
    ("project", "tools", "canvas"),
    [
        (_preset("Bounding Box"), {"rect"}, "box-canvas"),
        (_preset("Oriented Bounding Box"), {"rect"}, "box-canvas"),
        (_preset("Segmentation"), {"polygon"}, "other-canvas"),
        (_preset("Semantic Segmentation"), {"brush", "polygon"}, "other-canvas"),
        (_preset("3D Bounding Box"), {"box3d"}, "box-canvas"),
        (_preset("Text Recognition (OCR)"), {"rect", "polygon"}, "box-canvas"),
        (_preset("Classification"), set(), None),
        (_tasks("keypoints"), {"keypoints"}, "other-canvas"),
        (_tasks("polyline"), {"polyline"}, "other-canvas"),
        (_tasks("point"), {"point"}, "other-canvas"),
        (_preset("Video Detection"), {"rect"}, "box-canvas"),
        (_preset("Video Segmentation"), {"polygon"}, "other-canvas"),
        (_preset("Video Keypoints"), {"keypoints"}, "other-canvas"),
    ],
    ids=lambda value: (
        value.get("tasks", [{"key": value["setup_type"]}])[0]["key"] if isinstance(value, dict) else ""
    ),
)
def test_every_drawing_tool_and_the_canvas_carry_their_name(people, project, tools, canvas) -> None:
    owner, _ = people
    made = owner.post("/api/v1/projects", json={"name": f"Tour names {abs(hash(str(project)))}", **project})
    assert made.status_code == 201, made.text
    page = _page(owner, made.json()["name"].replace(" ", "_"))
    drawing = {found[1]: found[0] for found in BUTTON.finditer(page) if found[1] not in NOT_FOR_DRAWING}
    assert set(drawing) == tools
    assert [tool for tool, button in drawing.items() if 'data-tour="draw-tool"' not in button] == []
    named = re.search(r'data-tour="([^"]+)"', CANVAS.search(page)[0])
    assert (named[1] if named else None) == canvas


@pytest.mark.parametrize(
    ("project", "names"),
    [(_preset("Video Detection"), {"classes", "track"}), ({"template": "count_video_events"}, set())],
    ids=["boxes", "events"],
)
def test_a_video_without_a_drawing_tool_has_no_step_on_drawing(people, project, names) -> None:
    owner, _ = people
    body = {"name": f"Tour draws {len(names)}", **project}
    made = owner.post("/api/v1/projects", json=body)
    assert made.status_code == 201, made.text
    page = _page(owner, made.json()["name"].replace(" ", "_"))
    assert {"classes", "track"} & set(re.findall(r'data-tour="([^"]+)"', page)) == names


def test_the_page_says_whose_project_it_is_and_who_can_only_look(people) -> None:
    owner, viewer = people
    sample = owner.post("/api/v1/projects/sample", json={"org": "tour-names"}).json()["project"]
    body = {"name": "Tour names own", "org": "tour-names", **_preset("Bounding Box")}
    assert owner.post("/api/v1/projects", json=body).status_code == 201

    def header(client: TestClient, project: str) -> set[str]:
        tag = re.search(r'<div[^>]*id="vf-tutorial"[^>]*>', _page(client, project))[0]
        return {name for name in ("data-own", "data-look-only") if name in tag}

    assert header(owner, sample) == set()
    assert header(owner, "Tour_names_own") == {"data-own"}
    assert header(viewer, "Tour_names_own") == {"data-own", "data-look-only"}


def test_a_viewer_cannot_approve(people) -> None:
    owner, viewer = people
    sample = owner.post("/api/v1/projects/sample", json={"org": "tour-names"}).json()["project"]
    images = f"/api/v1/projects/{sample}/images/harbour-1.png/annotations"
    assert viewer.get(images).status_code == 200
    assert viewer.put(images, json={"annotations": []}).status_code == 403
    button = re.compile(r'<button[^>]*id="approve-btn"[^>]*>')
    assert "disabled" in button.search(_page(viewer, sample))[0]
    assert "disabled" not in button.search(_page(owner, sample))[0]
