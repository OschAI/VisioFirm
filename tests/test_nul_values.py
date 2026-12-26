"""NUL characters: PostgreSQL can neither store one in a text column nor read one in a JSON value.

One stored as the escape \\u0000 would break every filter on the project, so
values that carry one are refused, or left out of an import, on both databases.
"""

from __future__ import annotations

import io
import json
import os
import uuid
from collections.abc import Callable, Iterator
from importlib import import_module

import numpy as np
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import ColumnElement, Connection, Integer, cast, func, literal, select, update
from sqlalchemy.exc import DataError

from visiofirm.config import get_settings
from visiofirm.core.fields import load_values
from visiofirm.core.versions import to_annotations
from visiofirm.db import agent_journal as journal
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image, project_class, project_schema, template
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.annotating import undoing

ESCAPED = r"C:\u0000"  # no NUL, though it looks like one once escaped
on_postgresql = pytest.mark.skipif(
    not os.environ.get("VISIOFIRM_DATABASE_URL", "").startswith("postgresql"), reason="needs PostgreSQL"
)


def _png(seed: int) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.full((48, 64, 3), seed * 40, np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    name = f"nul{uuid.uuid4().hex[:6]}"
    create_user("Nul", "Writer", name, f"{name}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app()) as found:
        found.headers["Authorization"] = f"Bearer {key}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


def _import(client: TestClient, project: str, files: dict[str, bytes]) -> dict:
    upload = client.post("/uploads").json()["upload_id"]
    sent = [("files", (name, data, "application/octet-stream")) for name, data in files.items()]
    assert client.post(f"/uploads/{upload}/batch", files=sent).json()["rejected"] == []
    answer = client.post(f"/projects/{project}/imports", json={"upload_id": upload})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _project(client: TestClient, setup_type: str = "Bounding Box") -> str:
    name = f"Nul{uuid.uuid4().hex[:6]}"
    body = {"name": name, "setup_type": setup_type, "classes": ["car"]}
    assert client.post("/projects", json=body).status_code == 201
    return name


@pytest.fixture
def project(client: TestClient) -> str:
    """Two images, a car class with a text attribute, and a text item field."""
    name = _project(client)
    fields = [{"key": "note", "type": "text"}]
    assert client.put(f"/projects/{name}/classes/car/schema", json={"attributes": fields}).is_success
    doc = client.get(f"/projects/{name}/schema").json() | {"fields": fields}
    assert client.put(f"/projects/{name}/schema", json={"document": doc}).is_success
    _import(client, name, {"a.png": _png(1), "b.png": _png(2)})
    return name


def _ids(client: TestClient, project: str) -> dict[str, int]:
    return {found["filename"]: found["id"] for found in client.get(f"/projects/{project}/images").json()}


def _having(client: TestClient, project: str, key: str, name: str, value: str) -> list[str]:
    rule = json.dumps({"key": key, "name": name, "op": "eq", "value": value})
    answer = client.get(f"/projects/{project}/images/page", params={"filter": rule})
    assert answer.status_code == 200, answer.text
    return [found["filename"] for found in answer.json()["items"]]


# ------------------------------------------------------------- the database's answers
@on_postgresql
@pytest.mark.parametrize(
    ("value", "says"),
    [
        (literal("a\0b"), "NUL characters"),
        (func.convert_from(b"\xff", "UTF8"), "encoding"),
        (cast(literal(2**40), Integer), "range"),
    ],
)
def test_a_value_postgresql_cannot_hold_is_the_callers_fault(value: ColumnElement, says: str) -> None:
    with connection() as conn, pytest.raises(ValidationFailed, match=says):
        conn.execute(select(value))


@on_postgresql
@pytest.mark.parametrize("sql", ["SELECT 1 / 0", "SELECT CAST('abc' AS integer)"])
def test_a_fault_of_our_own_sql_is_not(sql: str) -> None:
    with connection() as conn, pytest.raises(DataError):
        conn.exec_driver_sql(sql)


# ------------------------------------------------------------- what filters read
def test_a_nul_in_an_attribute_is_refused(client: TestClient, project: str) -> None:
    url = f"/projects/{project}/images"
    car = {"label": "car", "bbox": [2, 2, 10, 10]}
    kept = client.put(
        f"{url}/b.png/annotations", json={"annotations": [car | {"attributes": {"note": ESCAPED}}]}
    )
    assert kept.status_code == 200, kept.text
    refused = client.put(
        f"{url}/a.png/annotations", json={"annotations": [car | {"attributes": {"note": "a\0b"}}]}
    )
    assert _having(client, project, "attribute", "note", ESCAPED) == ["b.png"]
    assert refused.status_code == 400 and "note: must not contain NUL characters" in refused.json()["detail"]


def test_a_nul_in_an_item_field_is_refused(client: TestClient, project: str) -> None:
    ids = _ids(client, project)
    url = f"/projects/{project}/items"
    assert client.put(f"{url}/{ids['b.png']}/response", json={"values": {"note": "x"}}).status_code == 200
    refused = client.put(f"{url}/{ids['a.png']}/response", json={"values": {"note": "a\0b"}})
    assert _having(client, project, "field", "note", "x") == ["b.png"]
    assert not refused.is_success and "must not contain NUL characters" in refused.text


@pytest.mark.parametrize("meta", [{"site": "a\0b"}, {"site": {"in": ["a\0b"]}}, {"si\0te": "x"}])
def test_a_nul_in_metadata_is_refused(client: TestClient, project: str, meta: dict) -> None:
    ids = _ids(client, project)
    kept = client.patch(f"/projects/{project}/items/{ids['b.png']}/meta", json={"meta": {"site": ESCAPED}})
    assert kept.status_code == 200
    answers = [
        client.patch(f"/projects/{project}/items/{ids['a.png']}/meta", json={"meta": meta}),
        client.post(f"/projects/{project}/items/meta", json={"items": [{"filename": "a.png", "meta": meta}]}),
    ]
    tools = [{"item_id": ids["a.png"], "meta": meta}, {"items": {"a.png": meta}}]
    asked = [
        client.post("/agent/tools/set_meta", json={"arguments": {"project": project, **arguments}})
        for arguments in tools
    ]
    assert _having(client, project, "meta", "site", ESCAPED) == ["b.png"]
    assert [answer.status_code for answer in answers] == [400, 400]
    for answer in (*answers, *asked):
        assert "must not contain NUL characters" in answer.text


@pytest.mark.parametrize("raw", [r'"a\ud800b"', "Infinity", "NaN", "1e999"])
def test_other_values_postgresql_cannot_read_are_refused(client: TestClient, project: str, raw: str) -> None:
    ids = _ids(client, project)
    refused = client.patch(
        f"/projects/{project}/items/{ids['a.png']}/meta",
        content=f'{{"meta": {{"site": {raw}}}}}',
        headers={"Content-Type": "application/json"},
    )
    assert _having(client, project, "meta", "site", "x") == []
    # No schema takes half a character as text; that a number cannot be kept is found later.
    says = (422, "valid string") if "ud800" in raw else (400, "'site' must not contain")
    assert refused.status_code == says[0] and says[1] in refused.json()["detail"]
    sidecar = f'{{"c.png": {{"site": {raw}, "shift": "night"}}}}'
    assert (
        len(_import(client, project, {"c.png": _png(3), "metadata.json": sidecar.encode()})["rejected"]) == 1
    )
    assert _having(client, project, "meta", "shift", "night") == ["c.png"]


def test_a_rejected_file_is_told_whatever_its_name() -> None:
    told = RejectedFile(filename="\udc80 é.png", reason="no image")
    assert json.loads(told.model_dump_json())["filename"] == "\\udc80 é.png"


def _migrate(conn: Connection) -> None:
    with Operations.context(MigrationContext.configure(conn)):
        import_module("visiofirm.db.migrations.versions.0025_readable_json").upgrade()


def test_the_migration_makes_stored_values_readable(client: TestClient, project: str) -> None:
    ids = _ids(client, project)
    values = {
        "a.png": {
            "site": "a\0b\ud800",
            "n": [float("inf"), "x", "x\0", "\0", " "],
            "two": "good",
            "two\0": "bad",
            "\0two": "bad",
        },
        "b.png": {"site": f"{ESCAPED} \U0001f600"},
    }
    with transaction() as conn:
        for name, meta in values.items():
            conn.execute(update(image).where(image.c.id == ids[name]).values(meta=json.dumps(meta)))
        _migrate(conn)
        stored = select(image.c.meta).where(image.c.id.in_(ids.values())).order_by(image.c.path)
        clean = {"site": "ab", "n": [None, "x", "x", "?", " "], "two": "good"}
        assert [json.loads(meta) for meta in conn.scalars(stored)] == [clean, values["b.png"]]
    assert _having(client, project, "meta", "site", "ab") == ["a.png"]


def test_a_stored_schema_opens_after_the_migration(client: TestClient, project: str) -> None:
    """Checked as it is read, one with a NUL in a default would shut the project."""
    fields = [
        {"key": "note", "type": "text", "default": "a\0b"},
        {"key": "code", "type": "text", "default": "a\0b", "pattern": "a[\0]b"},
        {"key": "size", "type": "select", "options": ["s", "s\0", "\0", "l\0"], "default": "l\0"},
        {"key": "blank", "type": "multi", "options": ["\0"], "default": ["\0"]},
        {"key": "grade", "type": "rating", "max": float("inf"), "default": 7},
        {"key": "mark", "type": "select", "options": ["s", "\0"], "default": "\0"},
        {"key": "far", "type": "text", "show_if": {"field": "grade", "equals": float("inf")}},
        {"key": "sure", "type": "text", "show_if": {"field": "mark", "equals": "\0"}, "default": "y"},
    ]
    clean = [
        {"key": "note", "type": "text", "default": "ab"},
        {"key": "code", "type": "text", "pattern": "a[\0]b"},
        {"key": "size", "type": "select", "options": ["s", "?", "l"], "default": "l"},
        {"key": "blank", "type": "multi", "options": ["?"], "default": ["?"]},
        {"key": "grade", "type": "rating", "default": 7},
        {"key": "mark", "type": "select", "options": ["s", "?"], "default": "?"},
        {"key": "far", "type": "text"},
        {
            "key": "sure",
            "type": "text",
            "show_if": {"field": "mark", "equals": "?", "in": None},
            "default": "y",
        },
    ]
    key = client.post("/templates", json={"name": f"T{project}", "project": project}).json()["key"]
    project_id = (
        select(image.c.project_id).where(image.c.id == _ids(client, project)["a.png"]).scalar_subquery()
    )
    with transaction() as conn:
        latest = conn.execute(
            select(project_schema.c.id, project_schema.c.document)
            .where(project_schema.c.project_id == project_id)
            .order_by(project_schema.c.version.desc())
        ).first()
        document = json.dumps(json.loads(latest.document) | {"fields": fields})
        conn.execute(update(project_schema).where(project_schema.c.id == latest.id).values(document=document))
        conn.execute(update(template).where(template.c.key == key).values(document=document))
        conn.execute(
            update(project_class)
            .where(project_class.c.project_id == project_id)
            .values(attributes=json.dumps(fields))
        )
        _migrate(conn)

    def given(found: list[dict]) -> list[dict]:
        return [{name: defn[name] for name in kept} for kept, defn in zip(clean, found, strict=True)]

    assert client.get(f"/projects/{project}").status_code == 200
    schema = client.get(f"/projects/{project}/schema").json()
    assert given(schema["fields"]) == given(schema["tasks"][0]["classes"][0]["attributes"]) == clean
    url = f"/projects/{project}/images/a.png/annotations"
    saved = client.put(url, json={"annotations": [{"label": "car", "bbox": [2, 2, 10, 10]}]})
    assert saved.status_code == 200, saved.text
    assert client.get(url).json()["annotations"][0]["attributes"] == {
        "note": "ab",
        "size": "l",
        "blank": ["?"],
        "grade": 7,
        "mark": "?",
        "sure": "y",
    }
    assert key in [found["key"] for found in client.get("/templates").json()]
    made = client.post("/projects", json={"name": f"From{key}", "template": key})
    assert made.status_code == 201, made.text
    assert given(client.get(f"/projects/From{key}/schema").json()["fields"]) == clean


def test_an_undo_brings_no_nul_back(client: TestClient, project: str) -> None:
    session = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/projects/{project}/images/b.png/annotations"
    car = {"label": "car", "bbox": [2, 2, 10, 10], "attributes": {"note": "x"}}
    assert client.put(url, json={"annotations": [car]}).is_success
    repo = ProjectRepository.open(get_settings().projects_dir / project)
    image_id = _ids(client, project)["b.png"]
    (row,) = repo.annotations.rows(image_id)
    entry = {
        "image_id": image_id,
        "project_id": repo.project_id,
        "rows": [row | {"attributes": json.dumps({"note": "a\0b"})}],
    }
    journal.append_entries(session, "journal", [entry])
    assert undoing.undo_session(repo, session)["restored"] == [image_id]
    assert client.get(url).json()["annotations"][0]["attributes"] == {"note": "ab"}
    assert _having(client, project, "attribute", "note", "x") == []


def test_a_version_committed_with_a_nul_comes_back_without_it() -> None:
    """As the migration writes it, so that a choice is still one of its field's options."""
    attributes = {"size": "l\0", "tags": ["\0", "s"], "kept": ESCAPED, "count": 2}
    (found,) = to_annotations(
        [{"label": "car", "kind": "rect", "bbox": [2, 2, 8, 8], "attributes": attributes}]
    )
    assert load_values(found.attributes) == {"size": "l", "tags": ["?", "s"], "kept": ESCAPED, "count": 2}


# ------------------------------------------------------------- imports
@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("metadata.json", json.dumps({"c.png": {"site": "a\0b", "shift": "night"}})),
        ("metadata.csv", "filename,site,shift\nc.png,a\0b,night\n"),
    ],
)
def test_an_import_leaves_out_metadata_with_a_nul(
    client: TestClient, project: str, name: str, content: str
) -> None:
    result = _import(client, project, {"c.png": _png(3), name: content.encode()})
    assert result["new_images"] == 1
    (left_out,) = result["rejected"]
    assert left_out["filename"] == name and "c.png" in left_out["reason"] and "site" in left_out["reason"]
    assert _having(client, project, "meta", "shift", "night") == ["c.png"]
    assert _having(client, project, "meta", "site", "ab") == []


