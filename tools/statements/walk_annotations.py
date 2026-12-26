"""Annotating: by hand, with predictions, in pairs, and in versions."""

from __future__ import annotations

from tools.statements.pictures import BUS, CAR, guess, moved
from tools.statements.session import Session, opened
from visiofirm.plugins import registry
from visiofirm.services.versions import branches, merging

YARD = "/projects/Yard"


def by_hand(at: Session) -> None:
    with at.step("Open an image"):
        page = at.ask("GET", f"{YARD}/images/a0.png/annotations")
    first, second = (item["id"] for item in page.json()["annotations"])
    with at.step("Save an image again, with one object moved and one gone"):
        etag = {"If-Match": page.json()["etag"]}
        at.ask(
            "PUT",
            f"{YARD}/images/a0.png/annotations",
            json={"annotations": [moved(CAR, 3), BUS]},
            headers=etag,
        )
    with at.step("Be refused a save over someone else's"):
        body = {"annotations": [CAR]}
        at.ask("PUT", f"{YARD}/images/a0.png/annotations", json=body, headers=etag, who="ben", refused=412)
    with at.step("Save a draft"):
        at.ask("PUT", f"{YARD}/images/a5.png/annotations", json={"annotations": [CAR], "draft": True})
    with at.step("Annotate several images at once"):
        body = {
            "annotations": {"a2.png": [CAR, BUS], "a3.png": [CAR]},
            "predictions": {"a3.png": [guess(BUS, 0.4)]},
        }
        at.ask("POST", f"{YARD}/annotations/batch", json=body)
    ids = [item["id"] for item in at.ask("GET", f"{YARD}/images/a0.png/annotations").json()["annotations"]]
    with at.step("Change one object"):
        at.ask("PATCH", f"{YARD}/annotations/{ids[0]}", json={"label": "bus", "bbox": [1, 1, 9, 9]})
    with at.step("Change one object's attributes"):
        at.ask(
            "PATCH", f"{YARD}/annotations/{ids[0]}", json={"label": "car", "attributes": {"colour": "blue"}}
        )
    with at.step("Delete one object"):
        at.ask("DELETE", f"{YARD}/annotations/{ids[1]}")
    with at.step("Try out relabelling objects"):
        body = {"classes": ["bus"], "to": "car", "dry_run": True}
        at.ask("POST", f"{YARD}/annotations/relabel", json=body)
    with at.step("Relabel objects"):
        at.ask(
            "POST",
            f"{YARD}/annotations/relabel",
            json={"images": ["a2.png"], "classes": ["bus"], "to": "car"},
        )
    with at.step("Delete some of the objects"):
        at.ask("POST", f"{YARD}/annotations/delete", json={"images": ["a2.png"], "kind": "annotations"})
    with at.step("Relabel hundreds of objects"):  # more than a statement takes as values of their own
        body = {"annotation_ids": [ids[0], *range(900_000, 900_600)], "to": "bus"}
        at.ask("POST", f"{YARD}/annotations/relabel", json=body)
    with at.step("Count what clearing the annotations would delete"):
        at.ask("DELETE", f"{YARD}/annotations", params={"mine_only": True, "dry_run": True})
    with at.step("Clear my annotations of an image"):
        at.ask("DELETE", f"{YARD}/annotations", params={"image": "a5.png", "mine_only": True})
    with at.step("See who saved an image"):
        at.ask("GET", f"{YARD}/images/a0.png/history")
    assert first != second


def with_predictions(at: Session) -> None:
    with at.step("Store a model's predictions"):
        body = {"predictions": [guess(CAR, 0.9), guess(BUS, 0.35)], "origin": "model:yolo"}
        at.ask("PUT", f"{YARD}/images/a4.png/predictions", json=body)
    with at.step("Replace a model's predictions"):
        body = {"predictions": [guess(CAR, 0.8), guess(BUS, 0.3)], "origin": "model:yolo", "replace": True}
        at.ask("PUT", f"{YARD}/images/a4.png/predictions", json=body)
    for name in ("a0", "a2", "a5"):
        at.ask("PUT", f"{YARD}/images/{name}.png/predictions", json=body)
    with at.step("Try out accepting predictions"):
        at.ask("POST", f"{YARD}/predictions/accept", json={"min_confidence": 0.5, "dry_run": True})
    with at.step("Accept the sure predictions"):
        at.ask("POST", f"{YARD}/predictions/accept", json={"images": ["a4.png"], "min_confidence": 0.5})
    with at.step("Discard predictions of a class"):
        at.ask("DELETE", f"{YARD}/predictions", params={"image": "a4.png", "class": "bus"})
    with at.step("Look for the least certain images"):
        at.ask("GET", f"{YARD}/uncertainty")
    with at.step("List prediction runs"):
        runs = at.ask("GET", f"{YARD}/runs").json()
    with at.step("Open a prediction run"):
        at.ask("GET", f"{YARD}/runs/{runs[0]['id']}")
    with at.step("Evaluate a prediction run"):
        found = at.ask("POST", f"{YARD}/runs/{runs[0]['id']}/evaluate", json={}).json()
    with at.step("List evaluations"):
        at.ask("GET", f"{YARD}/evaluations")
    assert found["run_id"]


