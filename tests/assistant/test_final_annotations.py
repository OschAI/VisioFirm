"""Final annotations, predictions and annotation sets written by an agent."""

from __future__ import annotations

import pytest

from tests.assistant.people import Person, new_project

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_final_annotations_replace_after_a_dry_run(people, org) -> None:
    owner, editor, viewer, outsider = (people[k] for k in ("owner", "editor", "viewer", "outsider"))
    name = new_project(owner, org, "IfFinal")
    given = {
        "project": name,
        "annotations": {"i0.png": [BOX], "i1.png": [BOX, {"label": "car", "bbox": [30, 30, 9, 9]}]},
    }
    for person in (viewer, outsider):
        for confirm in (False, True):
            person.refused("save_annotations", **given, confirm=confirm)
    preview = editor.call("save_annotations", **given)
    assert preview["images"]["i1.png"]["annotations"] == {
        "would_replace": {},
        "would_drop_predictions": 0,
        "with": {"car": 2},
    }
    assert editor.call("get_annotations", project=name, image="i1.png")["annotations"] == []
    assert editor.call("save_annotations", **given, confirm=True) == {
        "images": 2,
        "annotations": 3,
        "predictions": 0,
    }
    assert editor.call("get_annotations", project=name, image="i1.png")["reviewed"] is True
    # All or nothing, and unknown images are named.
    bad = {"i0.png": [], "missing.png": [BOX]}
    assert "missing.png" in editor.refused("save_annotations", project=name, annotations=bad, confirm=True)
    assert len(editor.call("get_annotations", project=name, image="i0.png")["annotations"]) == 1
    proposed = {"project": name, "predictions": {"i0.png": [{**BOX, "confidence": 0.5}]}}
    assert editor.call("save_annotations", **proposed)["would_mark_reviewed"] is False
    assert editor.call("save_annotations", **proposed, confirm=True)["predictions"] == 1


def test_final_annotations_an_agent_wrote_are_undone_with_its_session(people, org) -> None:
    editor = people["editor"]
    name = new_project(people["owner"], org, "IfUndo")
    editor.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    session = editor.client.post("/agent/sessions", json={"channel": "mcp", "project": name}).json()["id"]
    editor.client.headers["X-VisioFirm-Agent-Session"] = session
    try:
        bus = {**BOX, "label": "bus"}
        editor.call(
            "save_annotations", project=name, annotations={"i0.png": [bus], "i1.png": [bus]}, confirm=True
        )
        assert len(editor.call("undo_my_session", project=name, confirm=True)["restored"]) == 2
    finally:
        del editor.client.headers["X-VisioFirm-Agent-Session"]
    left = {
        i: editor.call("get_annotations", project=name, image=i)["annotations"] for i in ("i0.png", "i1.png")
    }
    assert [a["label"] for a in left["i0.png"]] == ["car"] and left["i1.png"] == []


def test_a_label_map_is_saved_as_final(people, org) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "IfMap", "Semantic Segmentation", images=1)
    mask = {"size": [60, 60], "counts": [0, 600, 3000]}
    given = {"i0.png": [{"label": "car", "mask": mask}]}
    owner.call("save_annotations", project=name, annotations=given, confirm=True)
    assert owner.call("get_annotations", project=name, image="i0.png")["annotations"][0]["pixels"] == 600


def test_annotation_sets_and_runs_are_compared(people, org) -> None:
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = new_project(owner, org, "IfSets", images=1)
    where = {"project": name, "image": "i0.png"}
    viewer.refused("save_annotation_set", **where, annotations=[BOX], confirm=True)
    assert editor.call("save_annotation_set", **where, annotations=[BOX])["would_start"] is True
    assert editor.call("list_annotation_sets", **where)["sets"] == []
    started = editor.call("save_annotation_set", **where, start="blank", confirm=True)
    assert started["status"] == "draft" and started["objects"] == 0
    editor.refused("save_annotation_set", **where, start="blank", confirm=True)
    editor.refused("save_annotation_set", **where, submit=True, confirm=True)
    done = editor.call("save_annotation_set", **where, annotations=[BOX], submit=True, confirm=True)
    assert (done["id"], done["status"], done["objects"]) == (started["id"], "submitted", 1)

    for label in ("car", "bus"):
        owner.call("write_predictions", **where, predictions=[{**BOX, "label": label, "confidence": 0.8}])
    runs = owner.call("list_runs", project=name)["runs"]
    latest = {run["id"]: owner.call("compare_annotations", **where, run_id=run["id"]) for run in runs}
    assert sorted(c["agreement_incl_ai"] for c in latest.values()) == [0.0, 1.0]
    # One run's proposals are accepted, the other's discarded.
    by_score = sorted(latest, key=lambda run: latest[run]["agreement_incl_ai"])
    wrong, right = by_score
    assert owner.call("discard_predictions", project=name, run_id=wrong)["would_delete"] == 1
    owner.call("discard_predictions", project=name, run_id=wrong, confirm=True)
    assert owner.call("accept_predictions", project=name, images=[], confirm=True)["accepted"] == 0
    assert owner.call("accept_predictions", project=name, run_id=right, confirm=True)["accepted"] == 1
    assert [a["label"] for a in owner.call("get_annotations", **where)["annotations"]] == ["car"]

    viewer.refused("delete_annotation_set", project=name, set_id=done["id"], confirm=True)
    assert (
        owner.call("delete_annotation_set", project=name, set_id=done["id"])["would_delete"]["objects"] == 1
    )
    editor.call("delete_annotation_set", project=name, set_id=done["id"], confirm=True)
    assert editor.call("list_annotation_sets", **where)["sets"] == []


