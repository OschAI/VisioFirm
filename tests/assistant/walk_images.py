"""The walk through the tools of an image project: its pictures, annotations, suggestions, runs and versions."""

from __future__ import annotations

from tests.assistant.people import Person, new_project
from tests.assistant.shapes import Recorder

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}
SURE = {**BOX, "confidence": 0.8}


def images(do: Recorder, people: dict[str, Person], org: str) -> None:
    owner, editor = people["owner"], people["editor"]
    name = new_project(owner, org, "WalkImages", images=4)
    first = {"project": name, "image": "i0.png"}
    do(owner, "list_projects")
    do(owner, "list_images", project=name, random=2, seed=1)
    do(editor, "write_predictions", **first, predictions=[SURE, {**SURE, "label": "bus"}])
    do(editor, "save_annotations", project=name, annotations={"i1.png": [BOX]})
    do(owner, "view_image", **first, crop=[0, 0, 30, 30])
    held = do(owner, "get_annotations", **first)
    do(owner, "get_annotations", "of a version", project=name, image="i1.png", ref=_commit(do, editor, name))
    do(owner, "update_annotation", project=name, annotation_id=held["predictions"][0]["id"], label="bus")
    do(owner, "delete_annotation", project=name, annotation_id=held["predictions"][1]["id"])
    do(owner, "detect", **first, prompt="red car", save_as_predictions=True)
    do(owner, "segment", **first, points=[[25, 20]], mask=True, box3d=True, save_as_prediction="car")
    _wait(do, owner, do(owner, "run_preannotation", project=name)["job_id"])
    do(owner, "list_jobs")
    do(owner, "relabel_annotations", project=name, images=["i0.png"], to="car")
    do(owner, "accept_predictions", project=name, images=["i0.png"], min_confidence=0.85)
    do(owner, "discard_predictions", project=name, images=["i0.png"])
    do(owner, "delete_annotations", project=name, images=["i0.png"])
    do(owner, "class_balance", project=name)
    do(owner, "get_project", project=name)
    do(owner, "build_similarity_index", project=name)
    until_done(owner)
    do(owner, "find_similar", project=name, text="a car", k=2)
    do(owner, "export_dataset", project=name, format="COCO")
    do(owner, "delete_images", project=name, images=["i3.png"])
    at_work = owner.in_session(owner.client.post("/agent/sessions", json={"project": name}).json()["id"])
    at_work.call("write_predictions", **first, predictions=[SURE])
    do(at_work, "undo_my_session", project=name)


def _commit(do: Recorder, editor: Person, name: str) -> str:
    made = do(editor, "commit", project=name, message="One")
    do(editor, "create_tag", project=name, name="v1")
    do(editor, "list_commits", project=name)
    editor.call("save_annotations", project=name, annotations={"i2.png": [BOX]}, confirm=True)
    do(editor, "diff_versions", project=name)
    do(editor, "delete_tag", project=name, name="v1")
    return made["sha"]


def until_done(who: Person) -> None:
    for job in who.call("list_jobs")["jobs"]:
        assert who.call("wait_job", job_id=job["id"], timeout=60)["state"] == "completed"


def _wait(do: Recorder, who: Person, job: str) -> None:
    assert do(who, "wait_job", job_id=job, timeout=60)["state"] == "completed"
    do(who, "cancel_job", job_id=job)


def people_at_work(do: Recorder, people: dict[str, Person], org: str) -> None:
    """Flags, comments, sets, the queue and the review of one's work."""
    owner, editor = people["owner"], people["editor"]
    name = new_project(owner, org, "WalkQueue", images=3)
    first = {"project": name, "image": "i0.png"}
    flag = do(editor, "flag_for_review", **first, reason="Is it a car?")
    do(editor, "list_flags", project=name)
    do(editor, "resolve_flag", project=name, flag_id=flag["flag_id"], resolution="It is")
    do(editor, "add_comment", **first, body=f"@{owner.name} look", issue="wrong_class", x=3, y=4)
    do(editor, "list_comments", project=name)
    mine = do(editor, "save_annotation_set", **first, annotations=[BOX], submit=True)
    owner.call("save_annotation_set", **first, annotations=[BOX], submit=True, confirm=True)
    do(owner, "list_annotation_sets", **first)
    do(owner, "compare_annotations", **first)
    do(editor, "delete_annotation_set", project=name, set_id=mine["id"])
    do(editor, "next_task", "counted only", project=name, peek=True)
    do(owner, "assign_images", project=name, images=["i0.png", "i1.png"], to=[people["editor"].name])
    do(editor, "next_task", project=name)
    do(editor, "claim_image", **first)
    do(editor, "claim_image", "given back", **first, release=True)
    do(editor, "skip_image", project=name, image="i1.png", reason="Too dark")
    owner.call("update_project_settings", project=name, workflow={"review": "all"})
    editor.call("save_annotations", project=name, annotations={"i2.png": [BOX]}, confirm=True)
    do(owner, "review_image", project=name, image="i2.png", decision="accept")
    do(editor, "log_time", **first, seconds=4)


def models(do: Recorder, people: dict[str, Person], org: str) -> None:
    """Runs, their evaluation and what is asked of the data grid."""
    owner = people["owner"]
    name = new_project(owner, org, "WalkRuns")
    owner.call("save_annotations", project=name, annotations={"i0.png": [BOX]}, confirm=True)
    for image in ("i0.png", "i1.png"):
        owner.call("write_predictions", project=name, image=image, predictions=[SURE], origin="model:mine")
    run = do(owner, "list_runs", project=name)["runs"][0]["id"]
    do(owner, "get_run", project=name, run_id=run)
    made = do(owner, "evaluate_run", project=name, run_id=run)["evaluation"]
    do(owner, "list_evaluations", project=name)
    do(owner, "get_evaluation", project=name, evaluation_id=made["id"])
    do(owner, "uncertain_images", project=name)
    do(owner, "query_images", project=name, order="-objects")
    do(owner, "query_items", project=name)
    do(owner, "project_analytics", project=name)
    do(owner, "project_analytics", "as a table", project=name, format="csv")
    do(owner, "bulk_images", project=name, action="discard_predictions", images=["i0.png"])
    until_done(owner)
