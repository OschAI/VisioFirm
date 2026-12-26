"""End-to-end coverage of the API the browser front-end calls.

Every endpoint here corresponds to a call site in ``static/ts``: the UI talks
only to ``/api/v1`` now, so exercising this surface is what proves a refactor
preserved behaviour. The three server-rendered pages are checked too, since
they are the only HTML the server still produces.

Marked ``slow`` because it boots a real server and writes real files.
"""

from __future__ import annotations

import io

import functional_fixtures
import pytest
from cached_models import needs_model
from functional_fixtures import _finished, _png, _upload
from PIL import Image

server = functional_fixtures.server
api = functional_fixtures.api
pages = functional_fixtures.pages
project = functional_fixtures.project

pytestmark = pytest.mark.slow


# -------------------------------------------------------------------- server
def test_health_and_capabilities(api):
    assert api.get("/health").json()["status"] == "ok"
    assert "device" in api.get("/devices").json()
    assert any(s["name"] == "sam2" for s in api.get("/models").json()["segmenters"])


def test_account(api):
    assert api.get("/me").json()["username"] == "testuser"


def test_unauthenticated_is_rejected(api):
    import httpx

    assert httpx.get(f"{api.base_url}projects").status_code == 401


# ------------------------------------------------------------------ projects
def test_project_created_from_upload(api, project):
    detail = api.get(f"/projects/{project}").json()
    assert detail["image_count"] == 4
    assert detail["classes"] == ["car", "bus"]


def test_suggest_name_is_reachable(api):
    assert api.get("/projects/suggest-name").json()["name"]


def test_classes_round_trip(api, project):
    api.post(f"/projects/{project}/classes", json={"classes": ["truck"]})
    assert api.get(f"/projects/{project}/classes").json() == ["car", "bus", "truck"]


def test_style_round_trip(api, project, pages):
    api.put(f"/projects/{project}/style", json={"style": {"lineWidth": 3}})
    assert "lineWidth" in pages.get(f"/annotation/{project}").text


def test_import_adds_new_images(api, project):
    upload_id = _upload(api, [(f"extra{i}.png", _png(50 + i)) for i in range(2)])
    body = api.post(f"/projects/{project}/imports", json={"upload_id": upload_id}).json()
    assert body["new_images"] == 2


# --------------------------------------------------------------- annotations
def test_annotations_round_trip(api, project):
    assert (
        api.put(
            f"/projects/{project}/images/img0.png/annotations",
            json={"annotations": [{"label": "car", "bbox": [4, 4, 30, 20]}]},
        ).status_code
        == 200
    )
    body = api.get(f"/projects/{project}/images/img0.png/annotations").json()
    assert body["reviewed"] is True
    assert body["annotations"][0]["label"] == "car"
    assert body["annotations"][0]["bbox"] == [4.0, 4.0, 30.0, 20.0]


def test_annotator_attribution_reaches_the_browser(api, project):
    """Initials beside a thumbnail come from the reviewer recorded on save."""
    api.put(
        f"/projects/{project}/images/img0.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [4, 4, 30, 20]}]},
    )
    items = api.get(f"/projects/{project}/images/page", params={"search": "img0"}).json()["items"]
    assert items[0]["annotator"] == "T.U"


def test_statistics_follow_annotations(api, project):
    stats = api.get(f"/projects/{project}/statistics").json()
    assert stats["annotated_images"] >= 1
    assert "car" in stats["class_distribution"]


def test_images_can_be_filtered_by_annotation_state(api, project):
    annotated = api.get(f"/projects/{project}/images", params={"annotated": "true"}).json()
    assert [i["filename"] for i in annotated] == ["img0.png"]


def _walk(api, project: str, **params) -> list[str]:
    """Every filename, following the cursor two at a time."""
    names, cursor = [], None
    while True:
        page = api.get(
            f"/projects/{project}/images/page",
            params={**params, "limit": 2, **({"after": cursor} if cursor else {})},
        ).json()
        names += [item["filename"] for item in page["items"]]
        if not (cursor := page["next_cursor"]):
            return names


