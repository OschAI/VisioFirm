"""Attributes, keypoints/skeletons, polylines and points, through the API and the agent tools."""

from __future__ import annotations

import attribute_fixtures
from attribute_fixtures import POSE_ATTRS, _points

client = attribute_fixtures.client
project = attribute_fixtures.project


# --------------------------------------------------------------------- schemas
def test_class_schema_round_trip_and_partial_updates(client, project):
    path = f"/projects/{project}/classes/person/schema"
    found = client.get(path, params={"task": "pose"}).json()
    assert found["name"] == "person"
    assert [item["key"] for item in found["attributes"]] == [a["key"] for a in POSE_ATTRS]
    assert found["skeleton"]["name"] == "COCO person"
    assert len(found["skeleton"]["points"]) == 17 and len(found["skeleton"]["edges"]) == 19
    assert found["skeleton"]["flip"][0] == [1, 2]

    # A partial PUT keeps the field it did not name.
    cleared = client.put(path, params={"task": "pose"}, json={"skeleton": None}).json()
    assert cleared["skeleton"] is None and len(cleared["attributes"]) == 5
    restored = client.put(path, params={"task": "pose"}, json={"skeleton": "coco17"}).json()
    assert restored["skeleton"]["points"][0]["name"] == "nose"

    tasks = {t["key"]: t for t in client.get(f"/projects/{project}/tasks").json()}
    assert tasks["pose"]["class_schemas"]["person"]["skeleton"]["name"] == "COCO person"
    assert tasks["boxes"]["class_schemas"]["person"]["attributes"][0]["key"] == "occluded"

    # Refusals: track scope on an image project, bad definitions, unknown class/task.
    for body in (
        {"attributes": [{"key": "track_id", "type": "text", "scope": "track"}]},
        {"attributes": [{"key": "x", "type": "select"}]},
        {"attributes": [{"key": "1bad", "type": "text"}]},
        {"skeleton": "nope"},
        {"skeleton": {"name": "bad", "points": [{"name": "a"}], "edges": [[0, 2]]}},
    ):
        refused = client.put(path, params={"task": "pose"}, json=body)
        assert refused.status_code in (400, 422), (body, refused.text)
    assert client.get(f"/projects/{project}/classes/nope/schema", params={"task": "pose"}).status_code == 404
    assert client.get(path, params={"task": "nope"}).status_code == 404


# ---------------------------------------------------- saving, validation, approve
def test_keypoints_attributes_and_derived_box(client, project):
    path = f"/projects/{project}/images/attrpose0.png/annotations"
    response = client.put(
        path,
        params={"task": "pose"},
        json={
            "annotations": [
                {
                    "label": "person",
                    "keypoints": _points(),
                    "attributes": {
                        "occluded": False,
                        "activity": "Standing",
                        "carrying": ["newspaper"],
                        "note": "PHONE 311",
                    },
                }
            ]
        },
    )
    assert response.status_code == 200, response.text
    saved = client.get(path, params={"task": "pose"}).json()["annotations"]
    assert len(saved) == 1
    item = saved[0]
    assert item["type"] == "keypoints"
    assert len(item["keypoints"]) == 17 and item["keypoints"][0] == [10.0, 20.0, 0.0]
    assert item["bbox"] == [11.0, 21.0, 15.0, 15.0]  # unlabelled (v=0) joints are left out
    # The default applies when a value is not sent.
    assert item["attributes"] == {
        "occluded": False,
        "activity": "Standing",
        "carrying": ["newspaper"],
        "posture": "Standing",
        "note": "PHONE 311",
    }
    assert item["geometry"]["points"][0] == [10.0, 20.0, 0.0]