def _labelme(notes: list[str]) -> dict:
    points = [[2, 2], [10, 10]]
    shape = {"label": "car", "shape_type": "rectangle", "points": points}
    shapes = [shape | {"attributes": {"note": note}} for note in notes]
    return {"imagePath": "a.png", "imageHeight": 48, "imageWidth": 64, "shapes": shapes}


def _coco(notes: list[str]) -> dict:
    raw = {"image_id": 1, "category_id": 1, "bbox": [2, 2, 8, 8]}
    return {
        "images": [{"id": 1, "file_name": "a.png"}],
        "categories": [{"id": 1, "name": "car"}],
        "annotations": [raw | {"id": n, "attributes": {"note": note}} for n, note in enumerate(notes, 1)],
    }


def _label_studio(notes: list[str]) -> list[dict]:
    value = {"x": 10, "y": 10, "width": 20, "height": 20, "rectanglelabels": ["car"]}
    region = {"type": "rectanglelabels", "original_width": 64, "original_height": 48, "value": value}
    regions = [region | {"meta": {"attributes": {"note": note}}} for note in notes]
    return [{"data": {"image": "a.png"}, "annotations": [{"result": regions}]}]


@pytest.mark.parametrize("written", [_labelme, _coco, _label_studio])
def test_an_import_says_which_attributes_it_leaves_out(
    client: TestClient, project: str, written: Callable[[list[str]], object]
) -> None:
    document = json.dumps(written(["a\0b", "x"])).encode()
    result = _import(client, project, {"a.json": document})
    assert result["annotated_images"] == 1
    (left_out,) = result["rejected"]
    assert (
        left_out["filename"] == "a.json" and "'note' must not contain NUL characters: 1" in left_out["reason"]
    )
    found = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    assert [annotation["attributes"] or {} for annotation in found] == [{}, {"note": "x"}]
    assert _having(client, project, "attribute", "note", "x") == ["a.png"]