@pytest.mark.parametrize("order", ["id", "-id", "name", "-name"])
def test_image_pages_cover_the_project_once_in_order(api, project, order):
    everything = [i["filename"] for i in api.get(f"/projects/{project}/images", params={"limit": 0}).json()]
    walked = _walk(api, project, order=order)
    assert sorted(walked) == sorted(everything) and len(set(walked)) == len(walked)
    if order.lstrip("-") == "name":
        assert walked == sorted(everything, reverse=order.startswith("-"))
    # A jump by offset lands where walking does.
    jumped = api.get(
        f"/projects/{project}/images/page", params={"order": order, "offset": 2, "limit": 2}
    ).json()
    assert [i["filename"] for i in jumped["items"]] == walked[2:4]


def test_image_counts_and_status_filter_agree(api, project):
    counts = api.get(f"/projects/{project}/images/counts").json()
    assert (
        counts["total"]
        == counts["done"] + counts["pre_annotated"] + counts["unannotated"]
        == counts["matching"]
    )
    for status in ("done", "pre_annotated", "unannotated"):
        names = _walk(api, project, status=status)
        assert len(names) == counts[status]
        matching = api.get(f"/projects/{project}/images/counts", params={"status": status}).json()["matching"]
        assert matching == counts[status]
    assert "img0.png" in _walk(api, project, status="done")
    assert _walk(api, project, search="img0") == ["img0.png"]


def test_image_position_matches_the_walk(api, project):
    for order in ("id", "-name"):
        walked = _walk(api, project, order=order)
        for index, name in enumerate(walked):
            position = api.get(
                f"/projects/{project}/images/position", params={"filename": name, "order": order}
            )
            assert position.json()["index"] == index
    missing = api.get(f"/projects/{project}/images/position", params={"filename": "nope.png"}).json()
    assert missing["index"] is None


