"""What some routes promise and no other test asked: each of these was changed once without a test noticing."""

from __future__ import annotations

import io
import sys
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import visiofirm
from tests.webhooking import png
from visiofirm import plugins
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.api.v1 import tracking
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.errors import AuthorizationFailed
from visiofirm.schemas.tracks import TrackRequest

PASSWORD = "pw-long-enough"
FOLDER = "Route-answers"
MANY = 12


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    init_db()
    create_user("Route", "Answers", "routeanswers", "route@answers.test", PASSWORD, "acme")
    found = get_user_by_username("routeanswers")
    assert found is not None
    org = get_organisation_store().create_organisation("Route answers", owner_id=found.id)
    root = project_root(FOLDER)
    repo = ProjectRepository.create(
        root, name=FOLDER, setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id, created_by=found.id
    )
    repo.images_dir.mkdir()
    for number in range(MANY):
        (repo.images_dir / f"im{number}.png").write_bytes(png())
    repo.images.add([(str(repo.images_dir / f"im{number}.png"), 32, 32) for number in range(MANY)])
    with TestClient(visiofirm.create_app(), follow_redirects=False) as client:
        client.post("/auth/login", data={"identifier": "routeanswers", "password": PASSWORD})
        yield client


def test_a_projects_files_are_kept_by_the_browser_alone(client: TestClient) -> None:
    sent = client.get(f"/projects/{FOLDER}/images/im0.png")
    assert sent.status_code == 200
    assert "private" in sent.headers["cache-control"] and "public" not in sent.headers["cache-control"]
    again = client.get(f"/projects/{FOLDER}/images/im0.png", headers={"If-None-Match": sent.headers["etag"]})
    assert again.status_code == 304 and "private" in again.headers["cache-control"]


@pytest.mark.parametrize(
    ("task", "made"),
    [
        ("keypoints", SetupType.VIDEO_KEYPOINTS),
        ("polygon", SetupType.VIDEO_SEGMENTATION),
        ("box", SetupType.VIDEO_DETECTION),
    ],
)
def test_a_video_template_makes_a_project_of_its_kind(client: TestClient, task: str, made: SetupType) -> None:
    document = {"media": "video", "tasks": [{"key": "one", "name": "One", "type": task}]}
    template = client.post("/api/v1/templates", json={"name": f"Video {task}", "document": document})
    assert template.status_code == 201, template.text
    project = client.post("/api/v1/projects", json={"name": f"V-{task}", "template": template.json()["key"]})
    assert project.status_code == 201, project.text
    assert project.json()["setup_type"] == made


def test_a_random_sample_is_read_in_pages(client: TestClient) -> None:
    asked = {"random": MANY, "seed": 7}
    path = f"/api/v1/projects/{FOLDER}/images"
    whole = [image["filename"] for image in client.get(path, params=asked).json()]
    pages = [
        [image["filename"] for image in client.get(path, params={**asked, "limit": 5, "offset": at}).json()]
        for at in (0, 5, 10)
    ]
    assert sorted(whole) == sorted({name for page in pages for name in page})
    assert [name for page in pages for name in page] == whole
    assert [image["filename"] for image in client.get(path, params={**asked, "offset": 9}).json()] == whole[
        9:
    ]


def test_the_padding_of_a_box_to_follow_ends_at_the_picture(client: TestClient) -> None:
    owner = get_user_by_username("routeanswers")
    assert owner is not None
    org = get_organisation_store().personal_organisation(owner.id, owner.username)
    root = project_root("Route-padding")
    repo = ProjectRepository.create(
        root, name=root.name, setup_type=SetupType.VIDEO_DETECTION, org_id=org.org_id
    )
    repo.classes.add(["car"])
    video = VideoRecord(1, "v.mp4", "v.mp4", 1.0, 10.0, 10, 100, 80)
    seeds = [{"label": "car", "bbox": [2, 3, 10, 10]}, {"label": "car", "bbox": [85, 65, 10, 10]}]
    asked = TrackRequest.model_validate(
        {"start_frame": 0, "end_frame": 5, "annotations": seeds, "bbox_padding_px": 20}
    )
    first, last = (seed.box for seed in tracking._keyframes(repo, video, asked)[0])
    assert first is not None and last is not None
    assert first.xyxy == (0, 0, 32, 33)
    assert last.xyxy == (65, 45, 100, 80)


def test_a_logo_is_turned_as_its_camera_says(client: TestClient) -> None:
    sent = Image.new("RGB", (64, 64), "blue")
    sent.paste("red", (0, 0, 64, 32))  # the upper half, stored; 6 is a quarter turn clockwise to show it
    exif = Image.Exif()
    exif[0x0112] = 6
    data = io.BytesIO()
    sent.save(data, "JPEG", exif=exif, quality=95)
    org = client.put("/api/v1/orgs/route-answers/logo", files={"file": ("l.jpg", data.getvalue())})
    assert org.status_code == 200, org.text
    shown = Image.open(io.BytesIO(client.get(org.json()["logo_url"]).content)).convert("RGB")
    left, right = shown.getpixel((8, 32)), shown.getpixel((56, 32))
    assert right[0] > 200 > 50 > right[2], "the upper half is on the right"
    assert left[2] > 200 > 50 > left[0]


@pytest.mark.parametrize("what", ["annotations", "thumbnail", "history", "comments"])
def test_a_name_with_a_nul_is_of_no_image(client: TestClient, what: str) -> None:
    assert client.get(f"/api/v1/projects/{FOLDER}/images/im0.png%00/{what}").status_code in (400, 404)


def test_who_a_plugin_shuts_out_is_led_to_the_sign_in(client: TestClient, monkeypatch) -> None:
    def closed(*_: object) -> None:
        raise AuthorizationFailed("This account is closed")

    assert client.get("/").headers["location"] == "/dashboard"
    monkeypatch.setattr(plugins.registry, "account_checks", [closed])
    answer = client.get("/")
    assert (answer.status_code, answer.headers.get("location")) == (303, "/auth/login")


def test_an_app_whose_plugin_failed_half_way_is_not_kept(client: TestClient, monkeypatch) -> None:
    def broken(_: FastAPI) -> None:
        raise RuntimeError("No licence")

    monkeypatch.setattr(sys.modules["visiofirm.create_app"], "app_instance", None)
    monkeypatch.setattr(plugins.registry, "app_setup", [broken])
    for _ in range(2):
        with pytest.raises(RuntimeError, match="No licence"):
            visiofirm.create_app()
