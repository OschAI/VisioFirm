"""Several people annotating one image, each on their own, beside its final annotation."""

from __future__ import annotations

import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

pytestmark = pytest.mark.slow

BOX = {"x": 4, "y": 4, "width": 20, "height": 20}


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api(cache_dir):
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("setlead", "setann", "setmate", "setview"):
        create_user(name.title(), "Sets", name, f"{name}@sets.local", "pw", "acme")
        keys[name] = {"Authorization": f"Bearer {generate_api_key(get_user_by_username(name).id)}"}

    with TestClient(visiofirm.create_app()) as client:
        client.base_url = client.base_url.join("/api/v1/")
        lead = keys["setlead"]
        org = client.post("orgs", json={"name": "Set Lab"}, headers=lead).json()["slug"]
        created = client.post(
            "projects",
            json={"name": "Redundant", "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": org},
            headers=lead,
        )
        assert created.status_code == 201, created.text
        client.post(
            "projects/Redundant/images",
            files=[("files", (f"img{i}.png", _png(i), "image/png")) for i in range(3)],
            headers=lead,
        )
        for name, role in (("setann", "editor"), ("setmate", "editor"), ("setview", "viewer")):
            client.put(f"orgs/{org}/members", json={"username": name, "role": role}, headers=lead)
        yield client, keys