def test_invalid_values_and_geometry_are_refused(client, project):
    path = f"/projects/{project}/images/attrpose1.png/annotations"
    good = _points()
    for task, annotation in (
        (
            "pose",
            {
                "label": "person",
                "keypoints": good,
                "attributes": {"activity": "Standing", "carrying": ["car"]},
            },
        ),
        (
            "pose",
            {"label": "person", "keypoints": good, "attributes": {"activity": "Standing", "unknown": 1}},
        ),
        (
            "pose",
            {"label": "person", "keypoints": good, "attributes": {"activity": "Standing", "occluded": "yes"}},
        ),
        ("pose", {"label": "person", "keypoints": good[:-1], "attributes": {"activity": "Standing"}}),
        ("pose", {"label": "person", "keypoints": [[1, 2, 3]] * 17, "attributes": {"activity": "Standing"}}),
        ("lines", {"label": "route", "points": [{"x": 1, "y": 2}]}),
        ("dots", {"label": "dot"}),
    ):
        refused = client.put(path, params={"task": task}, json={"annotations": [annotation]})
        assert refused.status_code in (400, 422), (annotation, refused.status_code, refused.text)


def test_required_attributes_block_approve_but_not_drafts(client, project):
    path = f"/projects/{project}/images/attrpose0.png/annotations"
    # Replace the image's pose with one missing the required activity.
    missing = {"label": "person", "keypoints": _points(), "attributes": {"occluded": True}}
    refused = client.put(path, params={"task": "pose"}, json={"annotations": [missing]})
    assert refused.status_code == 400
    assert "Required attribute missing" in refused.json()["detail"]
    assert refused.json()["context"]["missing"][0]["attributes"] == ["activity"]

    draft = client.put(path, params={"task": "pose"}, json={"annotations": [missing], "draft": True})
    assert draft.status_code == 200, draft.text
    # A required checkbox must be checked.
    flag = client.put(
        f"/projects/{project}/classes/person/schema",
        params={"task": "pose"},
        json={"attributes": [{"key": "verified", "type": "bool", "required": True}]},
    )
    assert flag.status_code == 200, flag.text
    try:
        unchecked = {"label": "person", "keypoints": _points(), "attributes": {"verified": False}}
        refused_flag = client.put(path, params={"task": "pose"}, json={"annotations": [unchecked]})
        assert refused_flag.status_code == 400
        assert "verified" in refused_flag.json()["detail"]
        ok = client.put(
            path,
            params={"task": "pose"},
            json={"annotations": [{**unchecked, "attributes": {"verified": True}}]},
        )
        assert ok.status_code == 200, ok.text
    finally:
        client.put(
            f"/projects/{project}/classes/person/schema",
            params={"task": "pose"},
            json={"attributes": POSE_ATTRS},
        )
    # Restore the first image's annotation with its activity filled.
    restored = client.put(
        path,
        params={"task": "pose"},
        json={
            "annotations": [
                {
                    "label": "person",
                    "keypoints": _points(),
                    "attributes": {"activity": "Walking", "occluded": True},
                }
            ]
        },
    )
    assert restored.status_code == 200, restored.text