def _etag(person: Person, project: str, image: str = "i0.png") -> str:
    return person.call("get_annotations", project=project, image=image)["etag"]


def test_final_annotations_take_a_draft_an_etag_and_an_origin(people, org) -> None:
    owner, editor = people["owner"], people["editor"]
    name = new_project(owner, org, "IfOptions")
    proposed = {"project": name, "predictions": {"i0.png": [{**BOX, "confidence": 0.5}]}}
    assert editor.call("save_annotations", **proposed, origin="model:mine", confirm=True)["predictions"] == 1
    seen = editor.call("get_annotations", project=name, image="i0.png")
    assert seen["predictions"][0]["origin"] == "model:mine"

    draft = {"project": name, "annotations": {"i0.png": [BOX]}, "draft": True}
    assert editor.call("save_annotations", **draft)["would_mark_reviewed"] is False
    editor.call("save_annotations", **draft, confirm=True)
    after = editor.call("get_annotations", project=name, image="i0.png")
    assert after["reviewed"] is False and len(after["annotations"]) == 1

    # One image changed since it was read: neither is written, and the dry run says so already.
    stale = {"i0.png": _etag(editor, name, "i0.png"), "i1.png": _etag(editor, name, "i1.png")}
    editor.call("save_annotations", project=name, annotations={"i1.png": [BOX]}, confirm=True)
    both = {"project": name, "annotations": {"i0.png": [], "i1.png": []}, "if_match": stale}
    for confirm in (False, True):
        assert "changed since" in editor.refused("save_annotations", **both, confirm=confirm)
    assert len(editor.call("get_annotations", project=name, image="i0.png")["annotations"]) == 1
    unknown = {"project": name, "annotations": {"i0.png": []}, "if_match": {"i1.png": "x"}}
    assert "if_match" in editor.refused("save_annotations", **unknown, confirm=True)
    # A branch is refused where the API refuses it, by the same check.
    elsewhere = {"project": name, "annotations": {"i0.png": []}, "ref": "experiment"}
    for confirm in (False, True):
        editor.refused("save_annotations", **elsewhere, confirm=confirm)
    body = {"annotations": {"i0.png": []}, "ref": "experiment"}
    assert editor.client.post(f"/projects/{name}/annotations/batch", json=body).status_code in (402, 403, 404)


def test_predictions_join_a_run_and_one_annotation_goes_by_its_etag(people, org) -> None:
    owner, editor = people["owner"], people["editor"]
    name = new_project(owner, org, "IfRuns")
    where = {"project": name, "image": "i0.png"}
    editor.call("write_predictions", **where, predictions=[{**BOX, "confidence": 0.4}], origin="model:a")
    run = editor.call("list_runs", project=name)["runs"][0]
    editor.call(
        "write_predictions",
        project=name,
        image="i1.png",
        predictions=[BOX],
        run_id=run["id"],
        origin="model:a",
    )
    assert len(editor.call("list_runs", project=name)["runs"]) == 1
    seen = editor.call("get_annotations", **where)
    one = {"project": name, "annotation_id": seen["predictions"][0]["id"]}
    moved = editor.call("update_annotation", **one, confidence=0.9, if_match=seen["etag"])["updated"]
    assert moved["confidence"] == 0.9
    for confirm in (False, True):
        assert "changed since" in editor.refused(
            "delete_annotation", **one, if_match=seen["etag"], confirm=confirm
        )
    assert "extra" in editor.refused("update_annotation", **one, text_meta={"nonsense": 1}).lower()
    editor.call("delete_annotation", **one, if_match=_etag(editor, name), confirm=True)
