"""Filters on custom columns, from each way in: a list arrives as a list, and images and videos are compared alike."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator

import pytest
from live_server import serving
from pydantic import JsonValue

import visiofirm
from visiofirm import AsyncClient, Client
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.cli import main
from visiofirm.config import get_settings
from visiofirm.core.fields import AttributeDef
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.errors import VisioFirmError
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas.labels import ItemResponseSave, SchemaUpdate
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import storing

MOODS = ["good", "good, x", "bad"]  # of the first three items; the fourth has no answer
FIELDS: list[dict[str, JsonValue]] = [
    {"key": "mood", "type": "choice", "options": MOODS},
    {"key": "people", "type": "number"},
    {"key": "seen", "type": "date"},
    {"key": "marks", "type": "multi", "options": ["blur", "glare", "glare x"]},
]
SEEN = ["2026-01-05", "2026-01-10", "2025-12-31"]
MARKS: list[list[JsonValue]] = [["blur", "glare"], ["blur"], ["glare x"]]
Where = dict[str, JsonValue]
Ask = Callable[[Where], list[int]]

FOUND: list[tuple[Where, list[int]]] = [
    ({"col.mood__ne": ["good", "bad"]}, [1, 3]),
    ({"col.mood__ne": ["good, x"]}, [0, 2, 3]),
    ({"col.mood__in": ["good, x", "bad"]}, [1, 2]),
    ({"col.mood": ["good", "good, x"]}, [0, 1]),
    ({"col.mood__in": []}, []),
    ({"col.mood__ne": []}, [0, 1, 2, 3]),
    ({"col.people__in": [0, 2]}, [0, 2]),
    ({"col.people__ne": [0, 2]}, [1, 3]),
    ({"col.mood__ne": ["good"], "col.people__in": [0, 1]}, [1]),
    ({"col.mood": "good,bad"}, [0, 2]),
    ({"col.people__gte": 1}, [1, 2]),
    ({"col.people__lt": 1}, [0]),
    ({"col.people__ne": 1}, [0, 2, 3]),
    ({"col.seen__gte": "2026-01-01"}, [0, 1]),
    ({"col.seen__gt": "2026-01-05"}, [1]),
    ({"col.seen__lte": "2026-01-05"}, [0, 2]),
    ({"col.seen": "2026-01-05"}, [0]),
    ({"col.seen__in": ["2026-01-05", "2025-12-31"]}, [0, 2]),
    ({"col.seen__ne": "2026-01-05"}, [1, 2, 3]),
    ({"col.marks__has": "glare"}, [0]),
    ({"col.marks__contains": "GLARE"}, [0, 2]),
    ({"col.marks__exists": True}, [0, 1, 2]),
    ({"col.marks__exists": False}, [3]),
]
REFUSED: list[Where] = [
    {f"col.{key}__{op}": value}
    for key, op, value in (
        ("mood", "contains", ["good"]),
        ("mood", "contains", []),
        ("mood", "has", ["good"]),
        ("people", "gte", [1]),
        ("people", "lt", [1, 2]),
        ("mood", "exists", [True]),
        ("mood", "not_in", ["good"]),
    )
]
WRONG: list[Where] = [
    {"col.people__gte": "nan"},
    {"col.people__lt": "inf"},
    {"col.people": "nan"},
    {"col.people__ne": ["nan"]},
    {"col.people__gte": "1" + "0" * 400},
    {"col.seen__gte": "soon"},
    {"col.none": "x"},
]


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, str]]:
    init_db()
    username = f"lists{uuid.uuid4().hex[:6]}"
    create_user("Column", "Lists", username, f"{username}@test.local", "pw-long-enough", "acme")
    with serving(visiofirm.create_app()) as url:
        yield url, generate_api_key(get_user_by_username(username).id)


def _made(server: tuple[str, str], setup_type: str) -> ProjectRepository:
    name = f"Lists{uuid.uuid4().hex[:8]}"
    with Client(server[0], api_key=server[1]) as client:
        client.create_project(name, setup_type=setup_type, classes=["car"])
    repo = ProjectRepository.open(get_settings().projects_dir / name)
    columns = [
        ColumnDoc.model_validate({"key": key, "name": key, "source": {"type": "field", "field": key}})
        for key in ("mood", "people", "seen", "marks")
    ]
    fields = [AttributeDef.model_validate(field) for field in FIELDS]
    document = read_schema(repo).model_copy(update={"fields": fields, "columns": columns})
    apply_schema(repo, SchemaUpdate(document=document, confirm=True))
    return repo


@pytest.fixture(scope="module")
def pictures(server: tuple[str, str]) -> ProjectRepository:
    repo = _made(server, "Bounding Box")
    repo.images.add([(str(repo.images.path(f"{n}.png")), 64, 48) for n in range(4)])
    for number, (record, mood) in enumerate(zip(repo.images.all(), MOODS, strict=False)):
        values: dict[str, JsonValue] = {"mood": mood, "people": number, "seen": SEEN[number]}
        values["marks"] = MARKS[number]
        storing.save_response(repo, record.image_id, ItemResponseSave(values=values), user_id=None)
    return repo


@pytest.fixture(scope="module")
def videos(server: tuple[str, str]) -> ProjectRepository:
    repo = _made(server, "Video Detection")
    size = {"duration": 1.0, "fps": 5.0, "frame_count": 5, "width": 64, "height": 48}
    ids = [repo.videos.add(VideoRecord(0, path=f"{n}.mp4", name=f"{n}.mp4", **size)) for n in range(4)]
    for number, mood in enumerate(MOODS):
        values: dict[str, JsonValue] = {"mood": mood, "people": number, "seen": SEEN[number]}
        values["marks"] = MARKS[number]
        storing.save_response(repo, ids[number], ItemResponseSave(values=values), user_id=None)
    return repo


def _numbers(names: list[str]) -> list[int]:
    return sorted(int(name.split(".")[0]) for name in names)


def _blocking(server: tuple[str, str], project: str, where: Where) -> list[int]:
    with Client(server[0], api_key=server[1]) as client:
        found = client.project(project)
        images = [image.filename for image in found.images(where=where)]
        assert found.image_counts(where).matching == len(images)
        assert sorted(image.filename for image in found.sample(9, where=where)) == sorted(images)
        for place, name in enumerate(images):
            assert found.image_position(name, where) == place
    return _numbers(images)


def _async(server: tuple[str, str], project: str, where: Where) -> list[int]:
    async def ask() -> list[int]:
        async with AsyncClient(server[0], api_key=server[1]) as client:
            found = await client.project(project)
            images = [image.filename async for image in found.images(where=where)]
            assert (await found.image_counts(where)).matching == len(images)
            return _numbers(images)

    return asyncio.run(ask())


def _assistant(server: tuple[str, str], project: str, where: Where) -> list[int]:
    with Client(server[0], api_key=server[1]) as client:
        path = {"name": "query_items"}
        body: dict[str, JsonValue] = {"arguments": {"project": project, "where": where}}
        answer = client._call("POST", "/agent/tools/{name}", path, json=body)
    if answer.get("isError"):
        raise VisioFirmError(answer["content"][0]["text"])
    items = json.loads(answer["content"][0]["text"])["items"]
    return _numbers([item.get("image") or item["video"] for item in items])


SENDERS = {"blocking": _blocking, "async": _async, "assistant": _assistant}


@pytest.mark.parametrize("sender", SENDERS)
def test_a_list_is_compared_value_by_value(
    server: tuple[str, str], pictures: ProjectRepository, sender: str
) -> None:
    for where, expected in FOUND:
        assert SENDERS[sender](server, pictures.folder, where) == expected, where


@pytest.mark.parametrize("sender", SENDERS)
def test_an_operator_that_takes_no_list_refuses_one(
    server: tuple[str, str], pictures: ProjectRepository, sender: str
) -> None:
    for where in REFUSED:
        with pytest.raises(VisioFirmError, match=r"takes one value|It takes eq, ne|true or false"):
            SENDERS[sender](server, pictures.folder, where)


def test_the_assistant_reads_the_columns_of_videos_the_same_way(
    server: tuple[str, str], videos: ProjectRepository
) -> None:
    for where, expected in FOUND:
        assert _assistant(server, videos.folder, where) == expected, where
    for where in REFUSED:
        with pytest.raises(VisioFirmError, match=r"takes one value|It takes eq, ne|true or false"):
            _assistant(server, videos.folder, where)


@pytest.mark.parametrize("project", ["pictures", "videos"])
def test_a_value_that_cannot_be_compared_is_refused(
    server: tuple[str, str], project: str, request: pytest.FixtureRequest
) -> None:
    name = request.getfixturevalue(project).folder
    for where in WRONG:
        with pytest.raises(VisioFirmError):
            pytest.fail(f"{where}: {_assistant(server, name, where)}")


def test_a_filter_tree_and_a_list_both_narrow(server: tuple[str, str], pictures: ProjectRepository) -> None:
    where: Where = {
        "col.mood__ne": ["good", "bad"],
        "filter": {"key": "filename", "op": "ne", "value": "3.png"},
    }
    assert _blocking(server, pictures.folder, where) == _async(server, pictures.folder, where) == [1]


def test_the_command_line_sends_a_list_in_its_filter(
    server: tuple[str, str], pictures: ProjectRepository, tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("VISIOFIRM_URL", server[0])
    monkeypatch.setenv("VISIOFIRM_API_KEY", server[1])
    spec = tmp_path / "filter.json"

    def split(rule: JsonValue) -> int:
        spec.write_text(json.dumps(rule))
        to = ("--set", "split=val", "--project", pictures.folder)
        return main(["bulk", "split", "--filter", str(spec), *to])

    assert split({"key": "col", "column": "mood", "op": "ne", "value": ["good", "bad"]}) == 0
    assert _blocking(server, pictures.folder, {"split": "val"}) == [1, 3]
    capsys.readouterr()
    assert split({"key": "col.people__gte", "value": [0]}) == 1
    assert "takes one value" in capsys.readouterr().err