def test_polyline_point_and_patch(client, project):
    path = f"/projects/{project}/images/attrpose1.png/annotations"
    saved = client.put(
        path,
        json={
            "annotations": [
                {
                    "label": "route",
                    "task": "lines",
                    "points": [[5, 5], [20, 12], [30, 30]],
                    "attributes": {"lanes": 2},
                },
                {"label": "dot", "task": "dots", "points": [{"x": 40, "y": 18}]},
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    every = {a["type"]: a for a in client.get(path).json()["annotations"]}
    assert every["polyline"]["geometry"] == {"points": [[5.0, 5.0], [20.0, 12.0], [30.0, 30.0]]}
    assert every["polyline"]["bbox"] == [5.0, 5.0, 25.0, 25.0]
    assert every["polyline"]["attributes"] == {"lanes": 2.0}
    assert every["point"]["geometry"] == {"x": 40.0, "y": 18.0}

    patched = client.patch(
        f"/projects/{project}/annotations/{every['polyline']['id']}",
        json={"points": [{"x": 1, "y": 2}, {"x": 9, "y": 8}], "attributes": {"lanes": 3}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["geometry"]["points"] == [[1.0, 2.0], [9.0, 8.0]]
    assert patched.json()["attributes"] == {"lanes": 3.0}

    pose = client.put(path, params={"task": "pose"}, json={"annotations": []}).json()
    assert pose["saved"] == 0
    pose_path = f"/projects/{project}/images/attrpose1.png/annotations"
    saved_pose = client.put(
        pose_path,
        params={"task": "pose"},
        json={
            "annotations": [
                {"label": "person", "keypoints": _points(), "attributes": {"activity": "Standing"}}
            ]
        },
    ).json()
    assert saved_pose["saved"] == 1
    pose_item = client.get(pose_path, params={"task": "pose"}).json()["annotations"][0]
    moved = client.patch(
        f"/projects/{project}/annotations/{pose_item['id']}",
        json={"keypoints": _points(2.0), "attributes": {"activity": "Standing", "note": "edited"}},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["keypoints"][0] == [12.0, 22.0, 0.0]
    assert moved.json()["bbox"] == [13.0, 23.0, 15.0, 15.0]
    assert moved.json()["attributes"]["note"] == "edited"
    drawn = client.patch(
        f"/projects/{project}/annotations/{pose_item['id']}",
        json={"bbox": [30, 30, 10, 12]},
    )
    assert drawn.status_code == 200, drawn.text
    assert drawn.json()["bbox"] == [30.0, 30.0, 10.0, 12.0]


def test_attribute_filters_narrow_images(client, project):
    # attrpose0 has occluded True + activity Walking; attrpose1 has occluded absent + Standing.
    base = f"/projects/{project}/images"
    occluded = client.get(base, params={"attr.occluded": "true"}).json()
    assert [item["filename"] for item in occluded] == ["attrpose0.png"]
    standing = client.get(base, params={"attr.activity": "Standing"}).json()
    assert "attrpose1.png" in [item["filename"] for item in standing]
    assert client.get(base, params={"attr.carrying": "newspaper"}).json() == []
    lanes = client.get(base, params={"attr.lanes": "3"}).json()
    assert [item["filename"] for item in lanes] == ["attrpose1.png"]
    counts = client.get(f"{base}/counts", params={"attr.lanes": "3"}).json()
    assert counts["matching"] == 1
    assert client.get(base, params={"attr.nope": "x"}).status_code == 400
    assert client.get(base, params={"attr.occluded": "maybe"}).status_code == 400


# ------------------------------------------------------------------ MCP tools
def test_agent_tools_set_attributes_and_keypoint_predictions(client, project):
    tools = {t["name"] for t in client.get("/agent/tools").json()}
    assert {"set_attributes", "write_predictions", "update_annotation"} <= tools
    answer = client.post(
        "/agent/tools/set_attributes",
        json={
            "arguments": {
                "project": project,
                "task": "dots",
                "class_name": "dot",
                "attributes": [{"key": "surface", "type": "select", "options": ["paved", "gravel"]}],
            }
        },
    ).json()
    assert not answer["isError"], answer
    assert answer["structuredContent"]["attributes"][0]["key"] == "surface"

    path = f"/projects/{project}/images/attrpose0.png/annotations"
    wrote = client.post(
        "/agent/tools/write_predictions",
        json={
            "arguments": {
                "project": project,
                "task": "pose",
                "image": "attrpose0.png",
                "predictions": [
                    {
                        "label": "person",
                        "keypoints": _points(),
                        "attributes": {"activity": "Standing"},
                        "confidence": 0.9,
                        "task": "pose",
                    }
                ],
            }
        },
    ).json()
    assert not wrote["isError"], wrote
    got = client.get(path, params={"task": "pose"}).json()["predictions"]
    assert len(got) == 1 and got[0]["type"] == "keypoints"
    assert len(got[0]["keypoints"]) == 17 and got[0]["attributes"]["activity"] == "Standing"

    updated = client.post(
        "/agent/tools/update_annotation",
        json={
            "arguments": {
                "project": project,
                "annotation_id": got[0]["id"],
                "attributes": {"activity": "Standing", "note": "agent"},
            }
        },
    ).json()
    assert not updated["isError"], updated
    got = client.get(path, params={"task": "pose"}).json()["predictions"]
    assert got[0]["attributes"]["note"] == "agent"


# ------------------------------------------------------- exports and imports
def test_schema_changes_relabels_and_patch_required_are_checked(client, project):
    path = f"/projects/{project}/images/attrpose1.png/annotations"
    schema_path = f"/projects/{project}/classes/person/schema"
    pose = client.get(path, params={"task": "pose"}).json()["annotations"][0]
    pose_id = pose["id"]
    filled = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"attributes": {"activity": "Standing", "note": "kept"}},
    )
    assert filled.status_code == 200, filled.text
    assert filled.json()["attributes"]["note"] == "kept"

    # Removing an attribute strips it from stored objects, so a client that
    # reads the image again and saves what it read succeeds.
    try:
        cleared = client.put(schema_path, params={"task": "pose"}, json={"attributes": []})
        assert cleared.status_code == 200
        stored = client.get(path, params={"task": "pose"}).json()["annotations"][0]
        assert not stored.get("attributes")
        resave = client.put(
            path,
            params={"task": "pose"},
            json={
                "annotations": [
                    {
                        "label": "person",
                        "keypoints": stored["keypoints"],
                        "attributes": stored.get("attributes"),
                    }
                ]
            },
        )
        assert resave.status_code == 200, resave.text
        pose_id = client.get(path, params={"task": "pose"}).json()["annotations"][0]["id"]
    finally:
        restored = client.put(schema_path, params={"task": "pose"}, json={"attributes": POSE_ATTRS})
        assert restored.status_code == 200
    # Restore the required activity on the reviewed object.
    filled = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"attributes": {"activity": "Standing", "note": "kept"}},
    )
    assert filled.status_code == 200, filled.text

    # On a reviewed image, a patch may not drop a required attribute.
    dropped = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"attributes": {"note": "only a note"}},
    )
    assert dropped.status_code == 400
    assert "Required attribute missing" in dropped.json()["detail"]

    # A relabel reconciles stored values with the target class's schema.
    added = client.post(f"/projects/{project}/classes", params={"task": "pose"}, json={"classes": ["rider"]})
    assert added.status_code == 200, added.text
    rider = client.put(
        f"/projects/{project}/classes/rider/schema",
        params={"task": "pose"},
        json={
            "attributes": [
                {"key": "note", "type": "text"},
                {"key": "extra", "type": "select", "options": ["a", "b"], "default": "a"},
            ]
        },
    )
    assert rider.status_code == 200, rider.text
    relabelled = client.patch(f"/projects/{project}/annotations/{pose_id}", json={"label": "rider"})
    assert relabelled.status_code == 200, relabelled.text
    assert relabelled.json()["attributes"] == {"note": "kept", "extra": "a"}
    back = client.patch(
        f"/projects/{project}/annotations/{pose_id}",
        json={"label": "person", "attributes": {"activity": "Standing", "note": "kept"}},
    )
    assert back.status_code == 200, back.text

    # Accepting a prediction that misses a required attribute is refused.
    pred = client.put(
        f"/projects/{project}/images/attrpose1.png/predictions",
        params={"task": "pose"},
        json={
            "predictions": [
                {
                    "label": "person",
                    "task": "pose",
                    "keypoints": _points(),
                    "attributes": {"note": "no activity"},
                    "confidence": 0.9,
                }
            ]
        },
    )
    assert pred.status_code == 200, pred.text
    preds = client.get(path, params={"task": "pose"}).json()["predictions"]
    missing_pred = next(p for p in preds if p["attributes"].get("note") == "no activity")
    refused = client.post(
        f"/projects/{project}/predictions/accept",
        json={"annotation_ids": [missing_pred["id"]], "min_confidence": 0.0},
    )
    assert refused.status_code == 400
    assert "Required attribute missing" in refused.json()["detail"]