def test_thumbnails_are_small_cached_webp(api, project):
    url = api.get(f"/projects/{project}/images/page").json()["items"][0]["thumbnail"]
    assert "?v=" in url, "the URL must change when the image does"
    response = api.get(url.removeprefix("/api/v1"))
    assert response.status_code == 200 and response.headers["content-type"] == "image/webp"
    assert "immutable" in response.headers["cache-control"]
    assert max(Image.open(io.BytesIO(response.content)).size) <= 256
    again = api.get(url.removeprefix("/api/v1"), headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304
    assert api.get(f"/projects/{project}/images/nope.png/thumbnail").status_code == 404


def test_the_browser_never_lists_a_whole_project(api, project, pages):
    """The UI path is paged: the page carries no image list, pages are capped."""
    html = pages.get(f"/annotation/{project}").text
    assert "img1.png" not in html
    assert len(api.get(f"/projects/{project}/images/page", params={"limit": 1}).json()["items"]) == 1
    assert api.get(f"/projects/{project}/images/page", params={"limit": 501}).status_code == 422
    spec = api.get("/openapi.json").json()["paths"]["/api/v1/projects/{name}/images/page"]["get"]
    limit = next(p for p in spec["parameters"] if p["name"] == "limit")["schema"]
    assert limit["default"] == 100 and limit["maximum"] == 500


@pytest.mark.parametrize(
    "setup,classes,payload,expected",
    [
        (
            "Segmentation",
            ["road", "sky"],
            {"label": "road", "segmentation": [[0, 0, 40, 0, 40, 40]]},
            "polygon",
        ),
        (
            "Oriented Bounding Box",
            ["ship"],
            {"label": "ship", "bbox": [2, 2, 20, 10], "rotation": 30},
            "obbox",
        ),
        ("Classification", ["cat", "dog"], {"label": "cat"}, "classification"),
    ],
)
def test_every_geometry_round_trips(api, pages, setup, classes, payload, expected):
    name = setup.replace(" ", "")
    upload_id = _upload(api, [("img0.png", _png(21))])
    assert (
        api.post(
            "/projects", json={"name": name, "setup_type": setup, "classes": classes, "upload_id": upload_id}
        ).status_code
        == 201
    )
    assert pages.get(f"/annotation/{name}").status_code == 200
    api.put(f"/projects/{name}/images/img0.png/annotations", json={"annotations": [payload]})
    stored = api.get(f"/projects/{name}/images/img0.png/annotations").json()["annotations"][0]
    assert stored["type"] == expected
    if expected == "obbox":
        assert stored["rotation"] == 30


# ----------------------------------------------------------------- transfers
@pytest.mark.parametrize("fmt", ["YOLO", "COCO", "PASCAL_VOC", "CSV", "MASK"])
def test_export_formats(api, project, fmt):
    response = api.post(
        f"/projects/{project}/exports",
        json={"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}},
    )
    assert response.status_code == 200 and len(response.content) > 0


@pytest.mark.parametrize("fmt", ["KITTI_3D", "NUSCENES"])
def test_a_box_project_refuses_3d_export_formats(api, project, fmt):
    """A 2D box has no depth: these used to come back as an archive with no boxes in it."""
    response = api.post(f"/projects/{project}/exports", json={"format": fmt})
    assert response.status_code == 400
    assert response.json()["detail"] == f"Bounding Box projects cannot export as {fmt}"
    assert fmt not in response.json()["context"]["supported"]


def test_archive_and_delete_images(api, project):
    assert api.post(f"/projects/{project}/images/archive", json={"images": ["img1.png"]}).status_code == 200
    body = api.request("DELETE", f"/projects/{project}/images", json={"images": ["img3.png"]}).json()
    assert body["deleted"] == 1


# ------------------------------------------------------------------- the UI
@pytest.mark.parametrize("path", ["/auth/login", "/auth/register", "/auth/reset_password"])
def test_public_pages_render(pages, path):
    response = pages.get(path)
    assert response.status_code == 200 and "<html" in response.text.lower()


def test_private_pages_render(pages, project):
    assert pages.get("/dashboard/").status_code == 200
    page = pages.get(f"/annotation/{project}")
    assert page.status_code == 200 and project in page.text


# ------------------------------------------------------------------- jobs
@needs_model("PekingU/rtdetr_v2_r18vd")
def test_preannotation_runs_as_a_job(api, project):
    """RT-DETRv2 is the closed-set detector that needs no Ultralytics."""
    assert "rtdetr-v2-r18" in api.get("/models").json()["detectors"]["detect"]
    job = api.post(
        f"/projects/{project}/predictions",
        json={"mode": "custom-model", "model": "rtdetr-v2-r18", "device": "cpu", "box_threshold": 0.3},
    ).json()
    state = _finished(api, job)
    assert state["state"] == "completed", state
    # Counted per class, so a caller can report the run without reading
    # every image back.
    result = state["result"]
    assert sum(result["by_class"].values()) == result["predictions"], result


def test_accept_predictions(api, project):
    body = api.post(f"/projects/{project}/predictions/accept", json={"min_confidence": 0.3}).json()
    assert "accepted" in body


def test_project_can_be_deleted(api, project):
    assert api.delete(f"/projects/{project}").status_code == 204


def test_a_password_cannot_be_changed_without_the_current_one(pages):
    """The form once set any account's password from its name alone."""
    from visiofirm.accounts.passwords import verify_password
    from visiofirm.accounts.user import create_user, get_user_by_username

    create_user("Reset", "Target", "resettarget", "resettarget@test.local", "original-pw", "acme")

    def change(current: str):
        return pages.post(
            "/auth/reset_password",
            follow_redirects=False,
            data={
                "identifier": "resettarget",
                "current_password": current,
                "password": "taken-over",
                "password_confirm": "taken-over",
            },
        )

    refused = change("a guess")
    assert refused.status_code == 303 and "flash=error" in refused.headers["location"]
    assert verify_password("original-pw", get_user_by_username("resettarget").password_hash)

    accepted = change("original-pw")
    assert "flash=success" in accepted.headers["location"]
    assert verify_password("taken-over", get_user_by_username("resettarget").password_hash)