def assisted(at: Session) -> None:
    """An assistant works in a session of its own, which a person takes back."""
    session = at.ask("POST", "/agent/sessions", json={"project": "Yard", "title": "Label"}).json()["id"]
    signed = {"x-visiofirm-agent-session": session}
    with at.step("Let an assistant look at a project"):
        at.tool("get_project", project="Yard")
    with at.step("Let an assistant list images"):
        at.tool("list_images", project="Yard")
    with at.step("Let an assistant list the images with a class"):
        at.tool("list_images", project="Yard", predicted=True, has_class="car", min_confidence=0.1)
    with at.step("Let an assistant annotate"):
        body = {"annotations": [CAR, BUS]}
        at.ask("PUT", f"{YARD}/images/a6.png/annotations", json=body, headers=signed)
    with at.step("Undo what an assistant did"):
        at.ask("POST", f"{YARD}/agent-sessions/{session}/undo", json={})


def by_several(at: Session) -> None:
    at.ask("PATCH", f"{YARD}/settings", json={"workflow": {"overlap": 2}})
    sets = f"{YARD}/images/a1.png/sets"
    with at.step("Begin my own annotation of an image"):
        mine = at.ask("POST", sets, json={"start": "blank"}).json()
    with at.step("Begin one from the final annotation"):
        theirs = at.ask("POST", sets, json={"start": "final"}, who="ben").json()
    with at.step("Save my own annotation as a draft"):
        at.ask("PUT", f"{YARD}/sets/{mine['id']}/annotations", json={"annotations": [CAR]})
    with at.step("Submit my own annotation"):
        body = {"annotations": [CAR, BUS], "submit": True}
        at.ask("PUT", f"{YARD}/sets/{mine['id']}/annotations", json=body)
    with at.step("Submit a second annotation, which is compared with the first"):
        body = {"annotations": [moved(CAR, 1)], "submit": True}
        at.ask("PUT", f"{YARD}/sets/{theirs['id']}/annotations", json=body, who="ben")
    with at.step("See who annotated an image"):
        at.ask("GET", sets)
    with at.step("Open one person's annotation"):
        at.ask("GET", f"{YARD}/sets/{theirs['id']}/annotations")
    with at.step("Compare what several people drew"):
        at.ask("GET", f"{YARD}/images/a1.png/compare", params={"ai": True})
    with at.step("See how far each person agrees with the others"):
        at.ask("GET", f"{YARD}/analytics")
    with at.step("Delete one person's annotation"):
        at.ask("DELETE", f"{YARD}/sets/{theirs['id']}", who="ben")
    at.ask("PATCH", f"{YARD}/settings", json={"workflow": {"overlap": 1}})


def versions(at: Session) -> None:
    registry.feature_check = lambda name: name == "branches"  # as with an extension that has them
    with at.step("Commit the annotations"):
        at.ask("POST", f"{YARD}/versions/commits", json={"message": "First pass"})
    with at.step("Tag a version"):
        at.ask("POST", f"{YARD}/versions/tags", json={"name": "v1"})
    with at.step("Make a branch"):
        branches.create_branch(opened("Yard"), "outlines")
    with at.step("Annotate on a branch"):
        at.ask(
            "PUT",
            f"{YARD}/images/a7.png/annotations",
            params={"ref": "outlines"},
            json={"annotations": [CAR]},
        )
    with at.step("Annotate several images of a branch"):
        body = {"annotations": {"a3.png": [BUS | {"label": "lorry"}]}, "ref": "outlines"}
        at.ask("POST", f"{YARD}/annotations/batch", json=body)
    with at.step("Open an image as a branch has it"):
        at.ask("GET", f"{YARD}/images/a7.png/annotations", params={"ref": "outlines"})
    with at.step("Commit a branch"):
        at.ask("POST", f"{YARD}/versions/commits", json={"message": "Outlines", "branch": "outlines"})
    with at.step("Merge a branch"):
        merging.merge(opened("Yard"), "outlines", strategy="theirs")
    with at.step("See the uncommitted changes"):
        at.ask("PUT", f"{YARD}/images/a7.png/annotations", json={"annotations": [CAR, BUS]})
        at.ask("GET", f"{YARD}/versions")
    with at.step("See the history"):
        at.ask("GET", f"{YARD}/versions/commits")
    with at.step("Compare a version with today"):
        at.ask("GET", f"{YARD}/versions/diff", params={"from": "v1"})
    with at.step("Export the annotations"):
        at.ask("POST", f"{YARD}/exports", json={"format": "COCO"})
    with at.step("Export into random splits"):
        body = {"format": "YOLO", "split_choices": ["train", "val"], "split_ratios": {"train": 50, "val": 50}}
        at.ask("POST", f"{YARD}/exports", json=body)
    with at.step("Export everything a project holds"):
        at.ask("POST", f"{YARD}/exports", json={"format": "VISIOFIRM_JSONL"})
    with at.step("Export a tagged version"):
        at.ask("POST", f"{YARD}/exports", json={"format": "COCO", "ref": "v1"})
    with at.step("Export everything of a tagged version"):
        at.ask("POST", f"{YARD}/exports", json={"format": "VISIOFIRM_JSONL", "ref": "v1"})