def _sets(client: TestClient, headers: dict[str, str], filename: str = "img0.png") -> dict:
    response = client.get(f"projects/Redundant/images/{filename}/sets", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_each_person_keeps_one_set_per_image(api) -> None:
    client, keys = api
    made = client.post("projects/Redundant/images/img0.png/sets", json={}, headers=keys["setann"])
    assert made.status_code == 201, made.text
    assert (made.json()["status"], made.json()["objects"], made.json()["mine"]) == ("draft", 0, True)
    again = client.post("projects/Redundant/images/img0.png/sets", json={}, headers=keys["setann"])
    assert again.status_code == 409
    viewer = client.post("projects/Redundant/images/img0.png/sets", json={}, headers=keys["setview"])
    assert viewer.status_code == 403


def test_a_set_never_touches_the_final_annotation(api) -> None:
    client, keys = api
    ann = keys["setann"]
    set_id = _sets(client, ann)["sets"][0]["id"]
    saved = client.put(
        f"projects/Redundant/sets/{set_id}/annotations",
        json={"annotations": [{"label": "car", **BOX}, {"label": "car", **BOX}]},
        headers=ann,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["objects"] == 1  # the duplicate is dropped, as on a final save
    final = client.get("projects/Redundant/images/img0.png/annotations", headers=ann).json()
    assert final["annotations"] == []
    page = client.get(f"projects/Redundant/sets/{set_id}/annotations", headers=ann).json()
    assert [(a["label"], a["origin"]) for a in page["annotations"]] == [("car", "human")]


def test_blind_mode_hides_the_others_until_you_submit(api) -> None:
    client, keys = api
    ann, mate, lead = keys["setann"], keys["setmate"], keys["setlead"]
    theirs = _sets(client, ann)["sets"][0]["id"]
    client.post("projects/Redundant/images/img0.png/sets", json={}, headers=mate)

    listed = _sets(client, mate)
    assert listed["blind"] is True and listed["can_review"] is True
    assert {s["owner"]: s["hidden"] for s in listed["sets"]} == {"Setann Sets": True, "Setmate Sets": False}
    assert client.get(f"projects/Redundant/sets/{theirs}/annotations", headers=mate).status_code == 404

    # The organisation's owner leads the work: they see every set at once.
    assert not any(s["hidden"] for s in _sets(client, lead)["sets"])
    mine = next(s["id"] for s in listed["sets"] if s["mine"])
    submitted = client.put(
        f"projects/Redundant/sets/{mine}/annotations",
        json={"annotations": [{"label": "dog", **BOX}], "submit": True},
        headers=mate,
    )
    assert submitted.json()["status"] == "submitted" and submitted.json()["submitted_at"]
    assert not any(s["hidden"] for s in _sets(client, mate)["sets"])
    assert client.get(f"projects/Redundant/sets/{theirs}/annotations", headers=mate).status_code == 200


def test_only_its_annotator_edits_a_set(api) -> None:
    client, keys = api
    theirs = next(s["id"] for s in _sets(client, keys["setann"])["sets"] if s["mine"])
    response = client.put(
        f"projects/Redundant/sets/{theirs}/annotations", json={"annotations": []}, headers=keys["setmate"]
    )
    assert response.status_code == 403


def test_compare_matches_the_submitted_sets(api) -> None:
    client, keys = api
    ann, lead = keys["setann"], keys["setlead"]
    mine = next(s["id"] for s in _sets(client, ann)["sets"] if s["mine"])
    shifted = {**BOX, "x": 6}
    client.put(
        f"projects/Redundant/sets/{mine}/annotations",
        json={"annotations": [{"label": "car", **shifted}], "submit": True},
        headers=ann,
    )
    # Blind mode: someone who has not annotated the image may not compare it.
    assert (
        client.get("projects/Redundant/images/img0.png/compare", headers=keys["setview"]).status_code == 403
    )
    result = client.get("projects/Redundant/images/img0.png/compare", headers=lead).json()
    assert [p["name"] for p in result["participants"]] == ["Setann Sets", "Setmate Sets"]
    [only] = result["objects"]
    assert (only["state"], len(only["members"])) == ("conflict", 2)
    assert result["agreement"] == 0.0 and result["pairwise"][0]["f1"] == 0.0
    page = client.get("projects/Redundant/images/page", headers=lead).json()["items"]
    assert next(i for i in page if i["filename"] == "img0.png")["agreement"] == 0.0


def test_a_set_can_start_from_the_predictions(api) -> None:
    client, keys = api
    lead = keys["setlead"]
    client.put(
        "projects/Redundant/images/img1.png/predictions",
        json={"predictions": [{"label": "dog", **BOX, "confidence": 0.7}], "origin": "model:yolo11n"},
        headers=lead,
    )
    made = client.post("projects/Redundant/images/img1.png/sets", json={"start": "predictions"}, headers=lead)
    assert made.json()["objects"] == 1
    page = client.get(f"projects/Redundant/sets/{made.json()['id']}/annotations", headers=lead).json()
    assert [(a["label"], a["confidence"], a["origin"]) for a in page["annotations"]] == [
        ("dog", None, "model:yolo11n")
    ]


def test_the_browser_lists_who_annotated(api) -> None:
    client, keys = api
    items = client.get("projects/Redundant/images/page", headers=keys["setview"]).json()["items"]
    first = next(i for i in items if i["filename"] == "img0.png")
    assert [(a["initials"], a["status"]) for a in first["annotators"]] == [
        ("S.S", "submitted"),
        ("S.S", "submitted"),
    ]
    assert next(i for i in items if i["filename"] == "img2.png")["annotators"] == []


def test_class_edits_reach_every_set(api) -> None:
    client, keys = api
    lead = keys["setlead"]
    renamed = client.post("projects/Redundant/classes/dog/rename", json={"new_name": "hound"}, headers=lead)
    assert renamed.status_code == 200, renamed.text
    mine = next(s["id"] for s in _sets(client, keys["setmate"])["sets"] if s["mine"])
    labels = [
        a["label"]
        for a in client.get(f"projects/Redundant/sets/{mine}/annotations", headers=lead).json()["annotations"]
    ]
    assert labels == ["hound"]


def test_blind_mode_can_be_turned_off(api) -> None:
    client, keys = api
    lead, ann = keys["setlead"], keys["setann"]
    assert client.get("projects/Redundant/settings", headers=lead).json()["annotators"] == {"blind": True}
    changed = client.patch("projects/Redundant/settings", json={"annotators": {"blind": False}}, headers=lead)
    assert changed.status_code == 200, changed.text
    client.post("projects/Redundant/images/img2.png/sets", json={}, headers=lead)
    client.post("projects/Redundant/images/img2.png/sets", json={}, headers=ann)
    assert not any(s["hidden"] for s in _sets(client, ann, "img2.png")["sets"])


def test_a_set_is_deleted_by_its_annotator_or_a_reviewer(api) -> None:
    client, keys = api
    lead, ann, mate = keys["setlead"], keys["setann"], keys["setmate"]
    theirs = next(s["id"] for s in _sets(client, ann, "img2.png")["sets"] if s["mine"])
    assert client.delete(f"projects/Redundant/sets/{theirs}", headers=keys["setview"]).status_code == 403
    assert client.delete(f"projects/Redundant/sets/{theirs}", headers=lead).status_code == 204
    leads = next(s["id"] for s in _sets(client, lead, "img2.png")["sets"] if s["mine"])
    assert client.delete(f"projects/Redundant/sets/{leads}", headers=lead).status_code == 204
    assert _sets(client, mate, "img2.png")["sets"] == []
