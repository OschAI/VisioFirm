"""Projects with all that only VisioFirm's own format carries: tasks, fields, columns, metadata, events."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager

from conftest import ensure_organisation
from fastapi.testclient import TestClient

import visiofirm
from formats.projects import add_classes, draw_on_items, draw_on_video, empty_project
from formats.shapes import CLASSES, FORMULA, NOTE, OBJECTS, RESEARCH
from visiofirm.accounts.user import generate_api_key
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.users import get_account_store

FIELDS = [
    {"key": "site", "type": "select", "options": ["=A1", 'b, "c"']},
    {"key": "remark", "type": "text"},
    {"key": "people", "type": "count", "min": 0},
    {"key": "seen_on", "type": "date"},
]
COLUMNS = [
    {"key": "site", "name": "Site, <1>", "source": {"type": "field", "field": "site"}},
    {"key": "camera", "name": "=Camera", "source": {"type": "meta", "meta": "camera"}},
]
VALUES = {"site": 'b, "c"', "remark": NOTE, "people": 2, "seen_on": "2026-02-03"}
META = {"camera": "=dash & 7", "shift": 2, "place": {"room": 'a, "b"'}}


@contextmanager
def _server() -> Iterator[TestClient]:
    ensure_organisation()
    with TestClient(visiofirm.create_app()) as client:
        key = generate_api_key(get_account_store().users()[0].id)
        client.headers["Authorization"] = f"Bearer {key}"
        client.base_url = f"{client.base_url}/api/v1"
        yield client


def _answer(repo: ProjectRepository, item: int, answers: Mapping[str, object]) -> None:
    """Give the project its fields and columns, and one item its values and metadata."""
    at = f"/projects/{repo.folder}"
    with _server() as client:
        document = client.get(f"{at}/schema").json()
        document |= {"fields": FIELDS, "columns": COLUMNS, "field_weights": {"site": 2.0}}
        document["tasks"][0]["classes"][0]["hotkey"] = "7"
        for method, path, body in (
            ("PUT", f"{at}/schema", {"document": document}),
            ("PATCH", f"{at}/items/{item}/meta", {"meta": META}),
            ("PUT", f"{at}/items/{item}/response", {"values": VALUES, **answers}),
        ):
            answer = client.request(method, path, json=body)
            assert answer.is_success, f"{path}: {answer.text}"


def _images() -> ProjectRepository:
    """Boxes on three pictures, and the weather of the first, which has the values."""
    repo = empty_project("box", "image")
    draw_on_items(repo.for_task("box"), "box")
    repo.tasks.add("weather", "classification", 'Weather, "1"')
    add_classes(repo, "weather", CLASSES[:2])
    first = repo.images.all()[0].image_id
    repo.for_task("weather").annotations.replace(first, OBJECTS["classification"][0], user_id=None)
    _answer(repo, first, {})
    return repo


def _videos() -> ProjectRepository:
    repo = empty_project("box", "video")
    draw_on_video(repo, "box")
    for key in ("event", "segment"):
        repo.tasks.add(key, key, f"The {key}s")
        add_classes(repo, key, CLASSES[:2])
    event = {"label": RESEARCH, "frame": 5, "values": {"difficult": True, "note": NOTE}}
    segment = {"label": FORMULA, "frame": 21, "end_frame": 50}
    video = repo.videos.all()[1]
    _answer(repo, video.video_id, {"events": [event], "segments": [segment]})
    return repo


WHOLE: dict[str, Callable[[], ProjectRepository]] = {"everything-image": _images, "everything-video": _videos}