def _coco_text(texts: list[str]) -> str:
    regions = [
        {"id": number, "image_id": 1, "bbox": [2, 2 + 12 * number, 20, 10], "utf8_string": text}
        for number, text in enumerate(texts)
    ]
    return json.dumps({"images": [{"id": 1, "file_name": "a.png"}], "annotations": regions})


def _paddle(texts: list[str]) -> str:
    corners = [[2, 2], [20, 2], [20, 10], [2, 10]]
    return "a.png\t" + json.dumps([{"transcription": text, "points": corners} for text in texts])


def _icdar(texts: list[str]) -> str:
    return "\n".join(f"2,2,20,2,20,10,2,10,{text}" for text in texts)


@pytest.mark.parametrize(
    ("name", "written"), [("coco_text.json", _coco_text), ("det_gt.txt", _paddle), ("a.txt", _icdar)]
)
def test_an_import_keeps_a_region_without_its_nul(
    client: TestClient, name: str, written: Callable[[list[str]], str]
) -> None:
    project = _project(client, "Text Recognition (OCR)")
    result = _import(client, project, {"a.png": _png(1), name: written(["a\0b", "kept"]).encode()})
    assert result["annotated_images"] == 1
    (left_out,) = result["rejected"]
    assert left_out["filename"] == name and "text must not contain NUL characters: 1" in left_out["reason"]
    found = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    assert [annotation["text"] for annotation in found] == ["ab", "kept"]
