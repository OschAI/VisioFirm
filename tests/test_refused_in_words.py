"""What a person got wrong, or somebody else's server did, is said in words: no 500, and no incident for the administrator."""

from __future__ import annotations

import json
import socket
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

import visiofirm
from tests.webhooking import png
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.core.secretbox import seal
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import annotation, incident, llm_provider
from visiofirm.errors import EndpointFailed, ValidationFailed
from visiofirm.schemas.classes import TaskCreate
from visiofirm.sdk import Client

IMAGE = "/projects/InWords/images/a.png"
LONG = "e" * 300


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    init_db()
    create_user("In", "Words", "inwords", "inwords@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username("inwords").id)
    with TestClient(visiofirm.create_app(), raise_server_exceptions=False) as found:
        found.headers["Authorization"] = f"Bearer {key}"
        found.base_url = str(found.base_url) + "/api/v1"
        coco = {
            "images": [{"id": 1, "file_name": "a.png", "width": 32, "height": 32}],
            "categories": [{"id": 1, "name": "car"}, {"id": 2, "name": LONG}],
            "annotations": [
                {"id": n, "image_id": 1, "category_id": n, "bbox": [n, 1, 9, 9], "area": 81, "iscrowd": 0}
                for n in (1, 2)
            ],
        }
        upload = found.post("/uploads").json()["upload_id"]
        files = [("files", ("a.png", png())), ("files", ("coco.json", json.dumps(coco).encode()))]
        assert found.post(f"/uploads/{upload}/batch", files=files).status_code == 200
        made = found.post(
            "/projects",
            json={"name": "InWords", "setup_type": "Bounding Box", "classes": ["car"], "upload_id": upload},
        )
        assert made.status_code == 201, made.text
        upload = found.post("/uploads").json()["upload_id"]
        found.post(f"/uploads/{upload}/batch", files=files[1:])
        found.imported = found.post("/projects/InWords/imports", json={"upload_id": upload}).json()
        yield found


@pytest.fixture(autouse=True)
def no_incident(client: TestClient) -> Iterator[None]:
    count = select(func.count()).select_from(incident)
    with connection() as conn:
        before = conn.execute(count).scalar_one()
    yield
    with connection() as conn:
        assert conn.execute(count).scalar_one() == before


@pytest.fixture
def endpoint(client: TestClient) -> Iterator[str]:
    """An endpoint nobody listens at."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    body = {"name": "Gone", "base_url": "https://8.8.8.8/v1", "model": "m"}
    made = client.post("/agent/providers", json=body).json()
    with transaction() as conn:
        conn.execute(
            update(llm_provider)
            .where(llm_provider.c.id == made["id"])
            .values(base_url=f"http://127.0.0.1:{port}/v1", inside=True)
        )
    address = f"/agent/providers/{made['id']}"
    yield address
    client.delete(address)


# ------------------------------------------------------------ null, where there has to be a value
CHANGES = ["/projects/InWords/settings", "/projects/InWords/tasks/box", "/me/preferences"]


@pytest.mark.parametrize("field", ["name", "base_url", "model", "vision"])
def test_an_endpoint_keeps_what_it_must_have(client, endpoint, field):
    answer = client.patch(endpoint, json={field: None})
    assert answer.status_code == 422 and field in answer.json()["detail"], answer.text


def test_the_key_of_an_endpoint_is_taken_away_with_null(client, endpoint):
    assert client.patch(endpoint, json={"api_key": "sk-1"}).json()["has_key"]
    assert not client.patch(endpoint, json={"api_key": None}).json()["has_key"]


def test_null_for_any_field_of_any_change_is_no_unexpected_error(client):
    """Every field of these three bodies, whether it may be null or not."""
    schemas = client.app.openapi()
    tried = 0
    for path in CHANGES:
        template = path.replace("InWords", "{name}").replace("tasks/box", "tasks/{key}")
        body = schemas["paths"][f"/api/v1{template}"]["patch"]["requestBody"]["content"]["application/json"]
        name = body["schema"].get("$ref", "Preferences").rpartition("/")[2]
        for field in schemas["components"]["schemas"][name]["properties"]:
            answer = client.patch(path, json={field: None})
            tried += 1
            assert answer.status_code < 500, (path, field, answer.text)
            if answer.status_code == 422:
                assert field in answer.json()["detail"], answer.text
    assert tried > 10


# ------------------------------------------------------------ an endpoint that does not answer
def test_the_test_of_an_endpoint_that_is_not_there_says_so(client, endpoint):
    answer = client.post(f"{endpoint}/test")
    assert answer.status_code == 200, answer.text
    told = answer.json()
    assert (told["ok"], told["reply"], told["tokens"]) == (False, "", 0)
    assert "Could not reach the language model" in told["reason"]


def test_the_models_of_an_endpoint_that_is_not_there_are_a_502(client, endpoint):
    answer = client.get(f"{endpoint}/models")
    told = answer.json()
    assert (answer.status_code, told["error"]) == (502, EndpointFailed.code) and "incident" not in told
    assert "Could not reach the language model" in told["detail"]


# ------------------------------------------------------------ a key that no header carries
@pytest.mark.parametrize("key", ["clé-1", "sk-\n1", "sk-…"])
def test_a_key_that_cannot_be_sent_is_not_kept(client, endpoint, key):
    body = {"name": "Odd", "base_url": "https://8.8.8.8/v1", "model": "m", "api_key": key}
    for answer in (client.post("/agent/providers", json=body), client.patch(endpoint, json={"api_key": key})):
        assert answer.status_code == 400 and "API key" in answer.json()["detail"], answer.text
        assert key not in answer.text


def test_a_key_of_that_kind_kept_earlier_is_said_to_be_entered_again(client, endpoint):
    with transaction() as conn:
        mine = llm_provider.c.id == int(endpoint.rpartition("/")[2])
        conn.execute(update(llm_provider).where(mine).values(api_key=seal("clé")))
    told = client.post(f"{endpoint}/test").json()
    assert not told["ok"] and "enter the key again" in told["reason"]


# ------------------------------------------------------------ on an image
def test_a_click_without_a_point_is_refused(client):
    answer = client.post(f"{IMAGE}/segment", json={})
    assert answer.status_code == 400 and "at least one point" in answer.json()["detail"], answer.text


@pytest.mark.parametrize("crop", ["a", " ", "1,2", "1,2,nan,4", "1,2,inf,4", "0,0,0,0", "1,,2,3"])
def test_a_crop_that_is_none_is_refused(client, crop):
    answer = client.get(f"{IMAGE}/render", params={"crop": crop})
    assert answer.status_code == 400 and "crop" in answer.json()["detail"].lower(), answer.text


# ------------------------------------------------------------ what the framework refuses
def test_a_body_that_cannot_be_read_is_refused_as_everything_is(client):
    told = client.post("/orgs", content=b"\xff\xfe", headers={"Content-Type": "application/json"})
    form = client.post(
        "/uploads/x/batch", content=b"--x\r\nnonsense", headers={"Content-Type": "multipart/form-data"}
    )
    for answer in (told, form):
        assert answer.status_code in (400, 422), answer.text
        assert answer.json()["error"] and answer.json()["detail"] and answer.json()["request_id"]


def test_an_address_of_nothing_and_another_method_have_the_same_shape(client):
    nothing, method = client.get("/nothing-here"), client.put("/projects")
    assert (nothing.status_code, nothing.json()["error"]) == (404, "not_found")
    assert (method.status_code, method.json()["error"]) == (405, "method_not_allowed")
    assert method.headers["allow"] and nothing.json()["request_id"] and method.json()["request_id"]


# ------------------------------------------------------------ names from files, and names already there
def test_an_import_with_a_name_too_long_keeps_the_rest_and_says_so(client):
    saved = client.get(f"{IMAGE}/annotations").json()["annotations"]
    assert [one["label"] for one in saved] == ["car"]
    [told] = client.imported["rejected"]
    assert (
        told["filename"] == "coco.json" and "255 characters" in told["reason"] and "e" * 40 in told["reason"]
    )


def test_a_label_too_long_stored_earlier_is_read_saved_and_exported(client):
    """SQLite kept such a label: it stays usable, while a new one is refused as on PostgreSQL."""
    body = client.get(f"{IMAGE}/annotations").json()["annotations"]
    with connection() as conn:
        if conn.dialect.name != "sqlite":
            pytest.skip("PostgreSQL never kept one")
    with transaction() as conn:
        mine = annotation.c.id == body[0]["id"]
        conn.execute(update(annotation).where(mine).values(label=LONG))
    body = client.get(f"{IMAGE}/annotations").json()["annotations"]
    assert [one["label"] for one in body] == [LONG]
    again = [{"label": LONG, "bbox": body[0]["bbox"]}, {"label": "car", "bbox": [3, 3, 5, 5]}]
    assert client.put(f"{IMAGE}/annotations", json={"annotations": again}).status_code == 200
    new = client.put(
        f"{IMAGE}/annotations", json={"annotations": [*again, {"label": "f" * 300, "bbox": [1, 1, 4, 4]}]}
    )
    assert new.status_code == 422 and "255 characters" in new.json()["detail"], new.text
    exported = client.post("/projects/InWords/exports", json={"format": "COCO"})
    assert exported.status_code == 200 and exported.content[:2] == b"PK", exported.text[:300]
    client.put(f"{IMAGE}/annotations", json={"annotations": again[1:]})


# ------------------------------------------------------------ the SDK
def test_the_tasks_of_a_new_project_may_be_dicts(client, monkeypatch):
    sdk = Client("http://testserver", retries=0)
    monkeypatch.setattr(sdk, "_http", client)
    monkeypatch.setattr(client, "base_url", "http://testserver")
    given = [
        {"key": "objects", "type": "box", "classes": ["car"]},
        TaskCreate(key="scene", type="classification", classes=["day"]),
    ]
    project = sdk.create_project("InDicts", setup_type="Multi-task", tasks=given)
    assert [task.key for task in project.tasks.list()] == ["objects", "scene"]
    with pytest.raises((ValidationFailed, ValueError), match="type"):
        sdk.create_project("InDicts2", setup_type="Multi-task", tasks=[{"key": "objects"}])


# ------------------------------------------------------------ what the contract says of it
def test_the_contract_names_bytes_and_every_refusal(client):
    paths = client.app.openapi()["paths"]
    project = "/api/v1/projects/{name}"
    for path, kind in (("depth/preview", "image/png"), ("pointcloud", "application/octet-stream")):
        answers = paths[f"{project}/images/{{filename}}/{path}"]["get"]["responses"]
        assert list(answers["200"]["content"]) == [kind]
    assert "412" in paths[f"{project}/images/{{filename}}/annotations"]["put"]["responses"]
    assert "412" in paths[f"{project}/schema"]["put"]["responses"]
    assert "429" in paths["/api/v1/client-errors"]["post"]["responses"]
    assert "502" in paths["/api/v1/agent/providers/{provider_id}/models"]["get"]["responses"]
